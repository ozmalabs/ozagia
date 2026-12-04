"""Bounded, read-only RFC5545 calendar-file import into outcomes.

This is a local file adapter, not a live calendar client. It accepts one-shot
VEVENTs only and records the import and normalized schedules in the canonical
outcomes journal in one serialized append transaction. It never sends
notifications or starts work.
"""

from __future__ import annotations

from datetime import date, datetime, time, timezone
from hashlib import sha256
from pathlib import Path
import re
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from ozagia.core.outcomes import records as R
from ozagia.core.outcomes.calendar_events import (
    EVENT_KIND,
    SCHEMA as OCCURRENCE_SCHEMA,
    POLICIES,
    OCCURRENCE_CANCELLED_KIND,
    OCCURRENCE_CANCELLED_SCHEMA,
    _project_occurrences,
)
from ozagia.core.outcomes.errors import OutcomeStaleError, OutcomeValidationError
from ozagia.core.outcomes.store import OutcomeStore, _Pending, _request_key

IMPORT_KIND = "calendar.ics_import"
IMPORT_SCHEMA = "ozagia.outcomes.calendar_ics_import.v1"
SOURCE_EVENT_KIND = "calendar.ics_event"
SOURCE_EVENT_SCHEMA = "ozagia.outcomes.calendar_ics_event.v1"
MAX_ICS_BYTES = 1_048_576
MAX_ICS_EVENTS = 500
MAX_ICS_LINE = 8192
_PROPERTY_RE = re.compile(r"^([A-Z0-9-]+)((?:;[^:]*)?):(.*)$", re.IGNORECASE)


def _bounded_limit(value: int, name: str, maximum: int) -> int:
    if (isinstance(value, bool) or not isinstance(value, int)
            or not 1 <= value <= maximum):
        raise OutcomeValidationError(
            f"{name} must be an integer from 1 to {maximum}")
    return value


def _unfold(raw: bytes, *, max_bytes: int = MAX_ICS_BYTES) -> list[str]:
    if len(raw) > max_bytes:
        raise OutcomeValidationError(
            f"iCalendar file exceeds configured {max_bytes} byte limit")
    try:
        text = raw.decode("utf-8-sig", errors="strict")
    except UnicodeDecodeError as exc:
        raise OutcomeValidationError("iCalendar file must be valid UTF-8") from exc
    physical = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    logical: list[str] = []
    for line in physical:
        if not line:
            continue
        if len(line) > MAX_ICS_LINE:
            raise OutcomeValidationError("iCalendar content line exceeds 8192 characters")
        if line.startswith((" ", "\t")):
            if not logical:
                raise OutcomeValidationError("iCalendar begins with an orphan folded line")
            logical[-1] += line[1:]
        else:
            logical.append(line)
    return logical


def _property(line: str) -> tuple[str, dict[str, str], str]:
    match = _PROPERTY_RE.fullmatch(line)
    if match is None:
        raise OutcomeValidationError("iCalendar contains a malformed content line")
    name, parameter_text, value = match.groups()
    params: dict[str, str] = {}
    if parameter_text:
        for part in parameter_text[1:].split(";"):
            if "=" not in part:
                raise OutcomeValidationError("iCalendar property parameter is malformed")
            key, raw_value = part.split("=", 1)
            key = key.upper()
            if not key or key in params:
                raise OutcomeValidationError("iCalendar property parameter is duplicated")
            params[key] = raw_value.strip('"')
    return name.upper(), params, value


def _localize(local: datetime, tzid: str) -> datetime:
    try:
        zone = ZoneInfo(tzid)
    except (ZoneInfoNotFoundError, ValueError):
        raise OutcomeValidationError(
            "iCalendar DTSTART names an unavailable TZID") from None
    first = local.replace(tzinfo=zone, fold=0)
    second = local.replace(tzinfo=zone, fold=1)
    if first.utcoffset() != second.utcoffset():
        raise OutcomeValidationError(
            "ambiguous local DTSTART requires an explicit UTC time")
    if first.astimezone(timezone.utc).astimezone(zone).replace(
            tzinfo=None) != local:
        raise OutcomeValidationError(
            "nonexistent local DTSTART is invalid in its TZID")
    return first


