# Stage 4 ICS reschedule through persistent timer catch-up

Date: 2026-12-03. Status: **local reschedule/catch-up integration passed; Stage 4 remains open.**

A temporary, uniquely named `Persistent=true` timer ran under the actual user systemd manager. It used one disposable project and the canonical `<project>/.ozagia/outcomes/` journal. The first local ICS snapshot contained one synthetic occurrence at sequence 1; a service activation imported revision 1 while it was in the future. The workflow had one required review gate. The timer was stopped across the old due time. While it was inactive, the same UID was rescheduled to a future time using sequence 2. Recreating the same named transient timer exercised persistent catch-up; the service imported revision 2 and a later activation replayed it.

After reopening the journal, the occurrence projected as revision 2 at the revised future timestamp. The same required gate remained present and unresolved; there were zero notifications, attempts, effects, or decisions. The service used a deliberately unbound loopback port (`127.0.0.1:1`), and no send was expected or observed. The test verifies a stale due time from the superseded revision did not produce a notification during timer recovery.

Artifacts include both ICS snapshots, the route file, canonical journal, systemd output, summary and checksums. Temporary project and units were stopped/removed; no existing service was restarted or reexecuted.

This is synthetic local ICS evidence. It does not prove provider-backed reschedule delivery, user-manager or host restart, or named-human receipt/response. Stage 4 remains open.
