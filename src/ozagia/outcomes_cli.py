"""Durable ``ozagia outcomes`` views and bounded effect commands.

    ozagia outcomes show INTENT [--events-limit N]
    ozagia outcomes list [--limit N]
    ozagia outcomes events INTENT [--after SEQ] [--limit N]
    ozagia outcomes return-to-work INTENT [--after SEQ] [--limit N]
    ozagia outcomes evidence record --intent ID --source NAME --method NAME \
        --revision-hash HASH --refs-file FILE --freshness current --idempotency-key KEY
    ozagia outcomes attempt start --intent ID --work-id ID --idempotency-key KEY
    ozagia outcomes attempt finish --intent ID --attempt-id ID --outcome NAME \
        --detail TEXT --idempotency-key KEY
    ozagia outcomes quota admit --intent ID --work-id ID --reservation-id ID \
        --units N --unit UNIT --windows-file FILE --required-window-ids-file FILE
    ozagia outcomes quota settle --intent ID --reservation-id ID \
        --disposition settled|released [--actual-units N]
    ozagia outcomes quota list --intent ID
    ozagia outcomes telemetry-config-check --config-file FILE
    ozagia outcomes forecast from-measurements --intent ID --forecast-id ID \
        --run-ids-file FILE --followup-at-ms MS --deadline-ms MS
    ozagia outcomes forecast from-attempts --intent ID --forecast-id ID \
        --attempt-ids-file FILE --followup-at-ms MS --deadline-ms MS
    ozagia outcomes forecast list --intent ID [--limit N]
    ozagia outcomes calendar-notification-reconcile --intent ID \
        --notification-id ID --message-id ID --base-url LOOPBACK_URL
    ozagia outcomes work-add --intent ID --title TEXT [--work-id ID]
    ozagia outcomes work-interrupt --intent ID --work-id ID --cause NAME --reason TEXT
    ozagia outcomes work-cancel-request --intent ID --work-id ID --effect-key KEY \
        --cause NAME --reason TEXT --idempotency-key KEY
    ozagia outcomes work-cancel-finalize --intent ID --request-ref REF
    ozagia outcomes workflow-set --intent ID --nodes-file FILE --edges-file FILE
    ozagia outcomes workflow-branch-gate --intent ID --branch ID --outcome NAME --gate-id ID
    ozagia outcomes consultation-respond --intent ID --work-id ID --policy-file FILE \
        --response-id ID --outcome NAME --observed-at-ms MS
    ozagia outcomes consultation-status --intent ID --work-id ID [--policy-file FILE]
    ozagia outcomes consultation-gate --intent ID --work-id ID --outcome NAME --gate-id ID
    ozagia outcomes decision-record --intent ID --gate-id ID --decision approved|rejected
    ozagia outcomes workflow-branch-select --intent ID --branch ID --outcome NAME --decision-ref REF
    ozagia outcomes consultation-resolve --intent ID --work-id ID --outcome NAME \
        --gate-id ID --decision-ref REF
    ozagia outcomes expertise-export --intent ID --expertise-id ID --version N --output FILE
    ozagia outcomes expertise-import --intent ID --scope-ref REF --input FILE
    ozagia outcomes expertise-fetch --intent ID --scope-ref REF --expertise-id ID \
        --version N --url HTTPS_URL --allowed-host HOST --trusted-public-key PEM
    ozagia outcomes expertise-signature --input FILE --private-key PEM --output FILE
    ozagia outcomes expertise-activate|expertise-revoke --intent ID --expertise-id ID \
        --version N --scope-ref REF
    ozagia outcomes expertise-score --cases-file FILE
    ozagia outcomes expertise-list --intent ID
    ozagia outcomes effect --intent ID --attempt ID --target PATH \
        --expected-base SHA256 --new-text-file FILE
    ozagia outcomes effect-local --intent ID --attempt ID --target PATH \
        --expected-base SHA256 --new-text-file FILE
    ozagia outcomes reconcile --intent ID --attempt ID --effect-key KEY \
        --resolution applied --new-hash SHA256
    ozagia outcomes validate --intent ID --effect-key KEY
    ozagia outcomes validate --intent ID --effect-key KEY \
        --test-argv-json '["python", "-m", "pytest", "-q"]'

Every command takes ``--root R``, ``--state-dir DIR`` and ``--json``. Read
commands only inspect the durable journal. The explicit ``effect`` command
uses the configured host capability endpoint. ``effect-local`` applies one
exact edit inside the selected Ozagia root through the local atomic edit
transaction and durable outcome journal.

Branch choices use three explicit local commands: create the exact required
gate, record an operator decision, then select using that decision reference.
Consultation responses through the CLI require an interactive, exact
confirmation and use the local OS account as respondent/actor identity. The
manual adapter refuses approval writes because actor labels do not authenticate
identity. The CLI can request a gate and resolve an independently approved
result but is the only current human decision path.
`decision-record` requires an interactive terminal and a gate-specific typed
confirmation. Its actor label is derived locally for audit and is not a
multi-user identity or policy engine. Noninteractive callers must obtain an
independent operator decision through an authorized integration.

Local ntfy notifications disable message caching by default. The notification
reconciliation command performs a bounded exact-ID lookup against the explicit
loopback server, checks topic and journaled content digest, then records only a
TTY-confirmed server-cache observation. It never sends or retries; it does not
prove that a subscriber received or read the notification. Use
``--cache-mode server-default`` only after configuring a short retention window
on the local ntfy service.

`expertise-fetch` performs a bounded read-only GET from one exact allowlisted
host, requires HTTPS outside explicitly enabled loopback tests, refuses
redirects, and verifies the requested package ID/version, digest, and detached
Ed25519 signature against a locally pinned PEM key before importing it into
the canonical journal. The imported version remains inactive until explicitly
evaluated and activated; the endpoint's public key is never trusted by itself.

Standalone use::

    python -m ozagia.outcomes_cli show INTENT --root R --state-dir DIR --json

The CLI command is registered in ``ozagia.cli``.
"""

from __future__ import annotations

import argparse
from collections.abc import Mapping
import json
import os
import stat
import sys
import tempfile
import time
from getpass import getuser
from pathlib import Path
from typing import Any

from ozagia.config import repo_root
from ozagia.core.outcomes.errors import (
    OutcomeError,
    OutcomeNotFoundError,
    OutcomeStaleError,
    OutcomeTransitionError,
    OutcomeValidationError,
)
from ozagia.core.outcomes.store import (
    DEFAULT_ACTIVE,
    DEFAULT_EVENTS,
    DEFAULT_FOLLOW,
    OutcomeStore,
)
from ozagia.core.outcomes.operator_confirmation import (
    confirm_local_evidence,
    confirm_local_gate_decision,
    evidence_confirmation_digest,
)
from ozagia.core.outcomes.effects import (
    DEFAULT_MAX_BYTES,
    EffectAdapter,
    EffectRequest,
    recorded_effect_result,
)
from ozagia.core.outcomes import records as outcome_records
from ozagia.integrations.outcomes.dev_manager import (
    HOST_EFFECT_MAX_BYTES,
    AdapterConfigurationError,
    BindingError,
    HostEffectCapability,
)
from ozagia.integrations.outcomes.host_client import compose_host_backed_adapter
from ozagia.integrations.outcomes.manual import ManualOutcomesAdapter
from ozagia.integrations.outcomes.settings_skill import (
    TRUSTED_SETTINGS_POLICY_REF,
    apply_settings,
    create_settings_gate,
    preview_settings,
    rollback_settings,
)
from ozagia.core.outcomes.view import (
    KIND_LIST,
    VIEW_SCHEMA,
    list_view,
    view,
)
from ozagia.core.outcomes.validation import validate_effect
from ozagia.core.outcomes.measurements import (
    record_measurement,
    summarize_measurements,
)
from ozagia.core.outcomes.return_summary import return_to_work_summary
from ozagia.core.outcomes.consultations import (
    create_consultation_gate,
    record_consultation_response,
    resolve_consultation,
)
from ozagia.core.outcomes.expertise import (
    MAX_CONTENT_CHARS,
    activate_expertise as activate_expertise_version,
    check_expertise_readiness,
    define_expertise,
    project_expertise,
    revoke_expertise as revoke_expertise_version,
)
from ozagia.core.outcomes.expertise_eval import score_held_out_comparison
from ozagia.core.outcomes.expertise_package import (
    MAX_PACKAGE_BYTES,
    export_expertise_package,
    import_expertise_package,
    import_signed_expertise_package,
    parse_expertise_package,
    serialize_expertise_package,
)
from ozagia.core.outcomes.expertise_package_signing import (
    MAX_SIGNATURE_BYTES,
    parse_expertise_package_signature,
    sign_expertise_package,
)
from ozagia.integrations.outcomes.expertise_fetch import (
    fetch_signed_expertise_package,
)
from ozagia.core.outcomes.forecast import (
    project_forecasts,
    record_forecast_from_attempts,
    record_forecast_from_measurements,
)
from ozagia.core.outcomes.quota import (
    admit_work as admit_quota,
    project_quota,
    settle_work as settle_quota,
)
from ozagia.core.outcomes.calendar_events import (
    apply_due_advisory_timeout_fallbacks,
    apply_advisory_timeout_fallback,
    due_occurrences,
)
from ozagia.core.outcomes.calendar_notifications import (
    project_notifications,
    record_notification_reconciliation,
)
from ozagia.integrations.outcomes.calendar_file_source import ICSFileSource
from ozagia.integrations.outcomes.calendar_url_source import (
    HTTPSICSCalendarSource,
)
from ozagia.integrations.outcomes.telemetry_baseline_config import (
    load_aggregate_download_config,
)
from ozagia.core.outcomes.telemetry_queue import prepare_batch
from ozagia.core.outcomes.telemetry_baseline import (
    import_local_aggregate_baseline, compare_pooled_to_local,
    request_baseline_review, build_estimator_inputs,
)
from ozagia.core.outcomes.telemetry_membership import (
    RELEASE_EVENT, verify_and_record_membership, resolve_membership_release,
)
from ozagia.integrations.outcomes.calendar_notification_dispatch import (
    dispatch_due_local_notification,
    dispatch_local_notification,
)
from ozagia.integrations.outcomes.calendar_notify_supervisor import (
    supervise_ics_notifications,
)
from ozagia.integrations.outcomes.local_policy import (
    LocalOutcomesPolicy,
    load_local_outcomes_policy,
)
from ozagia.integrations.outcomes.local_ntfy import (
    LocalNtfyError,
    LocalNtfyNotifier,
)
from ozagia.core.outcomes.records import workflow_branch_action_digest
from ozagia.core.outcomes.workflow_contracts import (
    selected_branch_children,
    validate_consultation_policy,
)

PROG = "ozagia outcomes"


def _common(parser: argparse.ArgumentParser) -> argparse.ArgumentParser:
    parser.add_argument("--root", default=None, help="repository root")
    parser.add_argument("--state-dir", default=None,
                        help="explicit outcome state directory")
    parser.add_argument("--json", action="store_true",
                        help="print versioned JSON")
    return parser


