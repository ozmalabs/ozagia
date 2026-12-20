# Local watcher and round ownership

The Linux watcher passes its existing exclusive `event.lock` file description
to one round process. The round immediately sets close-on-exec, verifies the
regular file's identity and checks the kernel's `fdinfo` for a whole-file
exclusive flock. It also checks the parent PID. No lock conversion or second
acquisition is involved. The heavy-job lock remains separate.

If the watcher dies, the round retains exclusion until its descriptor closes.
The next owner check refuses admission. Work already running may finish.
Generated work checks before allocation, before reservation and immediately
before callback entry. A loss after reservation records a blocked result.
Reconcile an interrupted selection or reservation before further execution.

`tests/test_round_owner.py` kills a private watcher process, confirms that
a rival cannot acquire the lock, checks refusal by the orphan and confirms
that a new owner can acquire only after release. Other cases exercise wrong
descriptors, shared and unlocked files, replacement, and lost ownership at
each generated work boundary. This assumes trusted local storage and Linux
procfs. It grants no task claims or writes. Distributed leases, revocation
of already running effects and live authority remain separate requirements.
