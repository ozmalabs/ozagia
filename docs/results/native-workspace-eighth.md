# Native workspace · eighth integration run

[Launch instructions](native-workspace.md) · [Previous checkpoint](native-workspace-seventh.md) · [Plan](../plans/2026-12-24_native_intent_workspace.md)

## Plan a sprint

In **Projects → Review installation instructions**, enter an iteration name and a whole-point estimate. Review and approve each change separately. Return to **Group by… / Timeline → Iteration totals** to compare completed work, estimated points, unestimated tasks and blockers. These totals follow board filters. Zero points is distinct from no estimate. The [planning pilot](native-projects.md) accepts names of 1–64 characters and estimates of 0–999. There is no capacity forecast. Local inspection supports `--group-by iteration`; only the disposable demo offers edits.

![Qt iteration totals](../ui/preview/native-iterations.png)

## Follow project changes

Open **Project notifications** from the board. Select an estimate change and choose **Open task** to inspect the current card. Back returns to the notice. **Mark read** and **Show unread only** work within the latest 50 matching journal events. The [inbox](native-notifications.md) omits actor names and comment bodies. Read marks last for this session. No background notifications leave the workstation.

![Qt project notifications](../ui/preview/native-notifications.png)

## Watch a Studio recording

Rebuild the [Qt host](native-host.md) with `bash scripts/native_host_build.sh`. Use `ozagia-workspace --source calc.py --recording worker.json` with trusted relative files. Open **Worker timeline → Watch worker timeline**. Qt checks the selected recording every two seconds while this page is active. Unchanged observations keep their interaction handles. Updated frames receive new handles after SDK admission. Invalid revisions keep the last observations labelled cached. The terminal uses `r` for each check. [Recording validation](native-code.md) applies to manual and timed checks.

![Qt monitoring a synthetic recording](../ui/preview/native-watch.png)

Monitoring is local file polling. The checks run on the UI thread and may take longer on slow storage. Samples show project activity without establishing symbol causation. Production writers and remote dispatch remain gated under U4.

## Verification

The [combined native command](native-workspace-fourth.md) with `tests/test_intent_work_owner.py tests/test_intent_p2.py tests/test_intent_backlog_cli.py` added passed 344 tests in 108.86 seconds. This included the live Qt timer, Orca, Rust, Pyright and rollback checks. Two later inbox cases covering malformed work IDs and task navigation passed in a separate eight-test inbox run. Ruff passed across `src`, `tests` and `scripts`.

The offline installed-wheel drill built the host and rendered all eight sections, saved a view, forked a session and created a local release. Firefox 146.0.1 passed 129 interactions and 40 automated accessibility and reflow checks, including reviewed iteration and estimate changes, opening a task from a notification and filtering unread items. The decision trace recorded one decision, zero attempts and rejected a stale activation.