def _add_commands(parser: argparse.ArgumentParser) -> None:
    sub = parser.add_subparsers(dest="action", required=True)
    recovery = _common(sub.add_parser(
        "recover", help="preview journal recovery; use --apply to truncate a torn tail"))
    recovery.add_argument("--apply", action="store_true",
                          help="apply recovery after reviewing the preview")
    show = _common(sub.add_parser(
        "show", help="show one intent as ozagia.outcomes.view.v1"))
    show.add_argument("intent", help="intent id")
    delta = _common(sub.add_parser('delta', help='synchronize and show the OzmaDelta point for an intent'))
    delta.add_argument('intent', help='intent id')
    show.add_argument("--events-limit", type=int, default=DEFAULT_EVENTS,
                      help=f"recent event rows (default {DEFAULT_EVENTS})")
    listing = _common(sub.add_parser(
        "list", help="list bounded intent rows"))
    listing.add_argument("--limit", type=int, default=DEFAULT_ACTIVE,
                         help=f"maximum rows (default {DEFAULT_ACTIVE})")
    events = _common(sub.add_parser(
        "events", help="read the journal event cursor for one intent"))
    events.add_argument("intent", help="intent id")
    events.add_argument("--after", type=int, default=0,
                        help="exclusive sequence cursor (default 0)")
    events.add_argument("--limit", type=int, default=DEFAULT_FOLLOW,
                        help=f"maximum records (default {DEFAULT_FOLLOW})")
    evidence = _common(sub.add_parser(
        "evidence", help="record locally confirmed outcome evidence"))
    evidence_actions = evidence.add_subparsers(
        dest="evidence_action", required=True)
    evidence_record = _common(evidence_actions.add_parser(
        "record", help=("record a bounded evidence claim after exact "
                        "interactive terminal confirmation")))
    evidence_record.add_argument("--intent", required=True, help="intent ID")
    evidence_record.add_argument("--evidence-id", help="stable evidence ID")
    evidence_record.add_argument("--source", required=True,
                                 help="evidence source label")
    evidence_record.add_argument("--method", required=True,
                                 help="collection or verification method")
    evidence_record.add_argument("--freshness", required=True,
                                 choices=sorted(outcome_records.EVIDENCE_FRESHNESS),
                                 help="freshness classification")
    evidence_record.add_argument("--revision-hash", required=True,
                                 help="exact intent revision being evidenced")
    evidence_record.add_argument("--refs-file", required=True,
                                 help="bounded JSON array of evidence references")
    evidence_record.add_argument("--artifact-digest",
                                 help="optional artifact digest/reference")
    evidence_record.add_argument("--coverage",
                                 help="optional coverage description")
    evidence_record.add_argument("--detail",
                                 help="optional concise evidence note")
    evidence_record.add_argument("--idempotency-key", required=True,
                                 help="stable key for retrying this exact record")
    attempt = _common(sub.add_parser(
        "attempt", help="queue, start and finish canonical work attempts"))
    attempt_actions = attempt.add_subparsers(
        dest="attempt_action", required=True)
    attempt_queue = _common(attempt_actions.add_parser(
        "queue", help="reserve one claimable work item as a queued attempt"))
    attempt_queue.add_argument("--intent", required=True, help="intent ID")
    attempt_queue.add_argument("--work-id", required=True, help="claimable work ID")
    attempt_queue.add_argument("--attempt-id", help="stable attempt ID")
    attempt_queue.add_argument("--worker-ref", help="worker reference")
    attempt_queue.add_argument("--assignment-ref", help="assignment reference")
    attempt_queue.add_argument("--baseline-ref", help="baseline reference")
    attempt_queue.add_argument("--lease-generation", type=int, default=1,
                               help="lease generation (default 1)")
    attempt_queue.add_argument("--lease-ref", help="lease reference")
    attempt_queue.add_argument(
        "--revision-hash", help="require this exact current intent revision")
    attempt_queue.add_argument("--idempotency-key", required=True,
                               help="stable key for retrying this exact queue")
    attempt_start = _common(attempt_actions.add_parser(
        "start", help="start one ready work item as a durable attempt"))
    attempt_start.add_argument("--intent", required=True, help="intent ID")
    attempt_start.add_argument("--work-id", required=True, help="ready work ID")
    attempt_start.add_argument("--attempt-id", help="stable attempt ID")
    attempt_start.add_argument("--worker-ref", help="worker reference")
    attempt_start.add_argument("--lease-generation", type=int,
                                help="lease generation (default 1)")
    attempt_start.add_argument("--lease-ref", help="lease reference")
    attempt_start.add_argument(
        "--quota-reservation-id",
        help="canonical quota reservation for an active hard-window admission")
    attempt_start.add_argument("--revision-hash",
                                help="expected current intent revision hash")
    attempt_start.add_argument("--idempotency-key", required=True,
                                help="stable key for retrying this exact start")
    attempt_finish = _common(attempt_actions.add_parser(
        "finish", help="finish one running attempt with an explicit outcome"))
    attempt_finish.add_argument("--intent", required=True, help="intent ID")
    attempt_finish.add_argument("--attempt-id", required=True,
                                help="running attempt ID")
    attempt_finish.add_argument("--outcome", required=True,
                                choices=outcome_records.ATTEMPT_OUTCOMES,
                                help=("terminal attempt outcome; succeeded "
                                      "requires current-revision evidence and "
                                      "is not verification"))
    attempt_finish.add_argument("--detail", required=True,
                                help="concise reason/result for the terminal outcome")
    attempt_finish.add_argument("--evidence-refs-file",
                                help=("bounded JSON array of evidence refs "
                                      "(max 64); succeeded requires refs to "
                                      "resolve to current-revision evidence"))
    attempt_finish.add_argument("--lease-generation", type=int,
                                help="expected current lease generation")
    attempt_finish.add_argument("--idempotency-key", required=True,
                                help="stable key for retrying this exact finish")
    quota = _common(sub.add_parser(
        "quota", help="admit, inspect and settle bounded local quota reservations"))
    quota_actions = quota.add_subparsers(dest="quota_action", required=True)
    quota_admit = _common(quota_actions.add_parser(
        "admit", help="reserve work against caller-supplied quota windows"))
    quota_admit.add_argument("--intent", required=True, help="intent ID")
    quota_admit.add_argument("--work-id", required=True, help="queued work ID")
    quota_admit.add_argument("--reservation-id", required=True,
                             help="stable reservation ID")
    quota_admit.add_argument("--units", required=True, type=int,
                             help="conservative requested units")
    quota_admit.add_argument("--unit", required=True,
                             help="unit label shared by all windows")
    quota_admit.add_argument("--windows-file", required=True,
                             help="bounded JSON array of observed quota windows")
    quota_admit.add_argument("--required-window-ids-file", required=True,
                             help="JSON array of hard windows that must be enforced")
    quota_admit.add_argument("--now-ms", type=int,
                             help="observation/admission time override for fixtures")
    quota_settle = _common(quota_actions.add_parser(
        "settle", help="settle a completed reservation or release unused work"))
    quota_settle.add_argument("--intent", required=True, help="intent ID")
    quota_settle.add_argument("--reservation-id", required=True,
                              help="reservation to settle")
    quota_settle.add_argument("--disposition", required=True,
                              choices=("settled", "released"))
    quota_settle.add_argument("--actual-units", type=int, default=0,
                              help="measured actual units (default 0)")
    quota_settle.add_argument("--now-ms", type=int,
                              help="settlement time override for fixtures")
    quota_list = _common(quota_actions.add_parser(
        "list", help="read replay-validated quota reservations"))
    quota_list.add_argument("--intent", required=True, help="intent ID")
    telemetry_config_check = _common(sub.add_parser(
        "telemetry-config-check",
        help="validate and inspect a local aggregate download config"))
    telemetry_config_check.add_argument(
        "--config-file", required=True,
        help="explicit bounded local aggregate-download JSON config")
    telemetry_review = _common(sub.add_parser(
        "telemetry-baseline-review",
        help="compare local telemetry and request the exact review gate"))
    telemetry_review.add_argument("--intent", required=True)
    telemetry_review.add_argument("--config-file", required=True)
    telemetry_review.add_argument("--aggregate-file", required=True)
    telemetry_review.add_argument("--observations-file", required=True)
    telemetry_review.add_argument("--membership-bundle-file", required=True,
                                  help="signed local roster and member attestations")
    telemetry_review.add_argument("--period", required=True, help="YYYY-MM")
    telemetry_review.add_argument("--gate-id", required=True)
    telemetry_review.add_argument("--now-ms", type=int)
    telemetry_estimator = _common(sub.add_parser(
        "telemetry-estimator-inputs",
        help="build reviewed local estimator inputs after exact approval"))
    telemetry_estimator.add_argument("--intent", required=True)
    telemetry_estimator.add_argument("--config-file", required=True)
    telemetry_estimator.add_argument("--aggregate-file", required=True)
    telemetry_estimator.add_argument("--observations-file", required=True)
    telemetry_estimator.add_argument("--membership-event-ref", required=True)
    telemetry_estimator.add_argument("--period", required=True, help="YYYY-MM")
    telemetry_estimator.add_argument("--gate-id", required=True)
    telemetry_estimator.add_argument("--now-ms", type=int)
    return_work = _common(sub.add_parser(
        "return-to-work",
        help="summarize bounded progress since a journal cursor"))
    return_work.add_argument("intent", help="intent id")
    return_work.add_argument("--after", type=int, default=0,
                             help="exclusive journal cursor (default 0)")
    return_work.add_argument("--limit", type=int, default=100,
                             help="maximum milestones (default 100)")
    timeout_fallback = _common(sub.add_parser(
        "advisory-timeout",
        help="record a due notify occurrence's conservative timeout hold"))
    timeout_fallback.add_argument("--intent", required=True,
                                  help="intent ID")
    timeout_fallback.add_argument("--occurrence-id", required=True,
                                  help="scheduled occurrence ID")
    timeout_fallback.add_argument("--schedule-revision", required=True,
                                  type=int, help="current schedule revision")
    timeout_fallback.add_argument("--work-id", required=True,
                                  help="current work item for the reevaluation")
    timeout_fallback.add_argument("--timeout-ms", required=True, type=int,
                                  help="advisory timeout duration in milliseconds")
    timeout_scan = _common(sub.add_parser(
        "advisory-timeout-scan",
        help="catch up overdue advisory holds from a local supervisor"))
    timeout_scan.add_argument("--intent", required=True, help="intent ID")
    timeout_scan.add_argument("--work-map-file", required=True,
                              help="bounded JSON object mapping occurrence IDs to work IDs")
    timeout_scan.add_argument("--timeout-ms", required=True, type=int,
                               help="advisory timeout duration in milliseconds")
    timeout_scan.add_argument("--limit", type=int, default=100,
                               help="maximum due schedules to scan (maximum 1000)")
    calendar_import = _common(sub.add_parser(
        "calendar-import",
        help="import a bounded one-shot local iCalendar export"))
    calendar_import.add_argument("--intent", required=True, help="intent ID")
    calendar_import.add_argument("--ics-file", required=True,
                                 help="local .ics file to read")
    calendar_import.add_argument("--source-id", required=True,
                                 help="stable private label for this calendar source")
    calendar_import.add_argument("--policy", choices=("inspect", "notify", "proceed"),
                                 default="inspect",
                                 help="scheduled policy (default inspect; no work runs during import)")
    calendar_import.add_argument("--default-timezone", default="UTC",
                                 help=("IANA timezone for DATE-only events "
                                       "(default UTC; pinned in the import fact)"))
    calendar_due = _common(sub.add_parser(
        "calendar-due",
        help="list a bounded snapshot of due occurrences without dispatch"))
    calendar_due.add_argument("--intent", required=True, help="intent ID")
    calendar_due.add_argument("--after-occurrence-id",
                              help="exclusive occurrence cursor")
    calendar_due.add_argument("--snapshot-seq", type=int,
                              help="journal snapshot from the first page")
    calendar_due.add_argument("--limit", type=int, default=100,
                              help="page size (default 100; maximum 1000)")
    calendar_notify = _common(sub.add_parser(
        "calendar-notify-local",
        help="send one explicit advisory to a loopback ntfy service"))
    calendar_notify.add_argument("--intent", required=True, help="intent ID")
    calendar_notify.add_argument("--occurrence-id", required=True,
                                 help="due notify occurrence ID")
    calendar_notify.add_argument("--schedule-revision", required=True,
                                 type=int, help="current occurrence revision")
    calendar_notify.add_argument("--base-url", required=True,
                                 help="loopback ntfy origin with explicit port")
    calendar_notify.add_argument("--topic", required=True,
                                 help="local ntfy topic")
    calendar_notify.add_argument("--title", required=True,
                                 help="notification title (maximum 256 chars)")
    calendar_notify.add_argument("--message-file", required=True,
                                 help="UTF-8 body file (maximum 4096 bytes)")
    calendar_notify.add_argument("--now-ms", type=int,
                                 help="evaluation timestamp override for fixtures")
    cache_mode_default = os.environ.get("OZAGIA_NTFY_CACHE_MODE", "disabled")
    calendar_notify.add_argument("--cache-mode", choices=("disabled", "server-default"),
                                 default=cache_mode_default,
                                 help="local ntfy cache policy (default disabled)")
    calendar_notify_due = _common(sub.add_parser(
        "calendar-notify-due-local",
        help=("hold one due notify occurrence and send one loopback advisory")))
    calendar_notify_due.add_argument("--intent", required=True, help="intent ID")
    calendar_notify_due.add_argument("--occurrence-id", required=True,
                                     help="current due occurrence ID")
    calendar_notify_due.add_argument("--schedule-revision", required=True,
                                     type=int, help="current occurrence revision")
    calendar_notify_due.add_argument("--work-id", required=True,
                                     help="work item to keep on hold")
    calendar_notify_due.add_argument("--base-url", required=True,
                                     help="loopback ntfy origin with explicit port")
    calendar_notify_due.add_argument("--topic", required=True,
                                     help="local ntfy topic")
    calendar_notify_due.add_argument("--title", required=True,
                                     help="notification title (maximum 256 chars)")
    calendar_notify_due.add_argument("--message-file", required=True,
                                     help="UTF-8 body file (maximum 4096 bytes)")
    calendar_notify_due.add_argument("--now-ms", type=int,
                                     help="evaluation timestamp override for fixtures")
    calendar_notify_due.add_argument("--cache-mode", choices=("disabled", "server-default"),
                                     default=cache_mode_default,
                                     help="local ntfy cache policy (default disabled)")
    calendar_notify_supervisor = _common(sub.add_parser(
        "calendar-notify-supervise-local",
        help=("poll one local or allowlisted HTTPS ICS snapshot and send a "
              "bounded page of explicitly routed loopback advisories")))
    calendar_notify_supervisor.add_argument("--intent", required=True,
                                             help="intent ID")
    calendar_source = calendar_notify_supervisor.add_mutually_exclusive_group(
        required=True)
    calendar_source.add_argument("--ics-file",
                                  help="user-maintained ICS export")
    calendar_source.add_argument("--ics-url",
                                  help="public HTTPS iCalendar feed URL")
    calendar_notify_supervisor.add_argument(
        "--allowed-calendar-host",
        help="exact HTTPS hostname permitted for --ics-url (must match its host)")
    calendar_notify_supervisor.add_argument("--source-id", required=True,
                                             help="stable local calendar label")
    calendar_notify_supervisor.add_argument("--routes-file", required=True,
                                             help="occurrence routing JSON object")
    calendar_notify_supervisor.add_argument("--base-url", required=True,
                                             help="loopback ntfy origin with explicit port")
    calendar_notify_supervisor.add_argument("--default-timezone", default="UTC",
                                             help="timezone for DATE-only events")
    calendar_notify_supervisor.add_argument("--limit", type=int, default=50,
                                             help="maximum occurrences per run (1–100)")
    calendar_notify_supervisor.add_argument("--after-occurrence-id",
                                             help="exclusive continuation cursor")
    calendar_notify_supervisor.add_argument("--snapshot-seq", type=int,
                                             help="journal snapshot from prior page")
    calendar_notify_supervisor.add_argument(
        "--cache-mode", choices=("disabled", "server-default"),
        default=cache_mode_default,
        help="local ntfy cache policy (default disabled)")
    calendar_notify_reconcile = _common(sub.add_parser(
        "calendar-notification-reconcile",
        help=("reconcile a pending local notice from its exact cached ntfy "
              "message receipt; never sends")))
    calendar_notify_reconcile.add_argument("--intent", required=True,
                                           help="intent ID")
    calendar_notify_reconcile.add_argument("--notification-id", required=True,
                                           help="journaled notification ID")
    calendar_notify_reconcile.add_argument("--message-id", required=True,
                                           help="exact message ID from local ntfy")
    calendar_notify_reconcile.add_argument("--base-url", required=True,
                                           help="loopback ntfy origin with explicit port")
    forecast = _common(sub.add_parser(
        "forecast", help="record or replay local empirical forecasts"))
    forecast_actions = forecast.add_subparsers(
        dest="forecast_action", required=True)
    forecast_measurements = _common(forecast_actions.add_parser(
        "from-measurements",
        help="record from an explicitly selected journaled measurement cohort"))
    forecast_measurements.add_argument("--intent", required=True,
                                       help="intent ID")
    forecast_measurements.add_argument("--forecast-id", required=True,
                                       help="stable ID for idempotent forecast recording")
    forecast_measurements.add_argument("--run-ids-file", required=True,
                                       help="bounded JSON array of selected run IDs")
    forecast_measurements.add_argument("--followup-at-ms", required=True,
                                       type=int, help="cohort follow-up time in epoch ms")
    forecast_measurements.add_argument("--deadline-ms", required=True,
                                       type=int, help="deadline horizon in ms")
    forecast_measurements.add_argument("--minimum-sample-size", type=int,
                                       default=5, help="minimum observed sample (default 5)")
    forecast_attempts = _common(forecast_actions.add_parser(
        "from-attempts",
        help="record from an explicitly selected canonical attempt cohort"))
    forecast_attempts.add_argument("--intent", required=True,
                                   help="intent ID")
    forecast_attempts.add_argument("--forecast-id", required=True,
                                   help="stable ID for idempotent forecast recording")
    forecast_attempts.add_argument("--attempt-ids-file", required=True,
                                   help="bounded JSON array of selected attempt IDs")
    forecast_attempts.add_argument("--followup-at-ms", required=True,
                                   type=int, help="cohort follow-up time in epoch ms")
    forecast_attempts.add_argument("--deadline-ms", required=True,
                                   type=int, help="deadline horizon in ms")
    forecast_attempts.add_argument("--minimum-sample-size", type=int,
                                   default=5, help="minimum observed sample (default 5)")
    forecast_list = _common(forecast_actions.add_parser(
        "list", help="replay and list saved forecasts for one intent"))
    forecast_list.add_argument("--intent", required=True, help="intent ID")
    forecast_list.add_argument("--limit", type=int, default=100,
                               help="maximum returned forecasts (default 100)")
    work_add = _common(sub.add_parser(
        "work-add", help="add one work item to the current intent revision"))
    work_add.add_argument("--intent", required=True, help="intent ID")
    work_add.add_argument("--title", required=True, help="bounded work title")
    work_add.add_argument("--work-id", help="stable work ID (generated by default)")
    work_add.add_argument("--kind", default="task",
                          help="work kind (default: task)")
    work_add.add_argument("--revision-hash",
                          help="current intent revision precondition")
    work_add.add_argument("--project-link-id",
                          help="exact active project link for this work")
    work_add.add_argument("--context-ref", action="append", default=[],
                          metavar="REF",
                          help="context reference; may be repeated")
    work_add.add_argument("--depends-on", action="append", default=[],
                          metavar="WORK_ID",
                          help="same-intent prerequisite; may be repeated")
    work_add.add_argument("--idempotency-key",
                          help="stable key for retrying this exact request")
    work_interrupt = _common(sub.add_parser(
        "work-interrupt",
        help="stop one active work item through the canonical journal"))
    work_interrupt.add_argument("--intent", required=True, help="intent ID")
    work_interrupt.add_argument("--work-id", required=True, help="work item ID")
    work_interrupt.add_argument(
        "--cause", required=True,
        choices=tuple(sorted(outcome_records.WORK_INTERRUPTION_CAUSES)),
        help="operator_stop, timeout, or project-scope revocation")
    work_interrupt.add_argument("--reason", required=True,
                                help="bounded reason for the interruption")
    work_interrupt.add_argument(
        "--expected-revision-hash",
        help="optional current intent revision precondition")
    work_interrupt.add_argument(
        "--revocation-ref",
        help="exact project-scope revoke record; required for revocation")
    work_interrupt.add_argument(
        "--idempotency-key", help="stable key for retrying this exact request")
    work_cancel_request = _common(sub.add_parser(
        "work-cancel-request",
        help="journal a nonterminal request to cancel one active effect"))
    work_cancel_request.add_argument("--intent", required=True,
                                     help="intent ID")
    work_cancel_request.add_argument("--work-id", required=True,
                                     help="active work item ID")
    work_cancel_request.add_argument("--attempt-id", required=True,
                                     help="exact active attempt ID")
    work_cancel_request.add_argument("--effect-ref", required=True,
                                     help="exact unresolved effect record ID")
    work_cancel_request.add_argument("--lease-generation", required=True,
                                     type=int, help="active attempt lease generation")
    work_cancel_request.add_argument(
        "--cause", required=True,
        choices=tuple(sorted(outcome_records.WORK_INTERRUPTION_CAUSES)),
        help="operator_stop, timeout, or project-scope revocation")
    work_cancel_request.add_argument("--reason", required=True,
                                    help="bounded cancellation reason")
    work_cancel_request.add_argument(
        "--expected-revision-hash", required=True,
        help="current intent revision pinned to the active effect")
    work_cancel_request.add_argument(
        "--idempotency-key", required=True,
        help="stable key for retrying this exact request")
    work_cancel_finalize = _common(sub.add_parser(
        "work-cancel-finalize",
        help="finish a cancellation request after effect receipt reconciliation"))
    work_cancel_finalize.add_argument("--intent", required=True,
                                      help="intent ID")
    work_cancel_finalize.add_argument("--request-ref", required=True,
                                      help="cancellation request record ID")
    work_retry = _common(sub.add_parser(
        "work-retry",
        help="requeue one failed work item on the current revision"))
    work_retry.add_argument("--intent", required=True, help="intent ID")
    work_retry.add_argument("--work-id", required=True, help="failed work ID")
    work_retry.add_argument("--reason", default="retry requested",
                            help="bounded retry reason")
    work_retry.add_argument("--idempotency-key", required=True,
                            help="stable key for retrying this exact request")
    workflow_set = _common(sub.add_parser(
        "workflow-set",
        help="validate and persist the current revision's complete work graph"))
    workflow_set.add_argument("--intent", required=True, help="intent ID")
    workflow_set.add_argument(
        "--nodes-file", required=True,
        help="JSON object keyed by every current-revision work ID; values are workflow_node.v1")
    workflow_set.add_argument(
        "--edges-file", required=True,
        help="JSON array of typed workflow_edge.v1 objects")
    workflow_set.add_argument("--revision-hash",
                              help="current intent revision precondition")
    workflow_set.add_argument("--idempotency-key",
                              help="stable key for retrying this exact request")
    branch_gate = _common(sub.add_parser(
        "workflow-branch-gate",
        help="record a required gate for one declared branch outcome"))
    branch_gate.add_argument("--intent", required=True, help="intent ID")
    branch_gate.add_argument("--branch", required=True, help="branch work ID")
    branch_gate.add_argument("--outcome", required=True,
                             help="declared branch outcome")
    branch_gate.add_argument("--gate-id", required=True,
                             help="stable gate ID")
    branch_gate.add_argument("--idempotency-key",
                             help="stable key for retrying this exact request")
    branch_gate.add_argument("--actor",
                             help="audit label only; not authenticated identity")
    consultation_respond = _common(sub.add_parser(
        "consultation-respond",
        help="journal one advisory response for a consultation work item"))
    consultation_respond.add_argument("--intent", required=True, help="intent ID")
    consultation_respond.add_argument("--work-id", required=True,
                                      help="consultation work ID")
    consultation_respond.add_argument("--policy-file", required=True,
                                      help="JSON consultation_policy.v1 snapshot")
    consultation_respond.add_argument("--response-id", required=True,
                                      help="stable idempotent response ID")
    consultation_respond.add_argument("--outcome", required=True,
                                      help="one policy outcome label")
    consultation_respond.add_argument("--observed-at-ms", type=int, required=True,
                                      help="response observation time in epoch ms")
    consultation_status = _common(sub.add_parser(
        "consultation-status",
        help="read consultation status without changing the journal"))
    consultation_status.add_argument("--intent", required=True,
                                     help="intent ID")
    consultation_status.add_argument("--work-id", required=True,
                                     help="consultation work ID")
    consultation_status.add_argument("--policy-file",
                                     help="JSON consultation_policy.v1 snapshot; required before the first response")
    consultation_gate = _common(sub.add_parser(
        "consultation-gate",
        help="request approval for a threshold-ready consultation outcome"))
    consultation_gate.add_argument("--intent", required=True, help="intent ID")
    consultation_gate.add_argument("--work-id", required=True,
                                   help="consultation work ID")
    consultation_gate.add_argument("--outcome", required=True,
                                   help="operator-selected allowed outcome")
    consultation_gate.add_argument("--gate-id", required=True,
                                   help="stable gate ID")
    consultation_gate.add_argument("--idempotency-key",
                                   help="stable key for retrying this exact request")
    consultation_gate.add_argument("--actor",
                                   help="audit label only; not authenticated identity")
    decision_record = _common(sub.add_parser(
        "decision-record",
        help="record an explicit decision for an existing gate"))
    decision_record.add_argument("--intent", required=True, help="intent ID")
    decision_record.add_argument("--gate-id", required=True, help="gate ID")
    decision_record.add_argument("--decision", required=True,
                                 choices=("approved", "rejected"))
    decision_record.add_argument("--detail", help="bounded audit note")
    decision_record.add_argument("--idempotency-key",
                                 help="stable key for retrying this exact request")
    branch_select = _common(sub.add_parser(
        "workflow-branch-select",
        help="record a declared branch outcome using an approved decision"))
    branch_select.add_argument("--intent", required=True, help="intent ID")
    branch_select.add_argument("--branch", required=True, help="branch work ID")
    branch_select.add_argument("--outcome", required=True,
                               help="declared branch outcome")
    branch_select.add_argument("--decision-ref", required=True,
                               help="record ID of the approved gate decision")
    branch_select.add_argument("--idempotency-key",
                               help="stable key for retrying this exact request")
    branch_select.add_argument(
        "--actor", help="audit label only; not authenticated identity")
    consultation_resolve = _common(sub.add_parser(
        "consultation-resolve",
        help="resolve consultation work using its exact approved gate"))
    consultation_resolve.add_argument("--intent", required=True, help="intent ID")
    consultation_resolve.add_argument("--work-id", required=True,
                                      help="consultation work ID")
    consultation_resolve.add_argument("--outcome", required=True,
                                      help="outcome named by the approved gate")
    consultation_resolve.add_argument("--gate-id", required=True,
                                      help="consultation approval gate ID")
    consultation_resolve.add_argument("--decision-ref", required=True,
                                      help="record ID from decision-record approved")
    consultation_resolve.add_argument("--idempotency-key",
                                      help="stable key for retrying this exact request")
    consultation_resolve.add_argument("--actor",
                                      help="audit label only; not authenticated identity")
    expertise_define = _common(sub.add_parser(
        "expertise-define",
        help="record one immutable, manually authored expertise version"))
    expertise_define.add_argument("--intent", required=True,
                                  help="bound intent ID")
    expertise_define.add_argument("--expertise-id", required=True,
                                  help="stable expertise identifier")
    expertise_define.add_argument("--version", type=int, required=True,
                                  help="next immutable version number")
    expertise_define.add_argument("--scope-ref", required=True,
                                  help="intent or linked project scope")
    expertise_define.add_argument("--content-file", required=True,
                                  help="UTF-8 expertise content file (max 8000 chars)")
    expertise_define.add_argument(
        "--provenance-ref", required=True, action="append",
        help="source/evidence reference; repeat to provide multiple sources")
    expertise_define.add_argument(
        "--applicability-file",
        help="JSON object describing when this expertise applies")
    expertise_define.add_argument("--actor",
                                  help="audit label only; not authenticated identity")
    expertise_export = _common(sub.add_parser(
        "expertise-export",
        help="export one immutable expertise version as a bounded package"))
    expertise_export.add_argument("--intent", required=True, help="source intent ID")
    expertise_export.add_argument("--expertise-id", required=True,
                                  help="expertise ID")
    expertise_export.add_argument("--version", type=int, required=True,
                                  help="immutable expertise version")
    expertise_export.add_argument("--output", required=True,
                                  help="explicit package output path")
    expertise_export.add_argument("--overwrite", action="store_true",
                                  help="replace an existing output file")
    expertise_signature = _common(sub.add_parser(
        "expertise-signature",
        help="sign an exported expertise package into a detached sidecar"))
    expertise_signature.add_argument("--input", required=True,
                                     help="bounded expertise package JSON file")
    expertise_signature.add_argument("--private-key", required=True,
                                     help=("explicit unencrypted Ed25519 PEM key file; "
                                           "POSIX requires a regular, non-symlink file "
                                           "with no group/other permissions"))
    expertise_signature.add_argument("--output", required=True,
                                     help="explicit sidecar output path")
    expertise_signature.add_argument("--overwrite", action="store_true",
                                     help="replace an existing sidecar file")
    expertise_import = _common(sub.add_parser(
        "expertise-import",
        help="import a package as inactive expertise in the recipient intent"))
    expertise_import.add_argument("--intent", required=True,
                                  help="recipient intent ID")
    expertise_import.add_argument("--scope-ref", required=True,
                                  help="recipient intent or linked project scope")
    expertise_import.add_argument("--input", required=True,
                                  help="bounded expertise package JSON file")
    expertise_import.add_argument("--signature-file",
                                  help="detached Ed25519 signature sidecar")
    expertise_import.add_argument("--trusted-public-key",
                                  help="explicit pinned Ed25519 PEM publisher key")
    expertise_import.add_argument("--require-signature", action="store_true",
                                  help="refuse unsigned packages")
    expertise_import.add_argument("--applicability-file",
                                  help="JSON object describing recipient capabilities")
    expertise_import.add_argument("--expertise-id",
                                  help="recipient expertise ID (defaults to package ID)")
    expertise_import.add_argument("--version", type=int,
                                  help="recipient version (defaults to next version)")
    expertise_import.add_argument("--actor",
                                  help="audit label only; not authenticated identity")
    expertise_fetch = _common(sub.add_parser(
        "expertise-fetch",
        help="fetch a pinned signed package and import it inactive"))
    expertise_fetch.add_argument("--intent", required=True,
                                 help="recipient intent ID")
    expertise_fetch.add_argument("--scope-ref", required=True,
                                 help="recipient intent or linked project scope")
    expertise_fetch.add_argument("--expertise-id", required=True,
                                 help="exact expertise ID in the remote package")
    expertise_fetch.add_argument("--version", type=int, required=True,
                                 help="exact immutable package version")
    expertise_fetch.add_argument("--url", required=True,
                                 help="exact package endpoint URL")
    expertise_fetch.add_argument(
        "--allowed-host", action="append", required=True,
        help="exact allowlisted HTTPS hostname; repeat only for explicit hosts")
    expertise_fetch.add_argument(
        "--trusted-public-key", required=True,
        help="local pinned Ed25519 PEM publisher key")
    expertise_fetch.add_argument(
        "--expected-sha256",
        help="optional lowercase package digest pin (64 hex characters)")
    expertise_fetch.add_argument(
        "--allow-http-loopback", action="store_true",
        help="allow insecure HTTP only to an allowlisted loopback host (tests only)")
    expertise_fetch.add_argument(
        "--applicability-file",
        help="JSON object describing recipient capabilities")
    expertise_fetch.add_argument("--actor",
                                 help="audit label only; not authenticated identity")
    expertise_list = _common(sub.add_parser(
        "expertise-list",
        help="read current expertise definitions and activation status"))
    expertise_list.add_argument("--intent", required=True,
                                help="intent ID")
    expertise_check = _common(sub.add_parser(
        "expertise-check",
        help="report missing expertise dependencies for one work item"))
    expertise_check.add_argument("--intent", required=True,
                                 help="intent ID")
    expertise_check.add_argument("--work-id", required=True,
                                 help="work item ID")
    expertise_check.add_argument(
        "--expertise-id", required=True, action="append",
        help="required expertise root ID; repeat for multiple entries")
    for command_name, action_name, help_text in (
            ("expertise-activate", "activate",
             "activate an exact imported expertise version"),
            ("expertise-revoke", "revoke",
             "revoke an exact active expertise version")):
        expertise_action = _common(sub.add_parser(
            command_name, help=help_text))
        expertise_action.add_argument("--intent", required=True,
                                      help="bound intent ID")
        expertise_action.add_argument("--expertise-id", required=True,
                                      help="expertise ID")
        expertise_action.add_argument("--version", type=int, required=True,
                                      help="immutable expertise version")
        expertise_action.add_argument("--scope-ref", required=True,
                                      help="exact expertise scope")
        expertise_action.set_defaults(expertise_action=action_name)
    expertise_score = _common(sub.add_parser(
        "expertise-score",
        help="score caller-supplied held-out comparison cases offline"))
    expertise_score.add_argument("--cases-file", required=True,
                                 help="bounded JSON array of paired cases")
    expertise_score.add_argument("--authoring-ms", type=int, default=0)
    expertise_score.add_argument("--review-ms", type=int, default=0)
    expertise_score.add_argument("--maintenance-ms", type=int, default=0)
    expertise_score.add_argument("--authoring-cost-microusd", type=int)
    expertise_score.add_argument("--review-cost-microusd", type=int)
    expertise_score.add_argument("--maintenance-cost-microusd", type=int)
    scope_grant = _common(sub.add_parser(
        "project-scope-grant",
        help="grant this local OS user capabilities on one exact project link"))
    scope_grant.add_argument("--intent", required=True, help="bound intent ID")
    scope_grant.add_argument("--link", required=True, help="exact project link ID")
    scope_grant.add_argument(
        "--capability", required=True, action="append",
        choices=("read", "write"),
        help="capability to grant; repeat for read and write")
    scope_grant.add_argument("--actor",
                             help="audit label only; not authenticated identity")
    scope_grant.add_argument("--idempotency-key",
                             help="stable key for retrying this exact request")
    scope_revoke = _common(sub.add_parser(
        "project-scope-revoke",
        help="revoke the active scope on one exact project link"))
    scope_revoke.add_argument("--intent", required=True, help="bound intent ID")
    scope_revoke.add_argument("--link", required=True, help="exact project link ID")
    scope_revoke.add_argument("--reason", required=True,
                              help="why this local project scope is being revoked")
    scope_revoke.add_argument("--actor",
                              help="audit label only; not authenticated identity")
    scope_revoke.add_argument("--idempotency-key",
                              help="stable key for retrying this exact request")
    settings_preview = _common(sub.add_parser(
        "settings-preview",
        help="preview typed repository settings and journal only hashes/references"))
    settings_preview.add_argument("--intent", required=True, help="bound intent ID")
    settings_preview.add_argument("--transaction", required=True,
                                  help="stable settings transaction ID")
    settings_preview.add_argument("--values-file", required=True,
                                  help="JSON object of typed registry values")
    settings_preview.add_argument("--policy-ref", default=TRUSTED_SETTINGS_POLICY_REF,
                                  choices=(TRUSTED_SETTINGS_POLICY_REF,),
                                  help="trusted code-owned operator approval policy")
    settings_preview.add_argument("--actor", help="audit label only; not authenticated identity")
    settings_gate = _common(sub.add_parser(
        "settings-gate",
        help="create an exact apply or rollback gate; decide it separately"))
    settings_gate.add_argument("--intent", required=True, help="bound intent ID")
    settings_gate.add_argument("--transaction", required=True,
                               help="settings transaction ID")
    settings_gate.add_argument("--gate-id", required=True, help="stable gate ID")
    settings_gate.add_argument("--operation", required=True,
                               choices=("apply", "rollback"))
    settings_gate.add_argument("--actor", help="audit label only; not authenticated identity")
    settings_apply = _common(sub.add_parser(
        "settings-apply", help="apply an approved exact settings preview"))
    settings_apply.add_argument("--intent", required=True, help="bound intent ID")
    settings_apply.add_argument("--transaction", required=True,
                                help="settings transaction ID")
    settings_apply.add_argument("--decision-ref", required=True,
                                help="record ID from decision-record approved")
    settings_apply.add_argument("--policy-ref", default=TRUSTED_SETTINGS_POLICY_REF,
                                choices=(TRUSTED_SETTINGS_POLICY_REF,),
                                help="trusted code-owned operator approval policy")
    settings_apply.add_argument("--actor", help="audit label only; not authenticated identity")
    settings_rollback = _common(sub.add_parser(
        "settings-rollback", help="restore an approved exact settings preimage"))
    settings_rollback.add_argument("--intent", required=True, help="bound intent ID")
    settings_rollback.add_argument("--transaction", required=True,
                                   help="settings transaction ID")
    settings_rollback.add_argument("--decision-ref", required=True,
                                   help="approved rollback decision record ID")
    settings_rollback.add_argument("--policy-ref", default=TRUSTED_SETTINGS_POLICY_REF,
                                   choices=(TRUSTED_SETTINGS_POLICY_REF,),
                                   help="trusted code-owned operator approval policy")
    settings_rollback.add_argument("--actor", help="audit label only; not authenticated identity")
    effect = _common(sub.add_parser(
        "effect", help="apply one exact edit through a host-issued capability"))
    effect.add_argument("--intent", required=True, help="bound outcome intent ID")
    effect.add_argument("--attempt", required=True, help="bound attempt ID")
    effect.add_argument("--target", required=True, help="workspace-relative target")
    effect.add_argument("--expected-base", required=True, help="expected target SHA-256")
    effect.add_argument("--new-text-file", required=True,
                        help="file containing exact replacement text")
    local_effect = _common(sub.add_parser(
        "effect-local", help="apply one exact edit through Ozagia locally"))
    local_effect.add_argument("--intent", required=True,
                              help="bound outcome intent ID")
    local_effect.add_argument("--attempt", required=True,
                              help="bound running attempt ID")
    local_effect.add_argument("--target", required=True,
                              help="workspace-relative target")
    local_effect.add_argument("--expected-base", required=True,
                              help="expected target SHA-256")
    local_effect.add_argument("--new-text-file", required=True,
                              help="file containing exact replacement text")
    local_effect.add_argument("--grant-epoch", type=int, default=1,
                              help="local pilot grant epoch (default 1)")
    local_effect.add_argument("--effect-key", default=None,
                              help="stable idempotency key for this effect")
    reconcile = _common(sub.add_parser(
        "reconcile", help="resolve an uncertain effect without rewriting its target"))
    reconcile.add_argument("--intent", required=True,
                           help="bound outcome intent ID")
    reconcile.add_argument("--attempt", required=True,
                           help="bound attempt ID")
    reconcile.add_argument("--effect-key", required=True,
                           help="effect key with an intended/uncertain receipt")
    reconcile.add_argument("--resolution", required=True,
                           choices=("applied", "failed"))
    reconcile.add_argument("--new-hash", default=None,
                           help="observed target SHA-256 (required for applied)")
    reconcile.add_argument("--observed-base", default=None,
                           help="observed prior/base SHA-256")
    reconcile.add_argument("--backup-ref", default=None,
                           help="existing backup reference; reconciliation does not write one")
    reconcile.add_argument("--note", default=None,
                           help="bounded operator note")
    reconcile.add_argument("--idempotency-key", default=None,
                           help="stable key for retrying this resolution")
    reconcile.add_argument("--observed-at", type=int, default=None,
                           help="resolution time in epoch milliseconds; pair with --idempotency-key")
    validation = _common(sub.add_parser(
        "validate", help="validate an applied Python effect"))
    validation.add_argument("--intent", required=True,
                            help="bound outcome intent ID")
    validation.add_argument("--effect-key", required=True,
                            help="effect key from the canonical journal receipt")
    validation.add_argument("--timeout", type=float, default=30.0,
                            help="per-check validation timeout in seconds (max 600)")
    validation.add_argument(
        "--test-argv-json", default=None,
        help=("optional JSON array of argv tokens for one acceptance test; "
              "executed without a shell in the repository root, with bounded "
              "time/output, and recorded in the validation evidence. The "
              "command runs with this user's privileges and is not sandboxed; "
              "the effect target hash is checked after it runs, but other "
              "workspace changes are not covered by that hash check."))
    validation.add_argument("--idempotency-key", default=None,
                            help="stable key for retrying the same validation run")
    validation.add_argument(
        "--observed-at", type=int, default=None,
        help="observation time in epoch milliseconds; pair with --idempotency-key")
    measurement = sub.add_parser(
        "measurement", aliases=["measure"],
        help="record or summarize bounded operator measurements")
    measurement_actions = measurement.add_subparsers(
        dest="measurement_action", required=True)
    record = _common(measurement_actions.add_parser(
        "record", help="append one typed measurement to the outcome journal")
    )
    record.add_argument("--intent", required=True, help="bound intent ID")
    record.add_argument("--revision-hash", required=True,
                        help="current intent revision hash")
    record.add_argument("--kind", required=True,
                        choices=("run_started", "run_finished",
                                 "decision_requested", "decision_recorded",
                                 "interruption", "resume", "rescue_steering",
                                 "run_verified", "first_useful_action",
                                 "operator_attention",
                                 "perceived_cognitive_load"))
    record.add_argument("--measurement-id", required=True,
                        help="stable idempotency ID for this event")
    record.add_argument("--run-id", required=True, help="opaque run ID")
    record.add_argument("--observed-at", required=True, type=int,
                        help="observation time in epoch milliseconds")
    record.add_argument(
        "--duration-ms", type=int,
        help="elapsed run time or directly observed operator-attention time")
    record.add_argument("--input-tokens", type=int)
    record.add_argument("--output-tokens", type=int)
    record.add_argument("--cost-microusd", type=int)
    record.add_argument(
        "--related-id",
        help=("related decision/evidence ID, or work/attempt ID for "
              "perceived_cognitive_load; resume measurement ID for "
              "first_useful_action"))
    record.add_argument("--rating", type=int,
                        help="optional 1–7 perceived cognitive-load self-rating")
    record.add_argument(
        "--work-context",
        choices=("planning", "implementation", "review", "recovery", "other"),
        help="task context for perceived_cognitive_load")
    summary = _common(measurement_actions.add_parser(
        "summary", help="summarize replayed measurements for an intent")
    )
    summary.add_argument("--intent", required=True, help="intent ID")


