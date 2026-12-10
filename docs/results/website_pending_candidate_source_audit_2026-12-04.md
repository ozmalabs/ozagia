# Website pending task candidate source audit

Date: 2026-12-04  
Repository: `/applications/data/projects/ozmadev/website`  
Observed HEAD: `b52af6bf6abeb850f6b62a700c6b4dd18562b1a3`

This read-only static review compares five pending website candidates with
the current registered website checkout. It does not run the site's build,
deploy script, Wrangler, tests, or network requests. It does not change the
owner-local migration candidates. Reviewer decisions and Ozagia intent
mappings remain unset; legacy task state is reference-only.

| Task | Current source evidence | Migration review status |
| --- | --- | --- |
| 267 — exclude drafts from blog outputs and served assets | `build-blog.js` currently loads every Markdown post with valid title/date and writes the index and RSS. It has no `DRAFT-` filename or `draft: true` filter. `.assetsignore` has no draft-post or `*.linkedin.txt` rule. | Open and safety-relevant: draft posts are included in generated feeds, and the requested source exclusions are absent. Do not publish or run deployment as part of this audit. |
| 268 — README routes and deploy-safety note | `README.md` currently has a route table for `/`, `/papers/`, `/blog/`, `/product/`, and `/api/subscribe`, and explains that push to the default branch triggers deployment. | Static signal suggests the requested documentation shape is present. Compare against the original reviewed baseline before deciding `already covered`; no edits were made. |
| 303 — publish/release guide | `RELEASING.md` is absent. `README.md` describes the site deploy flow but not the requested paired site/paper publish checklists and rollback record in a dedicated guide. | Open at the requested path and scope. Confirm current release ownership before writing or migrating it. |
| 304 — read-only pre-publish checker | `tools/check-site.js` is absent. The blog builder writes `blog/posts.json` and `blog/rss.xml`; no checker was executed. | Open at the requested path. The expected draft, generated-index and paper-file checks remain unverified and should be reviewed before any deploy. |
| 305 — exclude local and LinkedIn files from public assets | `.assetsignore` excludes `.dev.vars` but contains no `.env`, `.wrangler`, or `*.linkedin.txt` entries. | Open: requested public-asset exclusions are absent in the current asset ignore file. |

The reviewed paths had no worktree changes at the observed HEAD. Findings are
static and do not prove Cloudflare's deployed asset set. In particular, the
presence of draft Markdown and the missing `.assetsignore` patterns call for
operator review before a website publish. The legacy candidate set remains
review-only; no candidate is imported or linked automatically.

## Next review actions

1. Have the website owner confirm whether task 267's draft rules still match
   the current publishing model, then verify generated assets and feeds in a
   disposable build before publication.
2. Review the current site and paper release steps and rollback expectations
   with the owner before writing the requested guide.
3. Define the exact checks and expected failure cases for a read-only
   pre-publish checker; do not run `deploy.sh`, Wrangler, or `git push` during
   that work.
4. Review `.assetsignore` against local secrets/configuration and all
   non-public source files before any publish.