def _timestamp(params: dict[str, str], value: str, *,
               default_tzid: str) -> int:
    value_type = params.get("VALUE", "DATE-TIME").upper()
    tzid = params.get("TZID")
    try:
        if value_type == "DATE":
            if tzid is not None or not re.fullmatch(r"\d{8}", value):
                raise OutcomeValidationError("iCalendar DATE DTSTART has invalid parameters")
            parsed_date = date(int(value[:4]), int(value[4:6]), int(value[6:8]))
            instant = _localize(
                datetime.combine(parsed_date, time()), default_tzid)
        elif value_type == "DATE-TIME":
            if re.fullmatch(r"\d{8}T\d{6}Z", value):
                instant = datetime.strptime(value, "%Y%m%dT%H%M%SZ").replace(
                    tzinfo=timezone.utc)
            elif re.fullmatch(r"\d{8}T\d{6}", value) and tzid:
                local = datetime.strptime(value, "%Y%m%dT%H%M%S")
                instant = _localize(local, tzid)
            else:
                raise OutcomeValidationError(
                    "floating or unsupported iCalendar DTSTART must include TZID or UTC")
        else:
            raise OutcomeValidationError("iCalendar DTSTART VALUE must be DATE or DATE-TIME")
    except ValueError as exc:
        raise OutcomeValidationError("iCalendar DTSTART value is invalid") from exc
    millis = int(instant.timestamp() * 1000)
    return R.timestamp(millis, "scheduled_at_ms")


def _parse(raw: bytes, *, default_tzid: str,
           max_bytes: int = MAX_ICS_BYTES,
           max_events: int = MAX_ICS_EVENTS) -> list[dict[str, Any]]:
    lines = _unfold(raw, max_bytes=max_bytes)
    if (not lines or lines[0].upper() != "BEGIN:VCALENDAR"
            or lines[-1].upper() != "END:VCALENDAR"
            or sum(line.upper() == "BEGIN:VCALENDAR" for line in lines) != 1
            or sum(line.upper() == "END:VCALENDAR" for line in lines) != 1):
        raise OutcomeValidationError("iCalendar must contain one complete VCALENDAR")
    events: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    calendar_method = ""
    for line in lines[1:-1]:
        if line.upper() == "BEGIN:VEVENT":
            if current is not None:
                raise OutcomeValidationError("nested VEVENT components are unsupported")
            current = {"uid": None, "dtstart": None, "sequence": 0,
                       "sequence_seen": False, "status": "active",
                       "status_seen": False}
            continue
        if line.upper() == "END:VEVENT":
            if current is None:
                raise OutcomeValidationError("VEVENT end has no matching start")
            events.append(current)
            if len(events) > max_events:
                raise OutcomeValidationError(
                    f"iCalendar file exceeds configured {max_events} VEVENT limit")
            current = None
            continue
        name, params, value = _property(line)
        if current is None:
            if name == "METHOD":
                calendar_method = value.upper()
            continue
        if name in {"RRULE", "RDATE", "EXDATE", "RECURRENCE-ID"}:
            raise OutcomeValidationError(
                "recurring and detached iCalendar events are not supported")
        if name == "STATUS":
            status = value.upper()
            if current["status_seen"]:
                raise OutcomeValidationError("VEVENT STATUS is duplicated")
            if status == "TENTATIVE":
                raise OutcomeValidationError(
                    "tentative events require explicit operator review")
            if status not in {"CONFIRMED", "CANCELLED"}:
                raise OutcomeValidationError("VEVENT STATUS is unsupported")
            current["status"] = "cancelled" if status == "CANCELLED" else "active"
            current["status_seen"] = True
        elif name == "UID":
            if current["uid"] is not None or not value:
                raise OutcomeValidationError("VEVENT UID is missing or duplicated")
            current["uid"] = value
        elif name == "DTSTART":
            if current["dtstart"] is not None:
                raise OutcomeValidationError("VEVENT DTSTART is duplicated")
            current["dtstart"] = _timestamp(
                params, value, default_tzid=default_tzid)
        elif name == "SEQUENCE":
            if (current["sequence_seen"] or not re.fullmatch(r"\d{1,10}", value)
                    or int(value) > 2**31 - 1):
                raise OutcomeValidationError("VEVENT SEQUENCE is invalid or duplicated")
            current["sequence"] = int(value)
            current["sequence_seen"] = True
    if current is not None:
        raise OutcomeValidationError("VEVENT is not terminated")
    if calendar_method == "CANCEL":
        for event in events:
            if event["status_seen"] and event["status"] != "cancelled":
                raise OutcomeValidationError(
                    "METHOD:CANCEL requires cancelled VEVENT status")
            event["status"] = "cancelled"
    for event in events:
        if event["uid"] is None:
            raise OutcomeValidationError("VEVENT requires a UID")
        if event["status"] == "cancelled":
            if not event["sequence_seen"] or event["sequence"] < 1:
                raise OutcomeValidationError(
                    "calendar cancellation requires a positive SEQUENCE")
        elif event["dtstart"] is None:
            raise OutcomeValidationError("active VEVENT requires DTSTART")
    if not events:
        raise OutcomeValidationError("iCalendar file contains no VEVENTs")
    uids = [event["uid"] for event in events]
    if len(set(uids)) != len(uids):
        raise OutcomeValidationError("iCalendar contains duplicate VEVENT UIDs")
    return events