def add_parser(sub: Any) -> None:
    """Register ``ozagia outcomes`` on a top-level subparser collection."""
    parser = sub.add_parser(
        "outcomes",
        help="inspect, validate, reconcile or submit an outcome effect",
        description=("Inspect the durable outcome journal, validate an applied "
                     "Python effect, reconcile an uncertain effect, or submit "
                     "one explicit local or host-authorized edit."))
    _add_commands(parser)


def _root(value: str | None) -> Path:
    return (Path(value).expanduser().resolve()
            if value else repo_root())


def _events(store: OutcomeStore, intent_id: str, after: int,
            limit: int) -> dict[str, Any]:
    page = store.follow(after, intent_id=intent_id, limit=limit)
    result = {
        "schema": VIEW_SCHEMA,
        "kind": "events",
        "intent_id": intent_id,
        "after_seq": after,
    }
    result.update(page)
    return result


def _text_work_summary(payload: dict[str, Any]) -> str:
    summary = payload.get("work_summary") or {}
    states = ", ".join(f"{count} {state}" for state, count in sorted(summary.get("by_state", {}).items()))
    if not states:
        return ""
    return (f"  work totals: {states}; queued: {summary['queued_ready']} dependency-ready, "
            f"{summary['queued_blocked']} dependency-blocked")


