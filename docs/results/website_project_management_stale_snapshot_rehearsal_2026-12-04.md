# Stale project snapshot browser rehearsal

Date: 2026-12-04. Firefox 153 headless opened the Projects view against a
disposable repository and outcomes journal. The rehearsal injected one
concurrent writer after the intent list was read and before the remaining
project projection completed.

## Result

The concurrent append advanced the journal cursor from 2 to 3 while the
project view was being built. The API returned `stale_snapshot: true`, kept
the intent row pinned to cursor 2, and reported the journal head at cursor 3.
The browser rendered: “This project snapshot changed while it was being read.
Refresh before making a decision.”

The data was disposable. The only journal mutation was the intentional
concurrent append; browser reads performed no additional writes.

## Limits

This verifies the race signal from the canonical projection through the
browser warning. It does not exercise sustained concurrent writers or
representative project histories.
