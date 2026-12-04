# Intent-to-outcomes Stage 1B adapter audit

Date: 2026-11-30. Status: **optional migration-adapter audit; superseded as a
Stage 1B gate by the Ozagia replacement direction recorded later on 2026-11-30**.
This audit checks the Ozagia-side Dev Manager client and source availability.
It does not call a live service, run a model, or modify the Dev Manager
checkout.

## Evidence checked

- The Ozagia adapter in `src/ozagia/integrations/outcomes/` pins host work to a
  signed binding, imports descriptive attempt/validation/review context, and
  refuses to treat imported context as Ozagia validation or gate evidence.
- Focused tests:

  ```text
  PYTHONPATH=src python3 -m pytest \
    tests/test_outcomes_dev_manager_evidence_import.py \
    tests/test_outcomes_dev_manager_evidence_http.py \
    tests/test_dev_manager_host_effect_integration.py \
    tests/test_outcomes_dev_manager_contract.py \
    tests/test_outcomes_host_client.py -q -rs --tb=short
  131 passed, 2 skipped in 13.01s
  ```

- Both skips are source-backed integration tests. They require
  `DEV_MANAGER_APP_SRC` and skip when it is absent. The passing tests exercise
  the Ozagia client and simulated host responses; they do not establish that
  the available Dev Manager app implements the protocol.
- `scripts/run_fullapp_host_pilot.py` and
  `scripts/_host_fullapp_runner.py` define a disposable, model-free end-to-end
  pilot. The runner expects the host routes `/api/outcomes-host/status`,
  `/api/outcomes-host/registrations` and `/api/outcomes-host/grants`, plus the
  signed binding and evidence APIs. The runner uses temporary databases and
  workspaces and records a simulated operator decision.
- The available `/home/matt/ozmadev/internal/dev-manager` worktree is at
  `0e7877a71900a18d0d5e5f5daf7f70878871e42c0` and has extensive modified and
  untracked files. Its `app/main.py` includes the operator-only `/api/ozagia`
  capability router, but does not register an outcomes-host router; searches
  found no `/api/outcomes-host` implementation in its `app/` tree. This dirty
  worktree is not a pinned integration target.
- The staged source under `/applications/data/ozma-review/app-src` identifies
  itself as a snapshot from 2026-11-12 at host revision
  `fb12fbdadbf566a5c8398ba97048e002f29d9fe9`. It also has no outcomes-host
  route, so it cannot run the current full-app pilot.

## Adapter finding

The Ozagia-side protocol client, signed binding checks, provenance import and
effect adapter have meaningful fixture coverage. The host-side API required by
the optional migration runner is absent from both checked application sources;
therefore this is not evidence of a full-app Dev Manager integration.

After this audit, the product direction was clarified: **Ozagia is intended to
replace Dev Manager.** The main Stage 1B exit is therefore an Ozagia-native
change/review/recovery pilot in an isolated Ozagia checkout. Dev Manager is a
historical comparison and optional migration source; its API is not a runtime
dependency or Stage 1B gate. The absent routes and skips above do not block that
native pilot. See the [current delivery plan](../plans/2026-11-27_intent_to_outcomes_delivery.md).

## Next required evidence

1. Select a bounded Ozagia-owned code or documentation change and run it in an
   isolated Ozagia checkout through the local outcomes journal and edit
   transaction.
2. Retain the intent/revision, effect receipt, validation evidence, operator
   decision, outcome view, restart/replay results, and the baseline comparison
   limits under a unique evidence artifact.
3. Keep model calls under the repository's explicit live opt-in and approval.
   Do not use a simulated operator decision as evidence of a real operator
   review.
4. Revisit the Stage 0 source-pin discrepancy only when reporting a direct
   quantitative comparison with the old Dev Manager process.

The stage/store-boundary decision and the remaining Stage 1B requirements are
tracked in the [delivery plan](../plans/2026-11-27_intent_to_outcomes_delivery.md).