def _text_show(payload: dict[str, Any]) -> list[str]:
    intent = payload.get("intent") or {}
    lines = [
        f"{intent.get('intent_id')} [{payload.get('status')}] "
        f"revision {intent.get('revision')}: "
        f"{intent.get('requested_outcome')}",
    ]
    principal = intent.get("principal")
    if principal:
        lines.append(f"  principal: {principal}")
    criteria = payload.get("criteria") or []
    if criteria:
        lines.append("  criteria:")
        for row in criteria:
            lines.append(f"    [{row.get('status')}] {row.get('criterion')}")
    outcome = payload.get("outcome")
    if outcome:
        detail = outcome.get("summary") or outcome.get("detail") or ""
        lines.append(
            f"  outcome: {outcome.get('status')} ({outcome.get('record_id')})"
            + (f" - {detail}" if detail else ""))
    else:
        lines.append("  outcome: none")
    evidence = payload.get("evidence") or {}
    verified = evidence.get("verified") or []
    pending = evidence.get("pending") or []
    lines.append(
        f"  evidence: {len(verified)} current journal records, {len(pending)} pending")
    if summary := _text_work_summary(payload):
        lines.append(summary)
    work = payload.get("current_work")
    if work:
        lines.append(
            f"  work: {work.get('work_id')} [{work.get('state')}] "
            f"{work.get('title')}"
            + ("" if work.get("revision_current") else " (stale revision)"))
    attempt = payload.get("current_attempt")
    if attempt:
        lines.append(
            f"  attempt: {attempt.get('attempt_id')} "
            f"[{attempt.get('state')}/{attempt.get('outcome') or '-'}]")
        if attempt.get("worker_ref") or attempt.get("assignment_ref"):
            lines.append(
                f"    assignment: {attempt.get('assignment_ref') or '-'} "
                f"worker={attempt.get('worker_ref') or '-'} "
                f"lease={attempt.get('lease_generation') or '-'}")
    pending_decision = payload.get("pending_decision")
    if pending_decision:
        lines.append(
            f"  pending decision: {pending_decision.get('gate_id')} "
            f"(required={pending_decision.get('required')})")
    blocker = payload.get("blocker")
    if blocker:
        lines.append(f"  blocker: {blocker.get('kind')}: "
                     f"{blocker.get('summary')}")
    operations = [
        item.get("id")
        for item in payload.get("operations") or []
        if item.get("enabled")
    ]
    lines.append("  operations: " + (", ".join(operations) or "-"))
    other = payload.get("other") or []
    if other:
        lines.append(f"  unrecognised records: {len(other)} (preserved)")
    lines.append(
        f"  last sequence: {payload.get('last_updated_seq')} "
        f"(cursor {payload.get('cursor')})")
    return lines


def _confirm_local_decision(gate_id: str, decision: str,
                            gate_payload: dict[str, Any]) -> str:
    """Compatibility wrapper for the shared local TTY confirmation."""
    return confirm_local_gate_decision(gate_id, decision, gate_payload)


def _evidence_confirmation_digest(args: argparse.Namespace,
                                 refs: list[str]) -> str:
    """Bind local operator confirmation to the full evidence claim."""
    return evidence_confirmation_digest(
        intent_id=args.intent, evidence_id=args.evidence_id,
        source=args.source, method=args.method,
        freshness=args.freshness, revision_hash=args.revision_hash,
        refs=refs, artifact_digest=args.artifact_digest,
        coverage=args.coverage, detail=args.detail)


def _confirm_local_evidence(args: argparse.Namespace,
                            refs: list[str]) -> str:
    """Require a local operator to confirm the exact evidence claim."""
    return confirm_local_evidence(
        intent_id=args.intent, evidence_id=args.evidence_id,
        source=args.source, method=args.method,
        freshness=args.freshness, revision_hash=args.revision_hash,
        refs=refs, artifact_digest=args.artifact_digest,
        coverage=args.coverage, detail=args.detail)


def _confirm_local_consultation_response(
        intent_id: str, work_id: str, response_id: str, outcome: str,
        policy_ref: Any, *, allowed_respondents: list[str] | None = None) -> str:
    """Confirm a response in a terminal and bind it to the local OS account."""
    if not sys.stdin.isatty() or not sys.stderr.isatty():
        raise OutcomeValidationError(
            "consultation responses require an interactive terminal")
    principal = _local_tty_principal()
    if (allowed_respondents is not None
            and principal not in allowed_respondents):
        raise OutcomeValidationError(
            "current local account is not an allowed consultation approver")
    policy_label = (policy_ref if isinstance(policy_ref, str)
                    and len(policy_ref) <= 256 else "-")
    print("Operator consultation response:", file=sys.stderr)
    print(f"  intent/work/response: {intent_id} / {work_id} / {response_id}",
          file=sys.stderr)
    print(f"  outcome/policy: {outcome} / {policy_label}", file=sys.stderr)
    phrase = f"RESPOND {intent_id} {work_id} {response_id} {outcome}"
    print(f"Type exactly {phrase!r} to record this response: ",
          end="", file=sys.stderr, flush=True)
    if sys.stdin.readline().rstrip("\r\n") != phrase:
        raise OutcomeValidationError(
            "operator confirmation did not match; no response recorded")
    return principal


def _intersect_respondents(
        workflow_allowed: list[str] | None,
        project_allowed: tuple[str, ...] | None) -> list[str] | None:
    """Combine workflow and project allowlists without widening either."""
    if workflow_allowed is None:
        return None if project_allowed is None else list(project_allowed)
    if project_allowed is None:
        return workflow_allowed
    project_set = set(project_allowed)
    return [item for item in workflow_allowed if item in project_set]


def _require_local_respondent_allowed(
        allowed_respondents: tuple[str, ...] | list[str] | None) -> str:
    principal = _local_tty_principal()
    if (allowed_respondents is not None
            and principal not in allowed_respondents):
        raise OutcomeValidationError(
            "current local account is not an allowed consultation approver")
    return principal


def _check_notification_text_limits(
        title: str, message: str | None,
        policy: LocalOutcomesPolicy) -> None:
    if not isinstance(title, str):
        raise OutcomeValidationError("notification title must be text")
    if len(title.encode("utf-8")) > policy.notification_max_title_bytes:
        raise OutcomeValidationError(
            "notification title exceeds the configured byte limit")
    if message is not None:
        if not isinstance(message, str):
            raise OutcomeValidationError("notification message must be text")
        if len(message.encode("utf-8")) > policy.notification_max_message_bytes:
            raise OutcomeValidationError(
                "notification message exceeds the configured byte limit")


def _check_notification_routes(
        routes: Mapping[str, Any], policy: LocalOutcomesPolicy) -> None:
    """Preflight configured route text before the ICS source is imported."""
    for raw in routes.values():
        if not isinstance(raw, Mapping):
            continue  # The supervisor rejects malformed route objects first.
        if "title" in raw:
            _check_notification_text_limits(raw["title"], None, policy)
        if "message" in raw:
            message = raw["message"]
            _check_notification_text_limits("", message, policy)


def _local_tty_principal() -> str:
    """Return the account identity available to the local terminal process."""
    uid = getattr(os, "getuid", None)
    if uid is not None:
        return f"local-tty-uid:{uid()}"
    return f"local-tty-user:{getuser()}"


def _confirm_cached_notification_observation(
        intent_id: str, notification_id: str,
        receipt: Any, *,
        allowed_respondents: tuple[str, ...] | list[str] | None = None) -> str:
    """Confirm exact cached ntfy metadata without claiming human delivery."""
    if not sys.stdin.isatty() or not sys.stderr.isatty():
        raise OutcomeValidationError(
            "notification reconciliation requires an interactive terminal")
    principal = _require_local_respondent_allowed(allowed_respondents)
    print("Verified local ntfy cache row:", file=sys.stderr)
    print(f"  intent: {intent_id}", file=sys.stderr)
    print(f"  notification: {notification_id}", file=sys.stderr)
    print(f"  topic/message: {receipt.topic} / {receipt.message_id}",
          file=sys.stderr)
    print(f"  server timestamp: {receipt.published_at}", file=sys.stderr)
    print("  content digest matches the journaled message", file=sys.stderr)
    print("This proves server cache retention only; it does not prove that a",
          file=sys.stderr)
    print("subscriber received or read the message.", file=sys.stderr)
    phrase = (f"RECONCILE CACHED NOTICE {notification_id} "
              f"{receipt.message_id} {receipt.published_at}")
    print(f"Type exactly {phrase!r} to record this observation: ",
          end="", file=sys.stderr, flush=True)
    if sys.stdin.readline().rstrip("\r\n") != phrase:
        raise OutcomeValidationError(
            "operator confirmation did not match; no reconciliation recorded")
    return principal