def _pending(intent_id: str, kind: str, data: dict[str, Any], actor: str,
             key: str) -> _Pending:
    request = {"intent_id": intent_id, "kind": kind, "data": data,
               "correlation_id": None, "causation_id": None}
    fingerprint = _request_key(R.EVENT_APPENDED, intent_id, request)
    payload = {"schema": R.EVENT_SCHEMA, "kind": kind, "data": data,
               "request_hash": fingerprint}
    return _Pending(R.EVENT_APPENDED, intent_id, payload, actor, key,
                    None, None, fingerprint)


def import_ics_calendar(
    store: OutcomeStore,
    intent_id: str,
    ics_path: str | Path,
    *,
    source_id: str,
    policy: str = "inspect",
    default_tzid: str = "UTC",
    actor: str = "calendar_ics_import",
    max_bytes: int = MAX_ICS_BYTES,
    max_events: int = MAX_ICS_EVENTS,
) -> dict[str, Any]:
    """Import a bounded one-shot iCalendar export atomically and idempotently."""
    max_bytes = _bounded_limit(max_bytes, "max_bytes", MAX_ICS_BYTES)
    max_events = _bounded_limit(max_events, "max_events", MAX_ICS_EVENTS)
    try:
        path = Path(ics_path)
        if path.stat().st_size > max_bytes:
            raise OutcomeValidationError(
                f"iCalendar file exceeds configured {max_bytes} byte limit")
        with path.open("rb") as stream:
            raw = stream.read(max_bytes + 1)
    except OSError as exc:
        raise OutcomeValidationError(f"cannot read iCalendar file: {exc}") from exc
    return import_ics_calendar_bytes(
        store, intent_id, raw, source_id=source_id, policy=policy,
        default_tzid=default_tzid, actor=actor,
        max_bytes=max_bytes, max_events=max_events)


