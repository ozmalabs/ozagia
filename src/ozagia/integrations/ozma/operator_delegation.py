"""Prepare or sign an explicit, independently pinned local inventory delegation."""

import argparse
from copy import deepcopy
import json
from pathlib import Path
import re
import tempfile
import time

from ozagia.core import consumer_intake
from . import authority_custody as custody
from . import local_authority as authority
from .local_authority import digest, require


def prepare(config, accounts, operator_key, export, clock, *, role_graph=None):
    config = deepcopy(config)
    graph_mode = role_graph is not None
    require(
        set(config)
        == {
            "scope",
            "epoch",
            "valid_from",
            "expires_at",
            "revoked",
            "project",
            "resource",
            "operations",
            "ttl",
            "why",
            "binding",
        }
        | (set() if graph_mode else {"principals", "records"})
    )
    if graph_mode:
        from .role_vault import resolve

        require(accounts is None)
        role_graph = deepcopy(role_graph)
        roles = resolve(role_graph, config["scope"])
        require(roles["operator"]["key"] == operator_key)
    else:
        roles = custody.enrollment(
            accounts, config["principals"], config["records"], operator_key=operator_key
        )["roles"]
    binding = authority.inventory.subject(export())
    require(digest(binding) == digest(config["binding"]))
    start, end = config["valid_from"], config["expires_at"]
    now = clock()
    require(all(type(x) is int for x in (start, end, now)) and 0 <= start <= now < end)
    require(
        type(config["epoch"]) is int
        and 0 < config["epoch"] < 2**63
        and type(config["ttl"]) is int
        and 1 <= config["ttl"] <= 300
        and all(authority.label(config[k]) for k in ("scope", "project", "resource"))
        and type(config["why"]) is str
        and config["why"].strip()
    )
    operations = config["operations"]
    require(
        type(operations) is list
        and operations
        and len(operations) == len(set(operations))
        and set(operations) <= authority.OPERATIONS
    )
    revoked = config["revoked"]
    require(
        type(revoked) is list
        and all(type(p) is str and re.fullmatch("[0-9a-f]{64}", p) for p in revoked)
    )
    policy = {k: config[k] for k in ("scope", "epoch", "valid_from", "expires_at", "revoked")}
    policy["writer"] = roles["writer"]["principal"]
    for role in authority.inventory.ROLES:
        policy[role] = {k: roles[role][k] for k in ("principal", "key")}
    grant = {k: config[k] for k in ("project", "resource", "operations", "ttl", "why")}
    enrollment = role_graph if graph_mode else roles
    grant.update(policy=policy, binding=binding, enrollment=digest(enrollment))
    return dict(issuer=roles["operator"]["principal"], enrollment=enrollment, grant=grant)


def _record(grant):
    with tempfile.TemporaryDirectory() as scratch:
        ledger = authority.Ledger(Path(scratch) / "proposal.sqlite")
        ledger.append(grant["policy"]["scope"], authority.DELEGATION, grant)
        (record,) = ledger.feed()
        return record


def issue_vault(config, operator_key, export, clock, *, vault, reviewed_digest, graph_pin, unlock):
    def current():
        proposal = prepare(
            config, None, operator_key, export, clock, role_graph=vault.public_graph()
        )
        require(
            digest(proposal) == reviewed_digest and digest(proposal["enrollment"]) == graph_pin()
        )
        return proposal

    start = clock()
    proposal = current()
    record = _record(proposal["grant"])

    def confirm():
        secret = unlock()
        current()
        return secret

    event = vault.sign(
        "operator", record, reviewed_digest=digest(record), graph_pin=graph_pin, unlock=confirm
    )
    current()
    require(start <= clock() < proposal["grant"]["policy"]["expires_at"])
    return event


