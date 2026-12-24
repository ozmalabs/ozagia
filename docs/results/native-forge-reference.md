# N8 · Local pull request review comparison · 2026-12-24

**Passed the scripted comparison.** Both systems opened a review, returned the
inline comment to the author and recorded Bea's approval. After Cy requested
changes, Gitea kept PR #1 open; the native lab rejected `change-1`. Neither
changed the base. This covers API behavior for one scenario. N8 human review,
accessibility and release sign-off remain open.

## Observations

Ada proposed **Add apple**: append `apple\n` to `# Orchard\n` in `README.md`.
Bea and Cy had write access to the private Gitea repository. The lab used its
default two-reviewer quorum, `task:7` and `session:3`. The lab also seeds an
unchanged `fruit.json`; only the README was changed in either run.

| Step | Gitea REST v1 | `ozagia.native_changes_lab.disposable()` |
| --- | --- | --- |
| Open | `POST /pulls` → 201, #1 `open`, `apple` → `main`, head matched edit commit | `propose` → point; Bea's `inbox` returned `change-1`, `open` |
| Bea comments “Capitalize Apple” | `POST /pulls/1/reviews` (`COMMENT`) → 200. Ada's `GET /pulls/1/reviews/1/comments` → 200, one comment on head, `README.md` position 2, hunk `+apple` | `comment` on `file:README.md` offsets `[10,15)`; Ada's `threads` returned thread 1, quote `apple`, Bea's message, proposal point and revision, unresolved and current |
| Bea approves | `APPROVED` → 200 on the same commit without a CI result | `review(approve=True)` raised `ValueError: missing current check`; after synthetic `check(passed=True)`, `open`, votes `['bea']` |
| Cy requests changes | `REQUEST_CHANGES` → 200. Ada's `GET /pulls/1/reviews` → 200: `bea COMMENT`, `bea APPROVED`, `cy REQUEST_CHANGES` in order | `review(approve=False)` at the updated point → `rejected`, votes still `['bea']` |
| Base check | `GET /pulls/1` → 200, `open`, `merged=false`; `GET /branches/main` → 200, original commit | Source package byte-for-byte unchanged |

Routes above are relative to `/api/v1/repos/ada/orchard`. Both decisions used
`POST /pulls/1/reviews`. An exploratory run with `APPROVE` returned 200 but
omitted the approval from the review list. The passing run used Gitea's
[versioned review states](https://github.com/go-gitea/gitea/blob/v1.25.4/modules/structs/pull_review.go)
and checked the returned states and history. See also the
[Gitea API documentation](https://docs.gitea.com/1.25/development/api-usage)
and the server's `/swagger.v1.json`.

**Limits:** The Gitea run used default branch policy, with no protected branch
or CI configured. It tests recording decisions, not merge eligibility under
equivalent rules. The lab models a negative vote as rejection; its `propose`
requires a replacement referencing the rejected point. No follow-up edit,
merge, restart, concurrent reviewer, notification or GUI was tested. The lab
uses a single process, synthetic checks and in-memory discussion state.

## Reproduce from the ozagia checkout

Linux amd64, Python 3.14.8, editable ozagia 0.1.5.dev0, Git 2.43.0, official
Gitea 1.25.4 (Go 1.25.6, SQLite). The binary matched the vendor's
[published SHA-256](https://dl.gitea.com/gitea/1.25.4/gitea-1.25.4-linux-amd64.sha256)
over HTTPS. No separate signature verification was performed.

```sh
set -eu
d=$(mktemp -d)
trap 'rm -rf "$d"' EXIT
curl -fsSL https://dl.gitea.com/gitea/1.25.4/gitea-1.25.4-linux-amd64 -o "$d/gitea"
echo "a3031853e67c53714728ef705642c9046a11fb0ea356aff592e23efe6114607d  $d/gitea" | sha256sum -c -
chmod 700 "$d/gitea"
TMPDIR="$d" .venv/bin/python scripts/native_forge_reference.py "$d/gitea"
```

The runner rechecks the digest before execution, creates temporary homes,
SQLite data and random synthetic account passwords, and connects directly to
`127.0.0.1` on an ephemeral port. SSH, registration, Actions and external
avatars are disabled. Only binary acquisition needs external access. The
runner shuts down the server and removes its temporary state on exit.