def _confirm_expertise_action(action: str, expertise_id: str, version: int,
                              scope_ref: str, content_sha256: str) -> str:
    """Require a terminal operator to confirm activation or revocation."""
    if action not in {"activate", "revoke"}:
        raise OutcomeValidationError("expertise action is unsupported")
    if not sys.stdin.isatty() or not sys.stderr.isatty():
        raise OutcomeValidationError(
            f"expertise {action} requires an interactive terminal")
    phrase = (f"{action.upper()} {expertise_id} v{version} "
              f"scope {scope_ref}")
    print(f"Operator expertise {action}:", file=sys.stderr)
    print(f"  expertise: {expertise_id} v{version}", file=sys.stderr)
    print(f"  scope: {scope_ref}", file=sys.stderr)
    print(f"  content sha256: {content_sha256}", file=sys.stderr)
    print(f"Type exactly {phrase!r} to continue: ", end="",
          file=sys.stderr, flush=True)
    if sys.stdin.readline().rstrip("\r\n") != phrase:
        raise OutcomeValidationError(
            "operator confirmation did not match; expertise state unchanged")
    uid = getattr(os, "getuid", None)
    if uid is not None:
        return f"local-tty-uid:{uid()}"
    return f"local-tty-user:{getuser()}"


def _text_list(payload: dict[str, Any]) -> list[str]:
    rows = payload.get("intents") or []
    lines = [
        f"{payload.get('count')} intent(s), total {payload.get('total')}, "
        f"cursor {payload.get('cursor')}",
    ]
    for row in rows:
        lines.append(
            f"{row.get('intent_id')} [{row.get('state')}] "
            f"rev {row.get('revision')} seq {row.get('last_seq')}")
        if summary := _text_work_summary(row):
            lines.append(summary)
        work = row.get("current_work")
        if work:
            lines.append(
                f"  work: {work.get('work_id')} [{work.get('state')}] "
                f"{work.get('title') or ''}".rstrip())
        active_attempts = row.get("active_attempts") or []
        for attempt in active_attempts:
            lines.append(
                f"  assignment {attempt.get('assignment_ref') or '-'} "
                f"work={attempt.get('work_id') or '-'} "
                f"attempt={attempt.get('attempt_id')} "
                f"[{attempt.get('state')}]")
            lines.append(
                f"    worker={attempt.get('worker_ref') or '-'} "
                f"lease={attempt.get('lease_generation') or '-'}")
        pending = row.get("pending_decision")
        if pending:
            lines.append(
                f"  pending decision: {pending.get('gate_id')} "
                f"[{pending.get('status')}]".rstrip())
        blocker = row.get("blocker")
        if blocker:
            lines.append(
                f"  blocker: {blocker.get('kind')} "
                f"{blocker.get('summary') or blocker.get('reason') or ''}".rstrip())
        outcome = row.get("outcome")
        if outcome:
            lines.append(
                f"  outcome: {outcome.get('status')} "
                f"{outcome.get('summary') or ''}".rstrip())
        evidence = row.get("evidence_refs") or []
        if evidence:
            lines.append("  evidence:")
            for item in evidence:
                lines.append(
                    f"    {item.get('status')} {item.get('reference') or '-'} "
                    f"(verified={str(bool(item.get('verified'))).lower()})")
        operations = row.get("available_operations") or []
        if operations:
            lines.append("  available operations:")
            for operation in operations:
                lines.append(
                    f"    {operation.get('id')}: {operation.get('label')} "
                    f"(requires gate={str(bool(operation.get('requires_gate'))).lower()})")
        proposals = row.get("operation_proposals") or []
        for operation in proposals:
            if operation.get("display_type") == "other":
                lines.append(
                    f"  unrecognized operation: {operation.get('id')} "
                    f"[disabled: {operation.get('reason')}]".rstrip())
        for item in row.get("other") or []:
            lines.append(
                f"  other record: {item.get('display_type', 'other')} "
                f"source={item.get('source', '-')}")
    if payload.get("truncated"):
        lines.append("  more rows omitted by --limit")
    return lines


def _text_events(payload: dict[str, Any]) -> list[str]:
    records = payload.get("records") or []
    lines = [
        f"{payload.get('intent_id')} events after "
        f"{payload.get('after_seq')}: {len(records)} record(s), "
        f"cursor {payload.get('cursor')}",
    ]
    for record in records:
        body = record.get("payload") or {}
        summary = (body.get("kind") or body.get("state")
                   or body.get("status") or body.get("outcome") or "")
        lines.append(
            f"  {record.get('seq'):>6} {record.get('event')} "
            f"{record.get('record_id')}"
            + (f" {summary}" if summary else ""))
    if payload.get("more"):
        lines.append(f"  more after {payload.get('cursor')}")
    if payload.get("tail_truncated"):
        lines.append("  journal has a torn tail; recover before writing")
    return lines


def render_text(payload: dict[str, Any]) -> str:
    """Render a view, list or event page as compact text."""
    kind = payload.get("kind")
    if payload.get("schema") == "ozagia.outcomes.recovery_result.v1":
        if payload["records"] is None:
            return (f"journal {payload['state']}: {payload['path']}; "
                    f"torn_bytes={payload['torn_bytes']}, applied=false")
        return (f"journal {payload['state']}: {payload['path']}; "
                f"cursor={payload['cursor']}, records={payload['records']}, "
                f"torn_bytes={payload['torn_bytes']}, "
                f"applied={str(payload['applied']).lower()}")
    if payload.get("schema") == "ozagia.outcomes.telemetry_download_config_check.v1":
        return (f"aggregate download config: enabled={payload['enabled']}; "
                f"organization_allowed={payload['organization_allowed']}; "
                f"categories={','.join(payload['allowed_workflow_categories'])}; "
                f"publisher_keys={payload['publisher_key_count']}; "
                f"membership_keys={payload['membership_key_count']}; "
                f"sha256={payload['config_sha256']}")
    if payload.get("schema") == "ozagia.outcomes.work_result.v1":
        return (f"{payload['intent_id']} work {payload['work_id']} "
                f"[{payload['state']}] revision {payload['revision']}; "
                f"duplicate={payload['duplicate']}")
    if payload.get("schema") == "ozagia.outcomes.workflow_graph.v1":
        return (f"{payload['intent_id']} workflow graph recorded: "
                f"{len(payload['nodes'])} node(s), {len(payload['edges'])} "
                f"edge(s); duplicate={payload['duplicate']}")
    if payload.get("schema") == "ozagia.outcomes.calendar_notification_result.v1":
        return (f"local notification {payload['notification_id']} "
                f"[{payload['status']}]; topic={payload['receipt']['topic']} "
                f"message={payload['receipt']['message_id']}")
    if payload.get("schema") == "ozagia.outcomes.calendar_notification_reconciliation.v1":
        return (f"notification {payload['notification_id']} "
                f"[server_observed]; topic={payload['topic']} "
                f"message={payload['message_id']}; "
                f"duplicate={payload.get('duplicate', False)}")
    if payload.get("schema") == "ozagia.outcomes.calendar_notify_supervisor.v1":
        counts: dict[str, int] = {}
        for item in payload["results"]:
            counts[item["status"]] = counts.get(item["status"], 0) + 1
        handled = payload.get("handled", {})
        already_handled = (handled.get("already_sent", 0)
                           + handled.get("already_reevaluated", 0))
        if already_handled:
            counts["already_handled"] = already_handled
        if handled.get("uncertain"):
            counts["uncertain"] = (counts.get("uncertain", 0)
                                   + handled["uncertain"])
        if payload.get("unmapped_count"):
            counts["unmapped"] = payload["unmapped_count"]
        summary = ", ".join(
            f"{status}={count}" for status, count in sorted(counts.items()))
        return (f"calendar notify scan {payload['intent_id']}: "
                f"scanned={payload['scanned']}" +
                (f" ({summary})" if summary else "") +
                f"; snapshot={payload['snapshot_seq']} "
                f"more={payload['has_more']}")
    if payload.get("schema") == "ozagia.outcomes.workflow_branch_gate_result.v1":
        return (f"{payload['intent_id']} branch gate {payload['gate_id']} "
                f"requires decision: {payload['branch_id']} -> "
                f"{payload['outcome']}; digest={payload['action_digest']}")
    if payload.get("schema") == "ozagia.outcomes.decision_result.v1":
        return (f"{payload['intent_id']} gate {payload['gate_id']} "
                f"decision={payload['decision']} "
                f"ref={payload['decision_ref']}; duplicate={payload['duplicate']}")
    if payload.get("schema") == "ozagia.outcomes.workflow_branch_selection_result.v1":
        return (f"{payload['intent_id']} branch {payload['branch_id']} "
                f"selected {payload['outcome']}: "
                f"{len(payload['selected_children'])} selected, "
                f"{len(payload['skipped_children'])} skipped")
    if payload.get("schema") == "ozagia.outcomes.settings_transaction_result.v1":
        return (f"settings transaction {payload['transaction_id']} "
                f"[{payload.get('state', 'previewed')}]; "
                f"duplicate={payload.get('duplicate', False)}")
    if payload.get("schema") == "ozagia.outcomes.expertise_package_export_result.v1":
        return (f"exported {payload['expertise_id']} v{payload['version']} "
                f"to {payload['output']} ({payload['bytes_written']} bytes)")
    if payload.get("schema") == "ozagia.outcomes.expertise_package_import.v1":
        return (f"imported {payload['expertise_id']} v{payload['version']} "
                f"[active={payload['active']}; duplicate={payload['duplicate']}]")
    if payload.get("schema", "").startswith(
            "ozagia.outcomes.expertise_") and payload.get("version") is not None:
        return (f"expertise {payload['expertise_id']} v{payload['version']} "
                f"scope={payload['scope_ref']}; duplicate="
                f"{payload.get('duplicate', False)}")
    if payload.get("schema") in {
            "ozagia.outcomes.expertise_held_out_comparison.v1",
            "ozagia.outcomes.expertise_held_out_comparison.v2",
            "ozagia.outcomes.expertise_held_out_comparison.v3"}:
        return (f"scored {payload['case_count']} caller-supplied held-out case(s); "
                "descriptive only")
    if payload.get("schema") == "ozagia.outcomes.expertise_list.v1":
        lines = [f"{payload['count']} expertise definition(s) for {payload['intent_id']}"]
        for item in payload["items"]:
            lines.append(
                f"  {item['expertise_id']} v{item['version']} "
                f"[{('active' if item['active'] else 'inactive')}] "
                f"scope={item['scope_ref']} sha256={item['content_sha256']}")
        return "\n".join(lines)
    if payload.get("schema") == "ozagia.outcomes.consultation_projection.v1":
        outcome = payload.get("resolved_outcome") or payload.get("proposed_outcome")
        return (f"consultation {payload['work_id']} [{payload['status']}]; "
                f"responses={len(payload.get('responses', []))}; "
                f"outcome={outcome or '-'}")
    if kind == KIND_LIST:
        return "\n".join(_text_list(payload))
    if kind == "events":
        return "\n".join(_text_events(payload))
    if kind == "measurement_summary":
        lines = [f"{payload['intent_id']} measurement summary"]
        lines.extend(f"  {name}: {count}" for name, count in payload["counts"].items())
        lines.append("  totals:")
        lines.extend(f"    {name}: {value}" for name, value in payload["totals"].items())
        load = payload.get("perceived_cognitive_load")
        if load and load["count"]:
            distribution = ", ".join(
                f"{rating}={count}"
                for rating, count in load["rating_distribution"].items())
            contexts = ", ".join(
                f"{context}={count}"
                for context, count in load["context_counts"].items())
            lines.append(
                f"  perceived cognitive load: {load['count']} rating(s); "
                f"ratings [{distribution}]; contexts [{contexts}] "
                "(descriptive only)")
        return_to_work = payload.get("resume_to_first_useful_action")
        if return_to_work and return_to_work["count"]:
            lines.append("  resume to first useful action:")
            for observation in return_to_work["observations"]:
                lines.append(
                    f"    {observation['resume_measurement_id']} → "
                    f"{observation['first_useful_action_measurement_id']}: "
                    f"{observation['elapsed_ms']} ms elapsed wall time")
        if payload.get("truncated"):
            lines.append("  journal summary truncated at the follow limit")
        return "\n".join(lines)
    if payload.get("schema") == "ozagia.outcomes.return_to_work.v1":
        lines = [f"{payload['intent_id']} return-to-work summary"]
        current = payload.get("current") or {}
        if summary := _text_work_summary(current):
            lines.append(summary)
        for attempt in current.get("active_attempts") or []:
            lines.append(f"  active: {attempt['work_id']} ({attempt['state']})")
        if blocker := current.get("blocker"):
            lines.append(f"  current blocker: {blocker.get('summary')}")
        for row in payload["milestones"]:
            lines.append(f"  #{row['seq']} {row['summary']}")
        if payload.get("blocked_steps"):
            lines.append(f"  blocked steps: {len(payload['blocked_steps'])}")
        lines.append(
            f"  cursor: {payload['next_cursor']} (more={payload['more']})")
        if payload.get("gap"):
            lines.append(f"  journal gap: {payload['gap']}")
        if payload.get("tail_truncated"):
            lines.append("  journal has an incomplete tail")
        return "\n".join(lines)
    if payload.get("schema") == "ozagia.outcomes.forecast_list.v1":
        lines = [f"{payload['count']} forecast(s) for {payload['intent_id']}"]
        for item in payload["items"]:
            estimate = item["forecast"]["verification_by_deadline"].get(
                "estimate")
            lines.append(
                f"  {item['forecast_id']} revision={item['revision_hash']} "
                f"deadline_estimate={estimate}")
        if payload.get("truncated"):
            lines.append(f"  {payload['omitted']} older forecast(s) omitted")
        return "\n".join(lines)
    if payload.get("schema") == "ozagia.outcomes.forecast_record_result.v1":
        forecast = payload["forecast"]
        estimate = forecast["verification_by_deadline"].get("estimate")
        return (f"forecast {payload['forecast_id']} recorded for "
                f"{payload['intent_id']}; deadline estimate={estimate}; "
                f"duplicate={payload['duplicate']}")
    if payload.get('schema') == 'ozagia.outcomes.delta.v1':
        return f"{payload['intent_id']} OzmaDelta {payload['point']}"
    if kind == "effect_reconciliation":
        effect = payload["effect"]
        return (f"{effect['intent_id']} effect {effect['effect_key']} "
                f"reconciled as {effect.get('resolution')} "
                f"[{effect.get('state')}] on {effect.get('target')}; "
                f"duplicate={effect.get('duplicate')}")
    return "\n".join(_text_show(payload))


