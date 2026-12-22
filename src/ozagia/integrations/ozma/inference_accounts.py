"""Ingest signed account allowance snapshots into an existing inference mesh.

The operator supplies the topology, signer-key pin, and a per-account ceiling.
Events can only lower budget/token limits (and raise already-used amounts); they
cannot introduce accounts, widen ceilings, or change offers. Call ``ingest``
with the previously observed graph revision as ``expected`` for transactional
compare-and-swap publication. Existing local receipts remain authoritative and
are accounted separately by the SDK. The signer MUST report only usage outside
this authority, excluding its receipts and pending orders. Do not send a gross
provider total without first reconciling its included receipts.

Event reference schema is ``{account, sequence, observed_ms, expires_ms,
window, budget, used, token_limit, tokens_used}``; all numeric values are
non-negative integers and ``used <= budget`` / ``tokens_used <= token_limit``.
"""

import hashlib
import json

from ._delta import delta_events
from ._delta.delta_ledger import _json
from ._delta.inference_mesh import MAX, _check, _fields, _id, _n, materialize

KIND = "org.ozma.inference-external-usage/1"


def advertisement(
    *,
    mesh,
    account,
    sequence,
    observed_ms,
    expires_ms,
    window,
    budget,
    used,
    token_limit,
    tokens_used,
    signer,
    private_key,
):
    """Create one signed allowance snapshot for a mesh account.

    The caller is responsible for appending/auditing this event at its source;
    this helper creates the portable signed envelope only.
    """
    ref = dict(
        account=account,
        sequence=sequence,
        observed_ms=observed_ms,
        expires_ms=expires_ms,
        window=window,
        budget=budget,
        used=used,
        token_limit=token_limit,
        tokens_used=tokens_used,
    )
    _validate(ref)
    scope = "inference:" + _id(mesh)
    record = dict(
        scope=scope,
        kind=KIND,
        ref=ref,
        parents=[],
        point=hashlib.sha256(_json([scope, KIND, ref, []]).encode()).hexdigest(),
    )
    return delta_events.envelope(record, signer=_id(signer), private_key=private_key)


def _validate(ref):
    _fields(
        ref,
        (
            "account",
            "sequence",
            "observed_ms",
            "expires_ms",
            "window",
            "budget",
            "used",
            "token_limit",
            "tokens_used",
        ),
    )
    _id(ref["account"])
    _id(ref["window"])
    _n(ref["sequence"], MAX, 1)
    _check(_n(ref["observed_ms"], 10**15) < _n(ref["expires_ms"], 10**15))
    budget = _n(ref["budget"])
    _n(ref["used"], budget)
    token_limit = _n(ref["token_limit"])
    _n(ref["tokens_used"], token_limit)
    return ref


def ingest(owner, topology, events, *, mesh, signer, key, expected, ceilings, max_age_ms=60000):
    """Verify and atomically merge signed account snapshots into ``owner``.

    ``events`` maps account IDs to signed event dictionaries, ``ceilings`` maps
    those IDs to operator-approved ``budget`` and ``token_limit`` maxima. A
    missing required event aborts the update; malformed, stale, expired, or
    over-ceiling data fails closed. Sequence state and graph publication share
    the mesh transaction, preventing replay and revision races.
    """
    _n(max_age_ms, MAX, 1)
    data = json.loads(json.dumps(topology))
    rev = data.pop("revision")
    _check(data.pop("schema") == "org.ozma.inference-graph/1")
    _check(data["mesh"] == _id(mesh) and type(events) is dict and type(ceilings) is dict)
    checked = materialize(**data)
    _check(checked["revision"] == rev == expected and events and set(events) == set(ceilings))
    now = owner.clock()
    seen = {}
    for account, event in events.items():
        _check(account in checked["accounts"] and account in ceilings)
        record = delta_events.verify_event(event, keys={signer: key})
        _check(record["scope"] == "inference:" + mesh and record["kind"] == KIND)
        ref = _validate(record["ref"])
        _check(
            ref["account"] == account
            and ref["observed_ms"] <= now < min(ref["expires_ms"], ref["observed_ms"] + max_age_ms)
        )
        checked["expires_ms"] = min(
            checked["expires_ms"], ref["expires_ms"], ref["observed_ms"] + max_age_ms
        )
        cap = ceilings[account]
        _fields(cap, ("budget", "token_limit"))
        _check(ref["budget"] <= _n(cap["budget"]) and ref["token_limit"] <= _n(cap["token_limit"]))
        seen[account] = (ref["sequence"], record["point"], ref)
    with owner._transaction() as db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS inference_account_events(mesh TEXT,account TEXT,sequence INTEGER,point TEXT,PRIMARY KEY(mesh,account))"
        )
        for account, (seq, point, ref) in seen.items():
            prior = db.execute(
                "SELECT sequence,point FROM inference_account_events WHERE mesh=? AND account=?",
                (mesh, account),
            ).fetchone()
            _check(not prior or seq > prior[0] or (seq == prior[0] and point == prior[1]))
            target = checked["accounts"][account]
            _check(ref["window"] == target["window"])
            target.update(
                budget=min(target["budget"], ref["budget"]),
                used=max(target["used"], ref["used"]),
                token_limit=min(target.get("token_limit", MAX), ref["token_limit"]),
                tokens_used=max(target.get("tokens_used", 0), ref["tokens_used"]),
            )
            db.execute(
                "INSERT OR REPLACE INTO inference_account_events VALUES(?,?,?,?)",
                (mesh, account, seq, point),
            )
        checked = materialize(
            **{k: v for k, v in checked.items() if k not in ("schema", "revision")}
        )
        owner._publish(db, checked, expected)
    return checked["revision"]
