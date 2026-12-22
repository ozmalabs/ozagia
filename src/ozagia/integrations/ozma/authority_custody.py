"""Unix enrollment preparation. Each custodian runs this in its own account."""

import argparse
import json
import os
from pathlib import Path
import stat

from .local_authority import identity, label, public, require

ROLES = ("operator", "designation", "review", "writer")


def validate_accounts(accounts):
    """Accounts come from operator configuration, never from enrollment requests."""
    require(type(accounts) is dict and set(accounts) == set(ROLES))
    require(all(type(uid) is int and 0 < uid < 2**32 - 1 for uid in accounts.values()))
    require(len(set(accounts.values())) == len(ROLES))


def prepare(directory, role, accounts, *, create=False):
    """Create once or reopen a role-bound Ed25519 seed. Return public data only."""
    key = _key(directory, role, accounts, create=create)
    return dict(role=role, uid=accounts[role], key=key.public_key().public_bytes_raw().hex())


def _key(directory, role, accounts, *, create=False):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    validate_accounts(accounts)
    require(role in ROLES and os.getuid() == os.geteuid() == accounts[role])
    path = Path(directory)
    require(path.resolve(strict=True) == path)
    fd = os.open(path, os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY)
    try:
        info = os.fstat(fd)
        require(info.st_uid == accounts[role] and stat.S_IMODE(info.st_mode) == 0o700)
        name = "ozagia-" + role + ".key"
        if create:
            key, _ = identity()
            with os.fdopen(
                os.open(
                    name, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600, dir_fd=fd
                ),
                "wb",
            ) as stream:
                stream.write(key.private_bytes_raw())
                stream.flush()
                os.fsync(stream.fileno())
            os.fsync(fd)
        key_fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
        try:
            st = os.fstat(key_fd)
            require(
                stat.S_ISREG(st.st_mode)
                and st.st_nlink == 1
                and st.st_uid == accounts[role]
                and stat.S_IMODE(st.st_mode) == 0o600
                and st.st_size == 32
            )
            loaded = Ed25519PrivateKey.from_private_bytes(os.read(key_fd, 33))
            if create:
                require(
                    loaded.public_key().public_bytes_raw() == key.public_key().public_bytes_raw()
                )
            return loaded
        finally:
            os.close(key_fd)
    finally:
        os.close(fd)


def sign_inventory(
    directory,
    role,
    accounts,
    request,
    *,
    delegation,
    parent,
    clock,
    reviewed_digest,
    vault=None,
    graph_pin=None,
    unlock=None,
):
    """Run in the custodian process after independently reviewing the exact request."""
    from copy import deepcopy
    from .local_authority import delta_events, digest

    request = deepcopy(request)
    require(
        role in ("designation", "review")
        and set(request) == {"role", "delegation", "evidence", "record"}
        and request["role"] == role
        and digest(request) == reviewed_digest
    )
    record = request["record"]
    grant = delegation["ref"]
    policy = grant["policy"]
    who = policy[role]
    ref = record["ref"]
    now = clock()
    require(
        request["delegation"] == delegation["point"]
        and record["scope"] == policy["scope"]
        and label(who["principal"])
        and (parent is None) == (role == "designation")
        and record["parents"] == ([] if parent is None else [parent])
        and parent not in policy["revoked"]
        and record["point"] not in policy["revoked"]
        and type(now) is int
        and type(ref["issued_at"]) is int
        and policy["valid_from"] <= ref["issued_at"] <= now < policy["expires_at"]
        and now - ref["issued_at"] < grant["ttl"]
        and digest(ref)
        == digest(
            dict(
                grant["binding"],
                epoch=policy["epoch"],
                writer=policy["writer"],
                issued_at=ref["issued_at"],
                expires_at=policy["expires_at"],
                decision=ref["decision"],
            )
        )
    )
    require(
        record["kind"] == "org.ozagia.inventory-" + role + "/1"
        and len(record["parents"]) == int(role == "review")
        and record["ref"]["decision"]
        == ("designate" if role == "designation" else "accept_inventory")
    )
    if vault is not None:
        require(directory is None and accounts is None and grant["enrollment"] == graph_pin())
        from .role_vault import resolve

        document = vault.public_graph()
        require(
            digest(document) == grant["enrollment"]
            and resolve(document, policy["scope"])[role] == who
        )

        def confirm():
            password = unlock()
            require(now <= clock() < min(policy["expires_at"], ref["issued_at"] + grant["ttl"]))
            return password

        return vault.sign(
            role, record, reviewed_digest=digest(record), graph_pin=graph_pin, unlock=confirm
        )
    require(graph_pin is None and unlock is None)
    key = _key(directory, role, accounts)
    require(key.public_key().public_bytes_raw().hex() == who["key"])
    return delta_events.envelope(record, signer=who["principal"], private_key=key)