def run(args: argparse.Namespace) -> int:
    """Execute one parsed command; returns a process exit code."""
    if args.action in {"telemetry-baseline-review", "telemetry-estimator-inputs"}:
        try:
            config = load_aggregate_download_config(args.config_file)
            now = args.now_ms if args.now_ms is not None else int(time.time() * 1000)
            pooled = import_local_aggregate_baseline(
                args.aggregate_file, config, now_ms=now)
            observations_doc = _read_strict_json(args.observations_file, 8 * 1024 * 1024,
                                                 "telemetry observations")
            if (not isinstance(observations_doc, dict)
                    or set(observations_doc) != {"source_schema", "observations"}):
                raise OutcomeValidationError("telemetry observations fields are invalid")
            prepared = prepare_batch(observations_doc["observations"],
                                     source_schema=observations_doc["source_schema"])
            if prepared.get("suppressed"):
                raise OutcomeValidationError("local telemetry cohort is suppressed")
            local = prepared["payload"]
            comparison = compare_pooled_to_local(pooled, local)
            root = _root(args.root)
            store = OutcomeStore(root, state_dir=args.state_dir)
            # Fail before appending any roster/receipt events when the target
            # intent is absent or its journal cannot be replayed.
            store.materialize().intent(args.intent)
            cohort = {key: local[key] for key in (
                "source_schema", "workflow_category", "provider_family",
                "model_family", "model_version")}
            if args.action == "telemetry-baseline-review":
                bundle = _read_strict_json(args.membership_bundle_file, 8 * 1024 * 1024,
                                           "membership bundle")
                if (not isinstance(bundle, dict)
                        or set(bundle) != {"roster", "attestations"}):
                    raise OutcomeValidationError("membership bundle fields are invalid")
                state = store.materialize()
                matches = [r for r in state.records
                           if r.payload.get("kind") == RELEASE_EVENT
                           and r.payload.get("data", {}).get("aggregate_sha256") == pooled.artifact_sha256
                           and r.payload.get("data", {}).get("cohort", {}).get("period") == args.period
                           and all(r.payload.get("data", {}).get("cohort", {}).get(k) == v
                                   for k, v in cohort.items())]
                if len(matches) > 1:
                    raise OutcomeValidationError("multiple matching membership releases exist")
                if matches:
                    membership = resolve_membership_release(
                        store, matches[0].record_id,
                        trusted_organization_public_keys=config.trusted_membership_public_keys,
                        aggregate_sha256=pooled.artifact_sha256,
                        cohort=cohort, period=args.period)
                else:
                    membership = None
                    for key in config.trusted_membership_public_keys:
                        try:
                            membership = verify_and_record_membership(
                                store, args.intent, roster_envelope=bundle["roster"],
                                pinned_organization_public_key_pem=key,
                                attestations=bundle["attestations"], cohort=cohort,
                                period=args.period, aggregate_sha256=pooled.artifact_sha256,
                                now_ms=now)
                            break
                        except OutcomeValidationError:
                            continue
                    if membership is None:
                        raise OutcomeValidationError("membership bundle did not verify against configured trust")
                result = request_baseline_review(
                    store, args.intent, args.gate_id, pooled, comparison, config,
                    membership_event_ref=membership.event_ref,
                    membership_period=args.period,
                    idempotency_key=f"telemetry-review:{args.gate_id}")
                payload = {**result, "comparison": comparison.report()}
            else:
                payload = build_estimator_inputs(
                    store, args.intent, args.gate_id, pooled, comparison, config, local,
                    membership_event_ref=args.membership_event_ref,
                    membership_period=args.period, now_ms=now)
        except OutcomeError as exc:
            print(f"{PROG}: {exc.code}: {exc}", file=sys.stderr)
            return 2
        except (ValueError, OSError) as exc:
            print(f"{PROG}: settings_operation_refused: {exc}", file=sys.stderr)
            return 2
        if args.json:
            print(json.dumps(payload, indent=2, sort_keys=True))
        else:
            print(render_text(payload))
        return 0
    if args.action == "telemetry-config-check":
        try:
            config = load_aggregate_download_config(args.config_file)
            payload = {
                "schema": "ozagia.outcomes.telemetry_download_config_check.v1",
                "enabled": config.enabled,
                "organization_allowed": config.organization_allowed,
                "allowed_workflow_categories": sorted(
                    config.allowed_workflow_categories),
                "publisher_key_count": len(config.trusted_public_keys),
                "membership_key_count": len(
                    config.trusted_membership_public_keys),
                "config_sha256": config.digest(),
            }
        except OutcomeError as exc:
            print(f"{PROG}: {exc.code}: {exc}", file=sys.stderr)
            return 2
        except (ValueError, OSError) as exc:
            print(f"{PROG}: settings_operation_refused: {exc}", file=sys.stderr)
            return 2
        if args.json:
            print(json.dumps(payload, indent=2, sort_keys=True))
        else:
            print(render_text(payload))
        return 0
    root = _root(args.root)
    try:
        local_policy: LocalOutcomesPolicy | None = None
        if args.action in {
                "calendar-import", "calendar-notify-local",
                "calendar-notify-due-local",
                "calendar-notify-supervise-local",
                "consultation-respond", "calendar-notification-reconcile"}:
            # Validate this before OutcomeStore can create the state directory
            # and before any journal or local service effect is possible.
            local_policy = load_local_outcomes_policy(str(root))
        store = OutcomeStore(root, state_dir=args.state_dir)
        if args.action == "recover":
            if args.apply:
                recovery = store.recover()
                payload = {
                    "schema": "ozagia.outcomes.recovery_result.v1",
                    "state": recovery["state"], "path": recovery["path"],
                    "cursor": recovery["cursor"],
                    "records": recovery["records"],
                    "torn_bytes": recovery["truncated_bytes"],
                    "recovered": recovery["recovered"], "applied": True,
                }
            else:
                preview = store.follow(after_seq=0, limit=1)
                payload = {
                    "schema": "ozagia.outcomes.recovery_result.v1",
                    "state": preview["journal_state"],
                    "path": store.journal.as_posix(),
                    "cursor": None,
                    "records": None,
                    "torn_bytes": preview["torn_bytes"],
                    "recovered": False, "applied": False,
                }
        elif args.action == 'delta':
            store.inspect(args.intent)
            payload = {'schema': 'ozagia.outcomes.delta.v1', 'intent_id': args.intent,
                       'point': store.delta_head(args.intent)}
        elif args.action == "show":
            payload = view(args.intent, store,
                           events_limit=args.events_limit)
        elif args.action == "list":
            payload = list_view(store, limit=args.limit)
        elif args.action == "events":
            payload = _events(store, args.intent, args.after, args.limit)
        elif args.action == "evidence":
            refs = _read_json_file(args.refs_file, expected=list,
                                   label="evidence refs")
            refs = outcome_records.ref_list(
                refs, "refs", limit=outcome_records.MAX_EVIDENCE_REFS)
            principal = _confirm_local_evidence(args, refs)
            result = store.record_evidence(
                args.intent, evidence_id=args.evidence_id,
                source=args.source, method=args.method,
                freshness=args.freshness, revision_hash=args.revision_hash,
                require_current_revision=True, refs=refs,
                artifact_digest=args.artifact_digest,
                coverage=args.coverage, detail=args.detail,
                idempotency_key=args.idempotency_key, actor=principal)
            payload = {
                "schema": "ozagia.outcomes.evidence_record_result.v1",
                **result,
            }
        elif args.action == "attempt":
            if args.attempt_action == "queue":
                result = store.queue_attempt(
                    args.intent, args.work_id, attempt_id=args.attempt_id,
                    worker_ref=args.worker_ref,
                    assignment_ref=args.assignment_ref,
                    baseline_ref=args.baseline_ref,
                    lease_generation=args.lease_generation,
                    lease_ref=args.lease_ref,
                    expected_revision_hash=args.revision_hash,
                    actor="local-cli", idempotency_key=args.idempotency_key)
                payload = {"schema": "ozagia.outcomes.attempt_result.v1",
                           **result}
            elif args.attempt_action == "start":
                result = store.start_attempt(
                    args.intent, args.work_id, attempt_id=args.attempt_id,
                    worker_ref=args.worker_ref,
                    lease_generation=args.lease_generation,
                    lease_ref=args.lease_ref,
                    quota_reservation_id=args.quota_reservation_id,
                    revision_hash=args.revision_hash,
                    actor="local-cli",
                    idempotency_key=args.idempotency_key)
            else:
                evidence_refs: list[str] = []
                if args.evidence_refs_file:
                    refs = _read_json_file(
                        args.evidence_refs_file, expected=list,
                        label="attempt evidence refs")
                    evidence_refs = outcome_records.ref_list(
                        refs, "evidence_refs",
                        limit=outcome_records.MAX_EVIDENCE_REFS)
                result = store.finish_attempt(
                    args.intent, args.attempt_id, args.outcome,
                    detail=args.detail, evidence_refs=evidence_refs,
                    lease_generation=args.lease_generation,
                    require_current_evidence=(args.outcome == "succeeded"),
                    actor="local-cli", idempotency_key=args.idempotency_key)
            payload = {
                "schema": "ozagia.outcomes.attempt_result.v1",
                **result,
            }
        elif args.action == "quota":
            if args.quota_action == "admit":
                windows = _read_json_file(
                    args.windows_file, expected=list, label="quota windows")
                required = _read_json_file(
                    args.required_window_ids_file, expected=list,
                    label="required quota window IDs")
                result = admit_quota(
                    store, args.intent, args.work_id, args.reservation_id,
                    args.units, unit=args.unit, windows=windows,
                    required_window_ids=required, actor="local-cli",
                    now_ms=args.now_ms)
                payload = {
                    "schema": "ozagia.outcomes.quota_admission_result.v1",
                    **result,
                }
            elif args.quota_action == "settle":
                result = settle_quota(
                    store, args.intent, args.reservation_id,
                    disposition=args.disposition,
                    actual_units=args.actual_units, actor="local-cli",
                    now_ms=args.now_ms)
                payload = {
                    "schema": "ozagia.outcomes.quota_settlement_result.v1",
                    **result,
                }
            else:
                payload = {
                    "schema": "ozagia.outcomes.quota_projection.v1",
                    **project_quota(store, args.intent),
                }
        elif args.action == "return-to-work":
            payload = return_to_work_summary(
                store, args.intent, after_seq=args.after, limit=args.limit)
        elif args.action == "advisory-timeout":
            payload = {
                **apply_advisory_timeout_fallback(
                    store, args.intent, occurrence_id=args.occurrence_id,
                    schedule_revision=args.schedule_revision,
                    work_id=args.work_id, now_ms=time.time_ns() // 1_000_000,
                    timeout_ms=args.timeout_ms, actor="local-cli"),
                "schema": "ozagia.outcomes.advisory_timeout.v1",
            }
        elif args.action == "advisory-timeout-scan":
            work_map = _read_json_file(
                args.work_map_file, expected=dict,
                label="advisory timeout work map")
            payload = apply_due_advisory_timeout_fallbacks(
                store, args.intent, work_by_occurrence=work_map,
                now_ms=time.time_ns() // 1_000_000,
                timeout_ms=args.timeout_ms, limit=args.limit,
                actor="local-calendar-supervisor")
        elif args.action == "calendar-import":
            assert local_policy is not None
            payload = ICSFileSource(
                args.ics_file, source_id=args.source_id,
                policy=args.policy, default_tzid=args.default_timezone,
                actor="local-calendar-import",
                max_bytes=local_policy.calendar_max_bytes,
                max_events=local_policy.calendar_max_events,
            ).poll(store, args.intent)
        elif args.action == "calendar-due":
            payload = {
                "schema": "ozagia.outcomes.calendar_due.v1",
                **due_occurrences(
                    store, args.intent, now_ms=time.time_ns() // 1_000_000,
                    after_occurrence_id=args.after_occurrence_id,
                    snapshot_seq=args.snapshot_seq, limit=args.limit),
            }
        elif args.action == "calendar-notify-local":
            assert local_policy is not None
            _check_notification_text_limits(args.title, None, local_policy)
            message = _read_limited_file(
                args.message_file,
                maximum=local_policy.notification_max_message_bytes,
                label="calendar notification message").decode("utf-8")
            _check_notification_text_limits(args.title, message, local_policy)
            notifier = LocalNtfyNotifier(
                args.base_url, args.topic, cache_mode=args.cache_mode)
            payload = {
                "schema": "ozagia.outcomes.calendar_notification_result.v1",
                **dispatch_local_notification(
                    store, args.intent,
                    occurrence_id=args.occurrence_id,
                    schedule_revision=args.schedule_revision,
                    notifier=notifier, title=args.title, message=message,
                    now_ms=(args.now_ms if args.now_ms is not None
                            else time.time_ns() // 1_000_000),
                    actor="local-cli"),
            }
        elif args.action == "calendar-notify-due-local":
            assert local_policy is not None
            _check_notification_text_limits(args.title, None, local_policy)
            message = _read_limited_file(
                args.message_file,
                maximum=local_policy.notification_max_message_bytes,
                label="calendar notification message").decode("utf-8")
            _check_notification_text_limits(args.title, message, local_policy)
            notifier = LocalNtfyNotifier(
                args.base_url, args.topic, cache_mode=args.cache_mode)
            payload = {
                "schema": "ozagia.outcomes.calendar_notification_result.v1",
                **dispatch_due_local_notification(
                    store, args.intent, occurrence_id=args.occurrence_id,
                    schedule_revision=args.schedule_revision, work_id=args.work_id,
                    notifier=notifier, title=args.title, message=message,
                    now_ms=(args.now_ms if args.now_ms is not None
                            else time.time_ns() // 1_000_000),
                    actor="local-cli"),
            }
        elif args.action == "calendar-notify-supervise-local":
            assert local_policy is not None
            routes = _read_json_file(
                args.routes_file, expected=dict,
                label="calendar notification routes")
            _check_notification_routes(routes, local_policy)
            if args.ics_url:
                if not args.allowed_calendar_host:
                    raise OutcomeValidationError(
                        "--allowed-calendar-host is required with --ics-url")
                source = HTTPSICSCalendarSource(
                    args.ics_url, source_id=args.source_id,
                    allowed_hosts=(args.allowed_calendar_host,),
                    policy="notify", default_tzid=args.default_timezone,
                    actor="local-calendar-url-import",
                    max_bytes=local_policy.calendar_max_bytes,
                    max_events=local_policy.calendar_max_events)
            else:
                if args.allowed_calendar_host:
                    raise OutcomeValidationError(
                        "--allowed-calendar-host requires --ics-url")
                source = ICSFileSource(
                    args.ics_file, source_id=args.source_id, policy="notify",
                    default_tzid=args.default_timezone,
                    actor="local-calendar-import",
                    max_bytes=local_policy.calendar_max_bytes,
                    max_events=local_policy.calendar_max_events)
            payload = supervise_ics_notifications(
                source, store, args.intent, routes=routes,
                base_url=args.base_url, cache_mode=args.cache_mode,
                limit=args.limit,
                after_occurrence_id=args.after_occurrence_id,
                snapshot_seq=args.snapshot_seq, actor="local-cli")
        elif args.action == "calendar-notification-reconcile":
            assert local_policy is not None
            existing = project_notifications(store, args.intent).get(
                args.notification_id)
            if existing is None:
                raise OutcomeValidationError(
                    "notification intent is missing")
            reconciliation = existing.get("reconciliation")
            if reconciliation is not None:
                payload = {
                    "schema": "ozagia.outcomes.calendar_notification_reconciliation.v1",
                    "intent_id": args.intent,
                    "notification_id": args.notification_id,
                    "state": "server_observed",
                    "topic": reconciliation["topic"],
                    "message_id": reconciliation["message_id"],
                    "published_at": reconciliation["published_at"],
                    "event_ref": existing["reconciliation_ref"],
                    "duplicate": True,
                }
            else:
                if existing.get("state") not in {None, "uncertain"}:
                    raise OutcomeValidationError(
                        "only a pending or uncertain notification can be reconciled")
                if not sys.stdin.isatty() or not sys.stderr.isatty():
                    raise OutcomeValidationError(
                        "notification reconciliation requires an interactive terminal")
                _require_local_respondent_allowed(
                    local_policy.allowed_local_respondents)
                notifier = LocalNtfyNotifier(
                    args.base_url, existing["topic"],
                    cache_mode="server-default")
                receipt = notifier.lookup_cached_message(
                    args.message_id,
                    expected_sequence_id=args.notification_id,
                    expected_content_sha256=existing["content_sha256"])
                observer = _confirm_cached_notification_observation(
                    args.intent, args.notification_id, receipt,
                    allowed_respondents=(
                        local_policy.allowed_local_respondents))
                payload = {
                    "schema": "ozagia.outcomes.calendar_notification_reconciliation.v1",
                    **record_notification_reconciliation(
                        store, args.intent,
                        notification_id=args.notification_id,
                        topic=receipt.topic, message_id=receipt.message_id,
                        published_at=receipt.published_at,
                        content_sha256=existing["content_sha256"],
                        observer_principal=observer, actor=observer),
                }
        elif args.action == "forecast":
            if args.forecast_action == "list":
                if not 1 <= args.limit <= 1000:
                    raise OutcomeValidationError(
                        "limit must be between 1 and 1000")
                items = project_forecasts(store, args.intent)
                selected = items[-args.limit:]
                payload = {
                    "schema": "ozagia.outcomes.forecast_list.v1",
                    "intent_id": args.intent,
                    "count": len(selected),
                    "total": len(items),
                    "truncated": len(items) > len(selected),
                    "omitted": max(0, len(items) - len(selected)),
                    "items": selected,
                }
            else:
                if args.forecast_action == "from-measurements":
                    run_ids = _bounded_identifier_list(
                        _read_json_file(args.run_ids_file, expected=list,
                                        label="selected run IDs"),
                        label="selected run IDs")
                    result = record_forecast_from_measurements(
                        store, args.intent, forecast_id=args.forecast_id,
                        run_ids=run_ids,
                        followup_at_ms=args.followup_at_ms,
                        deadline_ms=args.deadline_ms,
                        minimum_sample_size=args.minimum_sample_size)
                else:
                    attempt_ids = _bounded_identifier_list(
                        _read_json_file(args.attempt_ids_file, expected=list,
                                        label="selected attempt IDs"),
                        label="selected attempt IDs")
                    result = record_forecast_from_attempts(
                        store, args.intent, forecast_id=args.forecast_id,
                        attempt_ids=attempt_ids,
                        followup_at_ms=args.followup_at_ms,
                        deadline_ms=args.deadline_ms,
                        minimum_sample_size=args.minimum_sample_size)
                payload = {
                    "schema": "ozagia.outcomes.forecast_record_result.v1",
                    **result,
                }
        elif args.action == "work-add":
            payload = {"schema": "ozagia.outcomes.work_result.v1",
                       **store.add_work(
                           args.intent, args.title, kind=args.kind,
                           work_id=args.work_id,
                           revision_hash=args.revision_hash,
                           context_refs=args.context_ref,
                           depends_on=args.depends_on,
                           project_link_id=args.project_link_id,
                           idempotency_key=args.idempotency_key)}
        elif args.action == "work-interrupt":
            payload = {
                "schema": "ozagia.outcomes.work_interruption_result.v1",
                **store.interrupt_work(
                    args.intent, args.work_id, args.cause, reason=args.reason,
                    expected_revision_hash=args.expected_revision_hash,
                    revocation_ref=args.revocation_ref,
                    actor="local-cli",
                    idempotency_key=args.idempotency_key),
            }
        elif args.action == "work-cancel-request":
            payload = {
                "schema": "ozagia.outcomes.cancellation_request_result.v1",
                **store.request_work_cancellation(
                    args.intent, args.work_id, args.attempt_id,
                    cause=args.cause, reason=args.reason,
                    effect_ref=args.effect_ref,
                    expected_revision_hash=args.expected_revision_hash,
                    lease_generation=args.lease_generation, actor="local-cli",
                    idempotency_key=args.idempotency_key),
            }
        elif args.action == "work-cancel-finalize":
            payload = {
                "schema": "ozagia.outcomes.cancellation_finalization_result.v1",
                **store.finalize_work_cancellation(
                    args.intent, args.request_ref, actor="local-cli"),
            }
        elif args.action == "work-retry":
            payload = {
                "schema": "ozagia.outcomes.work_result.v1",
                **store.retry_work(
                    args.intent, args.work_id, reason=args.reason,
                    actor="local-cli",
                    idempotency_key=args.idempotency_key),
            }
        elif args.action == "workflow-set":
            nodes = _read_json_file(args.nodes_file, expected=dict,
                                    label="workflow nodes")
            edges = _read_json_file(args.edges_file, expected=list,
                                    label="workflow edges")
            payload = {"schema": "ozagia.outcomes.workflow_graph.v1",
                       **store.set_workflow_graph(
                           args.intent, nodes, edges,
                           idempotency_key=args.idempotency_key,
                           revision_hash=args.revision_hash)}
        elif args.action == "workflow-branch-gate":
            payload = _record_workflow_branch_gate(store, args)
        elif args.action == "consultation-respond":
            assert local_policy is not None
            policy = validate_consultation_policy(_read_json_file(
                args.policy_file, expected=dict,
                label="consultation policy"))
            principal = _confirm_local_consultation_response(
                args.intent, args.work_id, args.response_id, args.outcome,
                policy.get("policy_ref"),
                allowed_respondents=_intersect_respondents(
                    policy.get("allowed_respondents"),
                    local_policy.allowed_local_respondents))
            store.actor = principal
            payload = {"schema": "ozagia.outcomes.consultation_response_result.v1",
                       **record_consultation_response(
                           store, args.intent, args.work_id, policy,
                           response_id=args.response_id,
                           respondent_ref=principal,
                           outcome=args.outcome,
                           observed_at_ms=args.observed_at_ms)}
        elif args.action == "consultation-status":
            policy = (_read_json_file(
                args.policy_file, expected=dict, label="consultation policy")
                if args.policy_file else None)
            payload = ManualOutcomesAdapter(store).consultation_status(
                args.intent, args.work_id, policy=policy)
        elif args.action == "consultation-gate":
            payload = {"schema": "ozagia.outcomes.consultation_gate_result.v1",
                       **create_consultation_gate(
                           store, args.intent, args.work_id, args.outcome,
                           args.gate_id, actor=args.actor,
                           idempotency_key=args.idempotency_key)}
        elif args.action == "decision-record":
            state = store.materialize()
            intent = state.intent(args.intent)
            gate = state.gates.get(args.gate_id)
            if gate is None or gate.intent_id != args.intent:
                raise OutcomeNotFoundError(
                    f"gate {args.gate_id!r} does not exist")
            if gate.payload.get("revision_hash") != intent.revision_hash:
                raise OutcomeStaleError(
                    "the gate is bound to an old intent revision")
            operator_actor = _confirm_local_decision(
                args.gate_id, args.decision, gate.payload)
            result = store.record_decision(
                args.intent, args.gate_id, args.decision,
                revision_hash=intent.revision_hash,
                action_digest=gate.payload.get("action_digest"),
                target=gate.payload.get("target"),
                expected_base=gate.payload.get("expected_base"),
                policy_version=gate.payload.get("policy_version"),
                evidence_refs=gate.payload.get("evidence_refs", ()),
                detail=args.detail, actor=operator_actor,
                idempotency_key=args.idempotency_key)
            payload = {"schema": "ozagia.outcomes.decision_result.v1",
                       **result}
        elif args.action == "workflow-branch-select":
            payload = {"schema": "ozagia.outcomes.workflow_branch_selection_result.v1",
                       **store.select_workflow_branch(
                           args.intent, args.branch, args.outcome,
                           decision_ref=args.decision_ref, actor=args.actor,
                           idempotency_key=args.idempotency_key)}
        elif args.action == "consultation-resolve":
            payload = {"schema": "ozagia.outcomes.consultation_resolution_result.v1",
                       **resolve_consultation(
                           store, args.intent, args.work_id, args.outcome,
                           gate_id=args.gate_id,
                           decision_ref=args.decision_ref, actor=args.actor,
                           idempotency_key=args.idempotency_key)}
        elif args.action == "expertise-define":
            raw_content = _read_limited_file(
                args.content_file, maximum=MAX_CONTENT_CHARS * 4,
                label="expertise content")
            try:
                content = raw_content.decode("utf-8")
            except UnicodeDecodeError:
                raise OutcomeValidationError(
                    "expertise content must be UTF-8") from None
            applicability = (
                _read_json_file(args.applicability_file, expected=dict,
                                label="expertise applicability")
                if args.applicability_file else {})
            define_expertise(
                store, args.intent, args.expertise_id, args.version, content,
                scope_ref=args.scope_ref,
                provenance_refs=args.provenance_ref,
                applicability=applicability, actor=args.actor)
            definition = next(
                item for item in project_expertise(store, args.intent)
                if item["expertise_id"] == args.expertise_id
                and item["version"] == args.version)
            payload = {
                "schema": "ozagia.outcomes.expertise_definition_result.v1",
                "intent_id": args.intent,
                "expertise_id": args.expertise_id,
                "version": args.version,
                "scope_ref": args.scope_ref,
                "content_sha256": definition["content_sha256"],
                "definition_ref": definition["definition_ref"],
                "provenance_refs": definition["provenance_refs"],
                "applicability": definition["applicability"],
                "active": definition["active"],
            }
        elif args.action == "expertise-export":
            package = export_expertise_package(
                store, args.intent, args.expertise_id, args.version)
            encoded = serialize_expertise_package(package)
            _write_explicit_output(args.output, encoded,
                                   overwrite=args.overwrite)
            payload = {
                "schema": "ozagia.outcomes.expertise_package_export_result.v1",
                "intent_id": args.intent,
                "expertise_id": args.expertise_id,
                "version": args.version,
                "package_sha256": package["package_sha256"],
                "output": str(Path(args.output).expanduser()),
                "bytes_written": len(encoded),
            }
        elif args.action == "expertise-signature":
            package_bytes = _read_limited_file(
                args.input, maximum=MAX_PACKAGE_BYTES,
                label="expertise package")
            package = parse_expertise_package(package_bytes)
            private_key = _read_private_signing_key(
                args.private_key, maximum=MAX_PACKAGE_BYTES,
                )
            signature = sign_expertise_package(package, private_key)
            encoded = json.dumps(
                signature, ensure_ascii=False, sort_keys=True,
                separators=(",", ":")).encode("utf-8")
            if len(encoded) > MAX_SIGNATURE_BYTES:
                raise OutcomeValidationError(
                    "expertise signature exceeds size limit")
            _write_explicit_output(args.output, encoded,
                                   overwrite=args.overwrite)
            payload = {
                "schema": "ozagia.outcomes.expertise_package_signature_result.v1",
                "package_sha256": signature["package_sha256"],
                "key_id": signature["key_id"],
                "output": str(Path(args.output).expanduser()),
                "bytes_written": len(encoded),
            }
        elif args.action == "expertise-import":
            encoded = _read_limited_file(
                args.input, maximum=MAX_PACKAGE_BYTES,
                label="expertise package")
            package = parse_expertise_package(encoded)
            applicability = (
                _read_json_file(args.applicability_file, expected=dict,
                                label="expertise applicability")
                if args.applicability_file else None)
            has_signature = args.signature_file is not None
            has_public_key = args.trusted_public_key is not None
            if has_signature != has_public_key:
                raise OutcomeValidationError(
                    "--signature-file and --trusted-public-key must be used together")
            if args.require_signature and not has_signature:
                raise OutcomeValidationError(
                    "--require-signature needs a sidecar and pinned public key")
            import_options = {
                "scope_ref": args.scope_ref,
                "consumer_applicability": applicability,
                "expertise_id": args.expertise_id,
                "version": args.version,
                "actor": args.actor,
            }
            if has_signature:
                signature_bytes = _read_limited_file(
                    args.signature_file, maximum=MAX_SIGNATURE_BYTES,
                    label="expertise signature")
                signature = parse_expertise_package_signature(signature_bytes)
                trusted_key = _read_limited_file(
                    args.trusted_public_key, maximum=MAX_PACKAGE_BYTES,
                    label="trusted publisher key")
                payload = import_signed_expertise_package(
                    store, args.intent, package, signature=signature,
                    trusted_public_key_pem=trusted_key, **import_options)
            else:
                payload = import_expertise_package(
                    store, args.intent, package, **import_options)
        elif args.action == "expertise-fetch":
            trusted_key = _read_limited_file(
                args.trusted_public_key, maximum=MAX_PACKAGE_BYTES,
                label="trusted publisher key")
            applicability = (
                _read_json_file(args.applicability_file, expected=dict,
                                label="expertise applicability")
                if args.applicability_file else None)
            fetched = fetch_signed_expertise_package(
                args.url, expertise_id=args.expertise_id,
                version=args.version, allowed_hosts=args.allowed_host,
                trusted_public_key_pem=trusted_key,
                expected_sha256=args.expected_sha256,
                allow_http_loopback=args.allow_http_loopback)
            payload = import_signed_expertise_package(
                store, args.intent, fetched["package"],
                signature=fetched["signature"],
                trusted_public_key_pem=trusted_key,
                scope_ref=args.scope_ref,
                consumer_applicability=applicability,
                expertise_id=args.expertise_id,
                version=args.version,
                actor=args.actor)
        elif args.action == "expertise-list":
            items = project_expertise(store, args.intent)
            payload = {
                "schema": "ozagia.outcomes.expertise_list.v1",
                "intent_id": args.intent,
                "count": len(items),
                "items": items,
            }
        elif args.action == "expertise-check":
            payload = check_expertise_readiness(
                store, args.intent, args.work_id, args.expertise_id)
        elif args.action in {"expertise-activate", "expertise-revoke"}:
            matches = [item for item in project_expertise(store, args.intent)
                       if item["expertise_id"] == args.expertise_id
                       and item["version"] == args.version]
            if not matches:
                raise OutcomeNotFoundError(
                    f"expertise {args.expertise_id!r} v{args.version} does not exist")
            definition = matches[0]
            if definition["scope_ref"] != args.scope_ref:
                raise OutcomeStaleError(
                    "expertise scope does not match the requested scope")
            actor = _confirm_expertise_action(
                args.expertise_action, args.expertise_id, args.version,
                args.scope_ref, definition["content_sha256"])
            if args.expertise_action == "activate":
                result = activate_expertise_version(
                    store, args.intent, args.expertise_id, args.version,
                    scope_ref=args.scope_ref, actor=actor)
            else:
                result = revoke_expertise_version(
                    store, args.intent, args.expertise_id, args.version,
                    scope_ref=args.scope_ref, actor=actor)
            payload = {
                "schema": f"ozagia.outcomes.expertise_{args.expertise_action}_result.v1",
                "intent_id": args.intent,
                "expertise_id": args.expertise_id,
                "version": args.version,
                "scope_ref": args.scope_ref,
                "content_sha256": definition["content_sha256"],
                **result,
            }
        elif args.action == "expertise-score":
            cases = _read_json_file(args.cases_file, expected=list,
                                    label="expertise cases")
            payload = score_held_out_comparison(
                cases,
                expertise_authoring_ms=args.authoring_ms,
                expertise_review_ms=args.review_ms,
                expertise_maintenance_ms=args.maintenance_ms,
                expertise_authoring_cost_microusd=args.authoring_cost_microusd,
                expertise_review_cost_microusd=args.review_cost_microusd,
                expertise_maintenance_cost_microusd=args.maintenance_cost_microusd,
            )
        elif args.action == "project-scope-grant":
            result = store.grant_project_scope(
                args.intent, args.link, args.capability, actor=args.actor,
                idempotency_key=args.idempotency_key)
            payload = {"schema": "ozagia.outcomes.project_scope_grant_result.v1",
                       **result}
        elif args.action == "project-scope-revoke":
            result = store.revoke_project_scope(
                args.intent, args.link, actor=args.actor, reason=args.reason,
                idempotency_key=args.idempotency_key)
            payload = {"schema": "ozagia.outcomes.project_scope_revoke_result.v1",
                       **result}
        elif args.action == "settings-preview":
            values = _read_json_file(args.values_file, expected=dict,
                                     label="settings values")
            payload = {"schema": "ozagia.outcomes.settings_transaction_result.v1",
                       **preview_settings(
                           store, args.intent, args.transaction, values,
                           policy_ref=args.policy_ref, actor=args.actor)}
        elif args.action == "settings-gate":
            payload = {"schema": "ozagia.outcomes.settings_transaction_result.v1",
                       **create_settings_gate(
                           store, args.intent, args.transaction, args.gate_id,
                           operation=args.operation, actor=args.actor)}
        elif args.action == "settings-apply":
            payload = {"schema": "ozagia.outcomes.settings_transaction_result.v1",
                       **apply_settings(
                           store, args.intent, args.transaction, args.decision_ref,
                           policy_ref=args.policy_ref,
                           actor=args.actor)}
        elif args.action == "settings-rollback":
            payload = {"schema": "ozagia.outcomes.settings_transaction_result.v1",
                       **rollback_settings(
                           store, args.intent, args.transaction, args.decision_ref,
                           policy_ref=args.policy_ref,
                           actor=args.actor)}
        elif args.action == "effect":
            payload = _apply_host_effect(store, args)
        elif args.action == "effect-local":
            payload = _apply_local_effect(store, args)
        elif args.action == "reconcile":
            payload = _reconcile_effect(store, args)
        elif args.action == "validate":
            payload = _validate_recorded_effect(store, args)
        elif args.action in {"measurement", "measure"}:
            if args.measurement_action == "record":
                result = record_measurement(
                    store, args.intent, kind=args.kind,
                    measurement_id=args.measurement_id, run_id=args.run_id,
                    observed_at_ms=args.observed_at,
                    revision_hash=args.revision_hash,
                    duration_ms=args.duration_ms,
                    input_tokens=args.input_tokens,
                    output_tokens=args.output_tokens,
                    cost_microusd=args.cost_microusd,
                    related_id=args.related_id, rating=args.rating,
                    work_context=args.work_context)
                payload = {"schema": "ozagia.outcomes.measurement_result.v1",
                           **result}
            else:
                payload = {"schema": "ozagia.outcomes.measurement_summary.v1",
                           "kind": "measurement_summary",
                           **summarize_measurements(store, args.intent)}
        else:  # pragma: no cover - argparse enforces the choices
            print(f"{PROG}: unknown action {args.action!r}", file=sys.stderr)
            return 2
    except OutcomeError as exc:
        print(f"{PROG}: {exc.code}: {exc}", file=sys.stderr)
        return 2
    except (ValueError, OSError) as exc:
        print(f"{PROG}: settings_operation_refused: {exc}", file=sys.stderr)
        return 2
    except LocalNtfyError as exc:
        print(f"{PROG}: notification_refused: {exc}", file=sys.stderr)
        return 2
    except (AdapterConfigurationError, BindingError) as exc:
        print(f"{PROG}: host_effect_refused: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(payload, indent=2, sort_keys=True))
    else:
        print(render_text(payload))
    return 0


MAX_WORKFLOW_JSON_BYTES = 64 * 1024


def _read_strict_json(value: str, maximum: int, label: str) -> Any:
    """Read bounded no-follow local JSON and reject duplicate object keys."""
    path = Path(value).expanduser()
    flags = (os.O_RDONLY | getattr(os, "O_CLOEXEC", 0)
             | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))
    try:
        fd = os.open(path, flags)
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode):
                raise OutcomeValidationError(f"{label} must be a regular file")
            if info.st_size > maximum:
                raise OutcomeValidationError(f"{label} exceeds {maximum} bytes")
            with os.fdopen(fd, "rb", closefd=False) as handle:
                raw = handle.read(maximum + 1)
        finally:
            os.close(fd)
    except OSError as exc:
        raise OutcomeValidationError(f"cannot read {label}: {exc}") from None
    if len(raw) > maximum:
        raise OutcomeValidationError(f"{label} exceeds {maximum} bytes")
    depth = 0
    in_string = escaped = False
    for byte in raw:
        if in_string:
            if escaped:
                escaped = False
            elif byte == 0x5C:
                escaped = True
            elif byte == 0x22:
                in_string = False
        elif byte == 0x22:
            in_string = True
        elif byte in (0x5B, 0x7B):
            depth += 1
            if depth > 64:
                raise OutcomeValidationError(f"{label} nesting exceeds 64 levels")
        elif byte in (0x5D, 0x7D):
            depth -= 1
    def unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, item in pairs:
            if key in result:
                raise ValueError("duplicate JSON key")
            result[key] = item
        return result
    try:
        return json.loads(raw, object_pairs_hook=unique)
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError, RecursionError):
        raise OutcomeValidationError(f"{label} is not valid unique-key JSON") from None


