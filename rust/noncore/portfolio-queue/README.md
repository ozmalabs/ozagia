# Portfolio queue projection

Read-only Rust candidate projection over the authorized JSON output of
`ozagia portfolio graph`:

```sh
cargo test --locked --offline
cargo run --locked --offline -- < authorized-portfolio.json
```

The report binds to `snapshot_digest`, sorts member/task identifiers for
stable output, and preserves B1 readiness without upgrades. Qualified rows
must use nonempty plan and local task components without the `:` delimiter
used by the qualified task ID; violations are ambiguous, never candidate or
verified rows. Explicit `active`, `claimed`, `in progress`, `running`,
`started`, and `implemented` task statuses (including annotations separated
by punctuation or whitespace) are projected to `unknown`, not offered as
unclaimed candidates; an implementation label is not a passed,
revision-pinned verification receipt. `candidates` are nonterminal tasks with
no known blockers; `done`, `complete`, `completed`, `cancelled`, `canceled`, `failed`, `rejected`, `abandoned`, `skipped`, and `superseded` statuses with token-boundary annotations are terminal and not candidates even when readiness contradicts the status. Strings that merely start with those words (such as `doneish`) are ambiguous, not interpreted as completion or failure evidence. Only `done`, `complete`, or `completed` with token-boundary annotations and passed CI may be `verified_done`; a cancelled, failed, rejected, abandoned, skipped, or superseded row claiming verified completion is ambiguous. Their original readiness may remain
`unknown` when current CI is absent. Stale CI remains `unknown` and never enters
`candidates`. `blocked`, `unknown`, and `verified_done`
remain separate. Duplicate qualified task IDs and contradictory status/readiness/blocker facts
appear only under `ambiguous` and are excluded from every queue category. For qualified tasks, declared `needs` entries must be represented exactly by same-plan dependency edges whose state is empty, `declared`, or `resolved`; `unresolved` edges do not establish a prerequisite, and any other dependency-edge state makes the source task ambiguous, while each `unknown_dependencies` entry must also occur in `needs`; contradictory snapshots are ambiguous and never candidates. The declared blocker IDs must exactly equal resolved prerequisites that are not uniquely present with a `done*`/`complete*` status, passed CI, and current source revision, plus every unresolved dependency; duplicate or omitted blocker IDs are ambiguous. A qualified row claiming `blocked` with no derived blocker is also contradictory and ambiguous. A candidate or verified-done task must also have every resolved prerequisite uniquely present with a `done*`/`complete*` status, passed CI, and current source revision; otherwise the dependent is ambiguous and cannot be admitted from that snapshot. A missing CI object or state defaults to `unknown`. CI state is restricted to the portfolio producer's `unknown`, `stale`, `passed`, and `failed` vocabulary; unsupported values are ambiguous, never treated as a successful candidate observation. Both `stale` and `failed` CI exclude nonblocked work from candidates; stale rows are projected as `unknown`.

This is a queue view, not B3 admission: it makes no claim, quota reservation,
fence, journal write, dispatch, or readiness grant. See the separate
[admission proposal](../portfolio-admission/README.md) and
[offline B2/B3 journal contract](../project-task-journal/README.md).
Neither gives this projection durable claim or dispatch authority.