def enrollment(accounts, principals, records, *, operator_key):
    """Check separately authenticated public exports; never infer the root from them."""
    validate_accounts(accounts)
    public(operator_key)
    require(
        set(principals) == set(ROLES)
        and all(label(p) for p in principals.values())
        and len(set(principals.values())) == len(ROLES)
    )
    require(type(records) is list and len(records) == len(ROLES))
    result = {}
    for record in records:
        require(type(record) is dict and set(record) == {"role", "uid", "key"})
        role = record["role"]
        require(
            role in ROLES
            and role not in result
            and type(record["uid"]) is int
            and record["uid"] == accounts[role]
        )
        public(record["key"])
        result[role] = dict(principal=principals[role], uid=record["uid"], key=record["key"])
    require(
        result["operator"]["key"] == operator_key
        and len({item["key"] for item in result.values()}) == len(ROLES)
    )
    return dict(roles=result, approval=None, dispatch_authorized=False, live_handover=False)


def peer_principal(connection, accounts, principals):
    """Resolve a direct Linux Unix-stream peer using the host's pinned account map."""
    validate_accounts(accounts)
    require(
        set(principals) == set(ROLES)
        and all(label(p) for p in principals.values())
        and len(set(principals.values())) == len(ROLES)
    )
    uid = _peer_uid(connection)
    require(uid in accounts.values())
    return next(principals[role] for role in ROLES if accounts[role] == uid)


def _peer_uid(connection):
    import socket
    import struct

    require(connection.family == socket.AF_UNIX and connection.type == socket.SOCK_STREAM)
    connection.getpeername()
    layout = struct.Struct("iII")
    pid, uid, _ = layout.unpack(
        connection.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, layout.size)
    )
    require(pid > 0 and 0 < uid < 2**32 - 1)
    return uid


def _frames(connection, timeout):
    import time
    from ozagia.core.consumer_intake import parse

    require(type(timeout) is int and 1 <= timeout <= 300)
    deadline = time.monotonic() + timeout

    def remaining():
        seconds = deadline - time.monotonic()
        require(seconds > 0)
        connection.settimeout(seconds)

    def send(message):
        payload = json.dumps(message, allow_nan=False, separators=(",", ":")).encode()
        require(0 < len(payload) <= 65536)
        remaining()
        connection.sendall(len(payload).to_bytes(4, "big") + payload)

    def receive(size):
        result = bytearray()
        while len(result) < size:
            remaining()
            chunk = connection.recv(size - len(result))
            require(chunk)
            result.extend(chunk)
        return bytes(result)

    def read():
        length = int.from_bytes(receive(4), "big")
        require(0 < length <= 65536)
        message = parse(receive(length))
        remaining()
        return message

    return send, read, remaining


def exchange(connection, accounts, principals, request, *, timeout):
    """One request on a dedicated, already connected Linux custodian stream."""
    with connection:
        send, read, _ = _frames(connection, timeout)
        role = request["role"]
        require(
            role in ("designation", "review")
            and peer_principal(connection, accounts, principals) == principals[role]
        )
        send(request)
        return read()


def answer(connection, directory, role, accounts, *, host_uid, reviewed, clock, timeout):
    """Handle one direct connection using a custodian-owned current review lookup."""
    from .local_authority import digest

    with connection:
        validate_accounts(accounts)
        require(role in ("designation", "review") and os.getuid() == os.geteuid() == accounts[role])
        require(
            type(host_uid) is int
            and host_uid not in accounts.values()
            and _peer_uid(connection) == host_uid
        )
        send, read, remaining = _frames(connection, timeout)
        request = read()
        require(type(request) is dict and request.get("role") == role)
        pin = digest(request)

        # Look up an independently reviewed decision. Do not pass the proposal to the assessor.
        def current():
            evidence = reviewed()
            require(
                type(evidence) is dict
                and evidence.get("reviewed_digest") == pin
                and timeout <= evidence["delegation"]["ref"]["ttl"]
            )
            remaining()
            return evidence

        evidence = current()
        before = digest(evidence)
        start = clock()
        event = sign_inventory(directory, role, accounts, request, clock=lambda: start, **evidence)
        require(digest(current()) == before)
        end = clock()
        ref = event["record"]["ref"]
        require(
            type(end) is int
            and start
            <= end
            < min(ref["expires_at"], ref["issued_at"] + evidence["delegation"]["ref"]["ttl"])
        )
        send(event)


def pinned_accounts(path, pin):
    from hashlib import sha256
    from ozagia.core.consumer_intake import load, parse

    require(path.resolve(strict=True) == path)
    raw = load(path)
    require(raw and sha256(raw).hexdigest() == pin)
    accounts = parse(raw)
    validate_accounts(accounts)
    return accounts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--accounts-sha256", required=True, help="Independently authenticated operator pin"
    )
    parser.add_argument("accounts", type=Path)
    parser.add_argument("role", choices=ROLES)
    parser.add_argument("directory", type=Path)
    parser.add_argument(
        "--create", action="store_true", help="Create a new key exclusively; never replace a key"
    )
    args = parser.parse_args()
    accounts = pinned_accounts(args.accounts, args.accounts_sha256)
    print(
        json.dumps(
            prepare(args.directory, args.role, accounts, create=args.create),
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