def _read_limited_file(value: str, *, maximum: int, label: str) -> bytes:
    """Read one explicitly named local file with a strict byte limit."""
    try:
        with Path(value).expanduser().open("rb") as handle:
            raw = handle.read(maximum + 1)
    except OSError as exc:
        raise OutcomeValidationError(f"cannot read {label} file: {exc}") from None
    if len(raw) > maximum:
        raise OutcomeValidationError(f"{label} file exceeds {maximum} bytes")
    return raw


def _read_private_signing_key(value: str, *, maximum: int) -> bytes:
    """Read an explicitly selected private key without following links.

    POSIX requires a regular file with no group/other permissions. Other
    platforms rely on their filesystem ACLs because Unix mode bits do not
    describe their access-control model.
    """
    target = Path(value).expanduser()
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    try:
        descriptor = os.open(target, flags)
    except OSError as exc:
        raise OutcomeValidationError(
            f"cannot safely open expertise signing key: {exc}") from None
    try:
        metadata = os.fstat(descriptor)
        if not stat.S_ISREG(metadata.st_mode):
            raise OutcomeValidationError(
                "expertise signing key must be a regular file")
        if os.name == "posix" and metadata.st_mode & 0o077:
            raise OutcomeValidationError(
                "POSIX expertise signing key must have no group/other "
                "permissions; run chmod 600 on the key file")
        with os.fdopen(descriptor, "rb") as handle:
            descriptor = -1
            raw = handle.read(maximum + 1)
    except OSError as exc:
        raise OutcomeValidationError(
            f"cannot read expertise signing key: {exc}") from None
    finally:
        if descriptor >= 0:
            os.close(descriptor)
    if len(raw) > maximum:
        raise OutcomeValidationError(
            f"expertise signing key file exceeds {maximum} bytes")
    return raw


