# Offline G07 consumer evidence intake

The scheduler reads two external inputs in the round state directory. Publish
each by atomic rename, as a regular UTF-8 JSON file of at most 65536 bytes.
Never derive expectations from observations. Keep owner identity and artifact
provenance review separate. Neither file establishes who supplied it.

* `g07-expectations.json`: exactly `snapshot` (current portfolio digest) and
  `expected` (one binding each for `studio`, `ozagia`, `ozmaos`, `controller`).
  Fields: `consumer`, `consumer_revision`, `sdk_revision`, `owner`,
  `owner_revision`, `operation`, `direction`, `scope`, `target`,
  `artifact_digest` (lowercase SHA-256), `expires_at_ms`, `max_age_ms`.
* `g07-observations.json`: exactly `format` equal to
  `org.ozma.sdk-consumer-observations/1` and `observations`, an array of
  zero to four owner-supplied rows. Each row has the binding fields plus
  `observed_at_ms` and `status` (`observed` or `skipped`). Times are exact
  integer milliseconds. Future observations require review.

`decision-queue.json` → `consumer_intake` reports the file digests, absent
inputs, invalid input or a comparison awaiting review. The pinned SDK checker
runs offline as a heavy job after the G07 proposal and verification. The host
independently checks field agreement and freshness. Maximum age equality is
valid; expiry equality is stale. A changed digest or freshness boundary
requires reassessment. Repeated unchanged inputs reuse the durable result.

Tests use isolated fixtures with `G07_CHECKOUT` pointing to SDK `05ebf951`.
No fixture belongs in the operating input directory. Matches do not verify
the artifact bytes, authenticate owners, remove missing-evidence holds,
approve G07, or activate G09. Studio remains design-only.