def import_ics_calendar_bytes(
    store: OutcomeStore,
    intent_id: str,
    raw: bytes,
    *,
    source_id: str,
    policy: str = "inspect",
    default_tzid: str = "UTC",
    actor: str = "calendar_ics_import",
    max_bytes: int = MAX_ICS_BYTES,
    max_events: int = MAX_ICS_EVENTS,
) -> dict[str, Any]:
    """Import one bounded iCalendar byte snapshot atomically and idempotently."""
    intent_value = R.identifier(intent_id, "intent_id")
    source_value = R.text(source_id, "source_id", limit=160)
    assert source_value is not None
    timezone_value = R.text(default_tzid, "default_tzid", limit=160)
    assert timezone_value is not None
    try:
        ZoneInfo(timezone_value)
    except (ZoneInfoNotFoundError, ValueError):
        raise OutcomeValidationError("default_tzid is unavailable") from None
    if not isinstance(policy, str) or policy not in POLICIES:
        raise OutcomeValidationError("policy must be inspect, notify or proceed")
    if not isinstance(raw, bytes):
        raise OutcomeValidationError("iCalendar content must be bytes")
    max_bytes = _bounded_limit(max_bytes, "max_bytes", MAX_ICS_BYTES)
    max_events = _bounded_limit(max_events, "max_events", MAX_ICS_EVENTS)
    if len(raw) > max_bytes:
        raise OutcomeValidationError(
            f"iCalendar file exceeds configured {max_bytes} byte limit")
    events = _parse(raw, default_tzid=timezone_value,
                    max_bytes=max_bytes, max_events=max_events)
    source_digest = sha256(raw).hexdigest()
    source_hash = sha256(source_value.encode("utf-8")).hexdigest()
    source_key = "calendar-ics-import:" + sha256(
        f"{intent_value}:{source_hash}:{source_digest}:{policy}:{timezone_value}"
        .encode()).hexdigest()
    source_data = {
        "schema": IMPORT_SCHEMA,
        "source_id_hash": source_hash,
        "source_digest": source_digest,
        "policy": policy,
        "default_tzid": timezone_value,
        "event_count": len(events),
    }

    def build(state: Any) -> list[_Pending]:
        state.intent(intent_value)
        current = _project_occurrences(state, intent_value)
        prior_sources: dict[str, dict[str, Any]] = {}
        for record in state.records:
            if (record.intent_id != intent_value
                    or record.event != R.EVENT_APPENDED
                    or record.payload.get("kind") != SOURCE_EVENT_KIND):
                continue
            data = record.payload.get("data")
            if not isinstance(data, dict) or data.get("schema") != SOURCE_EVENT_SCHEMA:
                raise OutcomeValidationError(
                    "journaled calendar source event schema is invalid")
            if data.get("source_id_hash") != source_hash:
                continue
            required = {
                "schema", "source_id_hash", "source_digest", "uid_hash",
                "sequence", "occurrence_id", "schedule_revision",
                "scheduled_at_ms", "default_tzid",
            }
            optional = {"status", "policy"}
            if set(data) not in {
                    frozenset(required),
                    frozenset(required | {"status"}),
                    frozenset(required | {"policy"}),
                    frozenset(required | optional),
            }:
                raise OutcomeValidationError(
                    "journaled calendar source event fields are invalid")
            uid_hash = R._hash(data["uid_hash"], "uid_hash")
            source_digest_value = R._hash(data["source_digest"], "source_digest")
            sequence = R.integer(data["sequence"], "sequence", minimum=0)
            if sequence > 2**31 - 1:
                raise OutcomeValidationError(
                    "journaled calendar source sequence exceeds its bound")
            R.identifier(data["occurrence_id"], "occurrence_id")
            R.integer(data["schedule_revision"], "schedule_revision", minimum=1)
            R.timestamp(data["scheduled_at_ms"], "scheduled_at_ms")
            R.text(data["default_tzid"], "default_tzid", limit=160)
            source_status = data.get("status", "active")
            if source_status not in {"active", "cancelled"}:
                raise OutcomeValidationError(
                    "journaled calendar source event status is invalid")
            source_policy = data.get("policy")
            if source_policy is not None and source_policy not in POLICIES:
                raise OutcomeValidationError(
                    "journaled calendar source event policy is invalid")
            key_material = f"{source_hash}:{source_digest_value}:{uid_hash}"
            if source_policy is not None:
                key_material += f":{source_policy}:{data['default_tzid']}"
            expected_keys = {
                "calendar-ics-event:" + sha256(key_material.encode()).hexdigest(),
            }
            if source_policy is None:
                expected_keys.add("calendar-ics-event:" + sha256(
                    f"{source_hash}:{source_digest_value}:{uid_hash}".encode()
                ).hexdigest())
            if record.idempotency_key not in expected_keys:
                raise OutcomeValidationError(
                    "journaled calendar source event key is invalid")
            prior_sources[uid_hash] = data
        pendings = [_pending(intent_value, IMPORT_KIND, source_data,
                             actor, source_key)]
        for event in events:
            uid_hash = sha256(event["uid"].encode("utf-8")).hexdigest()
            occurrence_id = "ics-" + sha256(
                f"{source_hash}:{uid_hash}".encode("ascii")).hexdigest()[:48]
            previous_source = prior_sources.get(uid_hash)
            existing = current.get(occurrence_id)
            if previous_source is not None:
                previous_sequence = previous_source["sequence"]
                if event["sequence"] < previous_sequence:
                    raise OutcomeStaleError(
                        "iCalendar event SEQUENCE is older than the imported version")
                previous_status = previous_source.get("status", "active")
                if (event["sequence"] == previous_sequence
                        and event["status"] != previous_status):
                    raise OutcomeStaleError(
                        "iCalendar status changed without a newer SEQUENCE")
                if (event["status"] == "active"
                        and event["sequence"] == previous_sequence
                        and event["dtstart"] != previous_source["scheduled_at_ms"]
                        and timezone_value == previous_source["default_tzid"]):
                    raise OutcomeStaleError(
                        "iCalendar DTSTART changed without a newer SEQUENCE")
            if event["status"] == "cancelled":
                if previous_source is None or existing is None:
                    raise OutcomeStaleError(
                        "calendar cancellation refers to an unknown imported UID")
                if (event["sequence"] == previous_source["sequence"]
                        and not (previous_source.get("status", "active") == "cancelled"
                                 and existing.get("cancelled"))):
                    raise OutcomeStaleError(
                        "calendar cancellation SEQUENCE must be newer")
                if event["sequence"] < previous_source["sequence"]:
                    raise OutcomeStaleError(
                        "calendar cancellation SEQUENCE is older than the imported version")
                if not existing.get("cancelled"):
                    cancellation_data = {
                        "schema": OCCURRENCE_CANCELLED_SCHEMA,
                        "occurrence_id": occurrence_id,
                        "schedule_revision": existing["revision"],
                        "source_id_hash": source_hash,
                        "source_digest": source_digest,
                        "uid_hash": uid_hash,
                        "sequence": event["sequence"],
                    }
                    pendings.append(_pending(
                        intent_value, OCCURRENCE_CANCELLED_KIND,
                        cancellation_data, actor,
                        f"calendar-occurrence-cancel:{occurrence_id}:revision:{existing['revision']}"))
                schedule_revision = existing["revision"]
            else:
                changed = (existing is None
                           or existing.get("cancelled", False)
                           or existing["scheduled_at_ms"] != event["dtstart"]
                           or existing["policy"] != policy)
                schedule_revision = existing["revision"] + 1 if existing and changed else (
                    existing["revision"] if existing else 1)
                if changed:
                    occurrence_data = {
                        "schema": OCCURRENCE_SCHEMA,
                        "occurrence_id": occurrence_id,
                        "revision": schedule_revision,
                        "scheduled_at_ms": event["dtstart"],
                        "policy": policy,
                        "action": "scheduled" if schedule_revision == 1 else "rescheduled",
                    }
                    pendings.append(_pending(
                        intent_value, EVENT_KIND, occurrence_data, actor,
                        f"calendar-occurrence:{occurrence_id}:revision:{schedule_revision}"))
            source_event_data = {
                "schema": SOURCE_EVENT_SCHEMA,
                "source_id_hash": source_hash,
                "source_digest": source_digest,
                "uid_hash": uid_hash,
                "sequence": event["sequence"],
                "occurrence_id": occurrence_id,
                "schedule_revision": schedule_revision,
                "scheduled_at_ms": (event["dtstart"]
                                     if event["dtstart"] is not None else
                                     existing["scheduled_at_ms"]),
                "default_tzid": timezone_value,
                "status": event["status"],
                "policy": policy,
            }
            pendings.append(_pending(
                intent_value, SOURCE_EVENT_KIND, source_event_data, actor,
                "calendar-ics-event:" + sha256(
                    f"{source_hash}:{source_digest}:{uid_hash}:{policy}:{timezone_value}".encode()
                ).hexdigest()))
        return pendings

    request = {"intent_id": intent_value, "kind": IMPORT_KIND,
               "data": source_data, "correlation_id": None,
               "causation_id": None}
    request_hash = _request_key(R.EVENT_APPENDED, intent_value, request)
    result = store._execute(build, idempotency_key=source_key,
                             request_hash=request_hash)
    created_schedules = sum(
        record.payload.get("kind") == EVENT_KIND for record in result.records)
    cancelled_schedules = sum(
        record.payload.get("kind") == OCCURRENCE_CANCELLED_KIND
        for record in result.records)
    return {
        "schema": IMPORT_SCHEMA,
        "intent_id": intent_value,
        "source_id_hash": source_hash,
        "source_digest": source_digest,
        "policy": policy,
        "default_tzid": timezone_value,
        "event_count": len(events),
        "scheduled_count": created_schedules,
        "cancelled_count": cancelled_schedules,
        "duplicate": result.duplicate,
        "event_ref": result.records[0].record_id if result.records else None,
    }


__all__ = ["IMPORT_SCHEMA", "import_ics_calendar", "import_ics_calendar_bytes"]