def _write_explicit_output(value: str, data: bytes, *, overwrite: bool) -> None:
    """Atomically write an export only at the caller's explicit file path."""
    target = Path(value).expanduser()
    temporary: str | None = None
    try:
        fd, temporary = tempfile.mkstemp(
            prefix=".ozagia-expertise-", dir=str(target.parent))
        if hasattr(os, "fchmod"):
            os.fchmod(fd, 0o600)
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        if overwrite:
            os.replace(temporary, target)
            temporary = None
        else:
            # Linking the completed temporary file gives create-only semantics
            # without following or replacing an existing symlink.
            os.link(temporary, target)
            os.unlink(temporary)
            temporary = None
        try:
            parent_fd = os.open(target.parent, os.O_RDONLY)
        except OSError:
            parent_fd = None
        if parent_fd is not None:
            try:
                try:
                    os.fsync(parent_fd)
                except OSError:
                    # Some supported filesystems/platforms do not fsync dirs.
                    pass
            finally:
                os.close(parent_fd)
    except FileExistsError:
        raise OutcomeValidationError(
            "expertise package output already exists; use --overwrite") from None
    except OSError as exc:
        raise OutcomeValidationError(
            f"cannot write expertise package output: {exc}") from None
    finally:
        if temporary is not None:
            try:
                os.unlink(temporary)
            except FileNotFoundError:
                pass


def _read_json_file(value: str, *, expected: type, label: str) -> Any:
    """Read a bounded local JSON input file with the expected top-level type."""
    try:
        with Path(value).expanduser().open("rb") as handle:
            raw = handle.read(MAX_WORKFLOW_JSON_BYTES + 1)
    except OSError as exc:
        raise OutcomeValidationError(f"cannot read {label} JSON file: {exc}") from None
    if len(raw) > MAX_WORKFLOW_JSON_BYTES:
        raise OutcomeValidationError(
            f"{label} JSON file exceeds {MAX_WORKFLOW_JSON_BYTES} bytes")
    try:
        parsed = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise OutcomeValidationError(f"{label} file is not valid JSON") from None
    if not isinstance(parsed, expected):
        name = "object" if expected is dict else "array"
        raise OutcomeValidationError(f"{label} JSON must be an {name}")
    return parsed


def _bounded_identifier_list(value: Any, *, label: str) -> list[str]:
    """Validate an explicitly selected bounded cohort of canonical IDs."""
    if not isinstance(value, list) or not value:
        raise OutcomeValidationError(f"{label} must be a nonempty JSON array")
    if len(value) > 10_000:
        raise OutcomeValidationError(f"{label} exceeds 10000 IDs")
    return [outcome_records.identifier(item, f"{label}[{index}]")
            for index, item in enumerate(value)]


def _record_workflow_branch_gate(
        store: OutcomeStore, args: argparse.Namespace) -> dict[str, Any]:
    """Validate a declared branch choice and append its exact required gate."""
    state = store.materialize()
    intent = state.intent(args.intent)
    if state.workflow_revision_hash.get(intent.intent_id) != intent.revision_hash:
        raise OutcomeValidationError(
            "the current intent revision has no persisted workflow graph")
    branch = state.work.get(args.branch)
    if (branch is None or branch.intent_id != intent.intent_id
            or branch.revision_hash != intent.revision_hash):
        raise OutcomeNotFoundError(
            f"current-revision branch {args.branch!r} does not exist")
    if (branch.workflow_node is None
            or branch.workflow_node.get("node_type") != "branch"):
        raise OutcomeValidationError("work item is not a branch node")
    selected_branch_children(branch.workflow_node, args.outcome)
    action_digest = workflow_branch_action_digest(
        intent.intent_id, intent.revision_hash, args.branch, args.outcome)
    detail = f"Approve workflow branch outcome {args.branch} -> {args.outcome}"
    result = store.record_gate(
        intent.intent_id, args.gate_id, required=True,
        revision_hash=intent.revision_hash, action_digest=action_digest,
        target=args.branch, detail=detail, actor=args.actor,
        idempotency_key=args.idempotency_key)
    return {
        "schema": "ozagia.outcomes.workflow_branch_gate_result.v1",
        "intent_id": intent.intent_id,
        "branch_id": args.branch,
        "outcome": args.outcome,
        "gate_id": args.gate_id,
        "revision_hash": intent.revision_hash,
        "action_digest": action_digest,
        "target": args.branch,
        "required": True,
        **result,
    }


def _apply_host_effect(store: OutcomeStore, args: argparse.Namespace) -> dict[str, Any]:
    """Apply the CLI's explicit one-file operation through the host client."""
    raw_capability = os.environ.get("OZAGIA_OUTCOMES_HOST_GRANT")
    if not raw_capability or len(raw_capability) > 2048:
        raise BindingError("OZAGIA_OUTCOMES_HOST_GRANT is required")
    try:
        capability_value = json.loads(raw_capability)
    except (TypeError, ValueError):
        raise BindingError("host effect capability is invalid") from None
    capability = HostEffectCapability.from_host_response(capability_value)
    try:
        with Path(args.new_text_file).expanduser().open("rb") as handle:
            encoded_text = handle.read(HOST_EFFECT_MAX_BYTES + 1)
        if len(encoded_text) > HOST_EFFECT_MAX_BYTES:
            raise BindingError("new text file exceeds the 1 MiB limit")
        new_text = encoded_text.decode("utf-8")
    except (OSError, UnicodeError):
        raise BindingError("new text file is unavailable or invalid UTF-8") from None
    request = EffectRequest(
        intent_id=args.intent, attempt_id=args.attempt, target=args.target,
        expected_base=args.expected_base, new_text=new_text,
        grant_epoch=capability.grant_epoch)
    adapter = compose_host_backed_adapter(store)
    return adapter.apply(request, capability=capability)


def _apply_local_effect(store: OutcomeStore,
                        args: argparse.Namespace) -> dict[str, Any]:
    """Apply one bounded local edit through Ozagia's journal and txn."""
    try:
        with Path(args.new_text_file).expanduser().open("rb") as handle:
            encoded_text = handle.read(DEFAULT_MAX_BYTES + 1)
        if len(encoded_text) > DEFAULT_MAX_BYTES:
            raise OutcomeValidationError("new text file exceeds the 1 MiB limit")
        new_text = encoded_text.decode("utf-8")
    except (OSError, UnicodeError):
        raise OutcomeValidationError(
            "new text file is unavailable or invalid UTF-8") from None
    effect = EffectAdapter(store).apply(EffectRequest(
        intent_id=args.intent,
        attempt_id=args.attempt,
        target=args.target,
        expected_base=args.expected_base,
        new_text=new_text,
        grant_epoch=args.grant_epoch,
        effect_key=args.effect_key,
        max_bytes=DEFAULT_MAX_BYTES,
    ))
    return {
        "schema": "ozagia.outcomes.local_effect_result.v1",
        "effect": effect.to_dict(),
    }


def _reconcile_effect(store: OutcomeStore,
                      args: argparse.Namespace) -> dict[str, Any]:
    """Record an explicit resolution after inspecting an uncertain effect."""
    if args.resolution == "applied" and not args.new_hash:
        raise OutcomeValidationError(
            "--new-hash is required when reconciling an applied effect")
    if args.idempotency_key and args.observed_at is None:
        raise OutcomeValidationError(
            "--observed-at is required with --idempotency-key")
    effect = EffectAdapter(store).reconcile(
        args.intent, args.attempt, args.effect_key, args.resolution,
        observed_base=args.observed_base, new_hash=args.new_hash,
        backup_ref=args.backup_ref, note=args.note,
        idempotency_key=args.idempotency_key, now_ms=args.observed_at)
    return {
        "schema": "ozagia.outcomes.reconciliation_result.v1",
        "kind": "effect_reconciliation",
        "effect": effect.to_dict(),
    }


def _validate_recorded_effect(store: OutcomeStore,
                              args: argparse.Namespace) -> dict[str, Any]:
    """Validate only the exact applied effect named by the journal key."""
    if args.idempotency_key and args.observed_at is None:
        raise OutcomeValidationError(
            "--observed-at is required with --idempotency-key")
    effect = recorded_effect_result(store, args.intent, args.effect_key)
    if effect is None:
        raise OutcomeNotFoundError("applied effect receipt was not found")
    if not effect.applied:
        raise OutcomeTransitionError(
            "validation requires an applied or reconciled-applied effect")
    current_intent = store.materialize().intent(args.intent)
    if effect.revision_hash != current_intent.current_revision.revision_hash:
        raise OutcomeStaleError(
            "the effect receipt belongs to an older intent revision")
    test_argv = None
    if args.test_argv_json is not None:
        try:
            parsed_argv = json.loads(args.test_argv_json)
        except (TypeError, ValueError):
            raise OutcomeValidationError(
                "--test-argv-json must be a JSON array of strings") from None
        if (not isinstance(parsed_argv, list)
                or any(not isinstance(part, str) for part in parsed_argv)):
            raise OutcomeValidationError(
                "--test-argv-json must be a JSON array of strings")
        test_argv = parsed_argv
    result = validate_effect(
        store, effect, timeout_s=args.timeout,
        idempotency_key=args.idempotency_key,
        observed_at=args.observed_at,
        require_current_revision=True,
        test_argv=test_argv)
    return {
        "schema": "ozagia.outcomes.validation_result.v1",
        **result.to_dict(),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog=PROG,
        description=("Inspect durable outcomes, validate an applied Python "
                     "effect or submit one explicit local or "
                     "host-authorized effect."))
    _add_commands(parser)
    return run(parser.parse_args(argv))


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
