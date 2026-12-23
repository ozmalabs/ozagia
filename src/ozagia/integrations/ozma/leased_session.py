"""Host-owned adapter for one authenticated graph role and its inventory operations."""

from copy import deepcopy
from pathlib import Path
import os
import time

from .local_authority import LocalAuthority, digest, require
from .role_session import RoleSession
from .role_vault import Vault, resolve


class LeasedSession:
    """Keep the adapter and its callbacks inside the trusted coordinator."""

    def __init__(
        self,
        *,
        scope,
        role,
        authenticated,
        registry,
        registry_pin,
        graph_pin,
        vault_directory,
        witness,
        authority_directory,
        issuer,
        operator_key,
        checkpoint,
        export,
        stopped,
        clock=time.time_ns,
    ):
        require(role in ("writer", "designation", "review"))
        self.role = role
        self._receipt = None
        self._pin = graph_pin
        vault_directory = Path(vault_directory)

        def held():
            return stopped() is not False or any(
                os.path.lexists(vault_directory / name) for name in ("STOP", "PAUSE")
            )

        def milliseconds():
            return clock() // 1_000_000

        session = RoleSession(
            scope=scope,
            authenticated=authenticated,
            registry=registry,
            checkpoint=registry_pin,
            clock=milliseconds,
        )

        def enrollment():
            graph = self._vault.public_graph()
            require(digest(graph) == graph_pin() == session.control()["graph"])
            require(resolve(graph, scope)["operator"] == dict(principal=issuer, key=operator_key))
            return graph

        def principal():
            return resolve(enrollment(), scope)[role]["principal"]

        self._vault = Vault(
            vault_directory,
            scope=scope,
            witness=witness,
            principal=principal,
            agent=session.agent,
            eligible=session.eligible,
            control=session.control,
            activation=lambda requested: self._receipt if requested == role else None,
            stopped=held,
            clock=milliseconds,
        )
        self._vault.reconcile()
        require(not held())
        enrollment()
        self._authority = LocalAuthority(
            authority_directory,
            issuer=issuer,
            root_key=operator_key,
            scope=scope,
            checkpoint=checkpoint,
            enrollment=enrollment,
            export=export,
            principal=principal,
            holder=self._vault.holder,
            stopped=held,
            clock=clock,
        )

    def acquire(self, *, ttl_ms, request_id):
        receipt = self._vault.assume(
            self.role, graph_pin=self._pin, ttl_ms=ttl_ms, request_id=request_id
        )
        self._receipt = deepcopy(receipt)
        return digest(receipt)

    def renew(self, expected, *, ttl_ms, request_id):
        require(self._receipt is not None and digest(self._receipt) == expected)
        receipt = self._vault.renew(
            self._receipt, graph_pin=self._pin, ttl_ms=ttl_ms, request_id=request_id
        )
        self._receipt = deepcopy(receipt)
        return digest(receipt)

    def recover(self, expected):
        """Reopen an already witnessed current activation, without another claim."""
        require(self._receipt is None)
        receipt = self._vault.recover(self.role, expected, graph_pin=self._pin)
        self._receipt = receipt
        return digest(receipt)

    def release(self, expected, *, request_id):
        require(self._receipt is not None and digest(self._receipt) == expected)
        self._vault.release(self._receipt, request_id=request_id)
        self._receipt = None

    def inspect_transfer(self, expected, *, previous, ttl_ms):
        """Verify a predecessor digest against the current authenticated claim."""
        from .role_transfer import inspect_claim

        self._check(expected)
        report = inspect_claim(
            self._vault, previous, self._receipt, graph_pin=self._pin, ttl_ms=ttl_ms
        )
        require(report["current"] == expected and report["role"] == self.role)
        self._check(expected)
        return report

    def _check(self, expected):
        require(
            self._receipt is not None and self._vault.holder(self.role, self._pin()) == expected
        )

    def decide(self, expected, *, point, evidence, assess, detached):
        require(self.role in ("designation", "review"))
        self._check(expected)
        return self._authority.decide(
            self.role, point=point, evidence=evidence, assess=assess, detached=detached
        )

    def sign_reviewed(self, expected, request, *, reviewed, unlock):
        """Custodian-side entry; the trusted reviewer supplies the independent lookup."""
        from .authority_custody import sign_inventory

        require(self.role in ("designation", "review"))
        self._check(expected)
        evidence = deepcopy(reviewed())
        require(
            type(evidence) is dict and set(evidence) == {"delegation", "parent", "reviewed_digest"}
        )

        def current():
            self._check(expected)
            require(digest(reviewed()) == digest(evidence))
            delegation = evidence["delegation"]
            now = self._authority.check_delegation(delegation) // 10**9
            require(now < request["record"]["ref"]["issued_at"] + delegation["ref"]["ttl"])

        current()
        signed = sign_inventory(
            None,
            self.role,
            None,
            request,
            **evidence,
            vault=self._vault,
            graph_pin=self._pin,
            unlock=unlock,
            clock=lambda: self._authority.clock() // 10**9,
        )
        current()
        return signed

    def inspect_pending(self, expected, repo):
        require(self.role == "review")
        self._check(expected)
        return self._authority.on_wake(repo)

    def on_sdk_wake(self, expected):
        """Handle one pending reviewer completion on startup or a host notification."""
        require(self.role == "writer")
        self._check(expected)
        point = self._authority.pending_sdk_inventory(expected)
        if point is None:
            return None
        return self._inspect_sdk_inventory(expected, point, wake=True)

    def inspect_sdk_inventory(self, expected, point):
        """One read-only writer inventory comparison per SDK delegation."""
        return self._inspect_sdk_inventory(expected, point, wake=False)

    def _inspect_sdk_inventory(self, expected, point, *, wake):
        from ozagia.core import inventory_attestation as inventory
        from hashlib import sha256

        require(self.role == "writer")
        self._check(expected)
        binding = self._authority.sdk_inventory(point)

        def implementation():
            return [
                sha256(Path(path).read_bytes()).hexdigest()
                for path in (__file__, inventory.__file__, inventory.inventory_brief.__file__)
            ]

        inputs = dict(
            operation="sdk.inventory.inspect/1",
            point=point,
            binding=binding,
            implementation=implementation(),
        )
        report = dict(
            subject=digest(inputs),
            binding=binding,
            point=point,
            scope="SDK writer inventory only",
            approval=None,
            acceptance=None,
            dispatch_authorized=False,
            live_handover=False,
        )

        def inspect(_fence):
            require(implementation() == inputs["implementation"])
            observed = inventory.subject(self._authority.export())
            require(
                digest(observed) == digest(binding) and implementation() == inputs["implementation"]
            )
            return digest(dict(report, binding=observed))

        result, published = self._local_review(
            expected,
            point,
            "inspect",
            inspect,
            request_id="sdk.inventory." + digest(point),
            subject=report["subject"],
            sdk_result=digest(report),
        )
        require(result == digest(report) and implementation() == inputs["implementation"])
        self._check(expected)
        if published or not wake:
            return dict(report, result=result)

    def local_review(self, expected, point, operation, callback, *, request_id, subject):
        require(not request_id.startswith("sdk.inventory."))
        return self._local_review(
            expected,
            point,
            operation,
            callback,
            request_id=request_id,
            subject=subject,
            sdk_result=None,
        )

    def _local_review(
        self, expected, point, operation, callback, *, request_id, subject, sdk_result
    ):
        require(self.role == "writer" and operation in ("inspect", "verify", "propose"))
        self._check(expected)
        lease = self._authority.acquire(point, operation)
        try:
            self._check(expected)
            return self._authority.review_once(
                lease,
                point,
                operation,
                callback,
                request_id=request_id,
                subject=subject,
                expected=expected,
                sdk_result=sdk_result,
            )
        finally:
            self._authority.release(lease)