def issue(config, accounts, operator_key, export, clock, *, directory, reviewed_digest):
    """Issue only from the operator's own account. No checkpoint installation."""
    before = clock()
    proposal = prepare(config, accounts, operator_key, export, clock)
    require(digest(proposal) == reviewed_digest)
    key = custody._key(directory, "operator", accounts)
    require(key.public_key().public_bytes_raw().hex() == operator_key)
    grant = proposal["grant"]
    policy = grant["policy"]
    # Compute the SDK point without creating a second persistent authority journal.
    record = _record(grant)
    event = authority.delta_events.envelope(record, signer=proposal["issuer"], private_key=key)
    require(authority.verify(event, proposal["issuer"], operator_key) == record)
    require(
        digest(prepare(config, accounts, operator_key, export, clock)) == reviewed_digest
        and before <= clock() < policy["expires_at"]
    )
    return event


def _vault_command(args, config, export, stopped):
    import getpass
    import os
    import warnings
    from .role_vault import Vault, resolve
    from .vault_witness import Witness

    def held():
        return stopped() or any(
            os.path.lexists(args.vault / marker) for marker in ("STOP", "PAUSE")
        )

    def unlock():
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            return getpass.getpass("Unlock operator for reviewed delegation: ").encode()

    def clock():
        return time.time_ns() // 10**9

    require(not held())
    vault = Vault(
        args.vault,
        scope=config["scope"],
        principal=lambda: args.principal,
        stopped=held,
        witness=Witness(args.witness, config["scope"]),
    )
    vault.reconcile()
    document = vault.public_graph()
    require(
        digest(document) == args.graph_pin
        and resolve(document, config["scope"])["operator"]["principal"] == args.principal
    )
    if args.sign_reviewed_digest is None:
        proposal = prepare(config, None, args.operator_key, export, clock, role_graph=document)
        require(not held() and digest(vault.public_graph()) == args.graph_pin)
        return dict(proposal=proposal, review_digest=digest(proposal), dispatch_authorized=False)
    return issue_vault(
        config,
        args.operator_key,
        export,
        clock,
        vault=vault,
        reviewed_digest=args.sign_reviewed_digest,
        graph_pin=lambda: args.graph_pin,
        unlock=unlock,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("config", type=Path)
    parser.add_argument("accounts", type=Path, nargs="?")
    parser.add_argument("--accounts-sha256")
    parser.add_argument("--vault", type=Path)
    parser.add_argument("--witness", type=Path)
    parser.add_argument("--graph-pin")
    parser.add_argument("--principal")
    parser.add_argument("--operator-key", required=True)
    parser.add_argument("--sign-reviewed-digest")
    parser.add_argument("--key-directory", type=Path)
    args = parser.parse_args()
    graph_options = (args.vault, args.witness, args.graph_pin, args.principal)
    if any(x is not None for x in graph_options):
        if not all(graph_options) or any(
            x is not None for x in (args.accounts, args.accounts_sha256, args.key_directory)
        ):
            parser.error(
                "use --vault, --witness, --graph-pin and --principal together without Unix custody options"
            )
    elif args.accounts is None or not args.accounts_sha256:
        parser.error("supply graph custody options or an independently pinned account map")
    elif (args.sign_reviewed_digest is None) != (args.key_directory is None):
        parser.error("signing requires both --sign-reviewed-digest and --key-directory")
    export, stopped = authority.portfolio_callbacks(args.root, args.root / "ozagia-round-runtime")
    require(args.config.resolve(strict=True) == args.config)
    config = consumer_intake.parse(consumer_intake.load(args.config))
    if args.vault is not None:
        result = _vault_command(args, config, export, stopped)
        print(json.dumps(result, sort_keys=True, allow_nan=False))
        return
    accounts = custody.pinned_accounts(args.accounts, args.accounts_sha256)
    inputs = (config, accounts, args.operator_key, export, lambda: time.time_ns() // 10**9)
    if args.key_directory is None:
        proposal = prepare(*inputs)
        result = dict(proposal=proposal, review_digest=digest(proposal), dispatch_authorized=False)
    else:
        result = issue(
            *inputs, directory=args.key_directory, reviewed_digest=args.sign_reviewed_digest
        )
    print(json.dumps(result, sort_keys=True, allow_nan=False))


if __name__ == "__main__":
    main()
