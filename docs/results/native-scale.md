# Native scale probes · 2026-12-24

Linux x86_64, Python 3.14.8, Ozagia product code at `37af12477b4b8d0bc77bee202db936c156e3ce4e`.
Each row covers 100 sequential operations in its own fresh Python process.

| Synthetic input | First operation (ms) | p95 (ms) | Peak through setup (KiB) | Peak through run (KiB) |
| --- | ---: | ---: | ---: | ---: |
| 10,000 project items | 3.615 | 2.990 | 27,840 | 28,716 |
| 100,000 graph edges | 26.031 | 35.719 | 47,040 | 55,628 |
| 1,000 changed files | 4.297 | 4.175 | 28,980 | 28,980 |

## Timed work and bounds

- **Projects:** `Workspace.browse` on prebuilt board rows, `search` for the final item, then `home`. Checks 96 visible items plus Next page and the unique search result. Identity validation and filtering scan the input. This excludes owner data loading and project row construction.
- **Graph:** `native_code._walk` rebuilds adjacency across all edges (10,000 symbols with ten outgoing edges each) and projects dependencies from the first symbol. Checks the root, limited flag, 100 tree nodes and 99–200 links. The budget bounds traversal output; adjacency still scales with input. No indexing or event feed.
- **Changes:** `Browser.compare` reads the first 30 ordered text diffs from two generations of a temporary Pack. Checks both changed lines per file. Each file changes from `first` to `second`, so payloads are tiny and repeated. A separate untimed check reads the final ten at offset 990. Paging bounds preview work; underlying diff enumeration costs are included.

Wall time includes result checks, with no discarded warmups. [Ordered samples](native-scale.json) use `perf_counter_ns` rounded to microseconds; p95 is the 95th smallest. Linux `ru_maxrss` records process high-water marks including interpreter, imports and fixtures, before timing and after 100 calls. Equal peaks can mask temporary allocations. Other platforms report null for memory.

The first call follows fixture setup and may benefit from cached data. These timings exclude application startup, host rendering and worker delivery. Cold start, input feedback, first visible page and queue lag remain unmeasured; this run cannot qualify those targets.

## Reproduce

From the checkout with its development environment and Pack dependency installed:

```sh
TMPDIR=/tmp/opencode .venv/bin/python scripts/native_scale.py > /tmp/opencode/native-scale.json
TMPDIR=/tmp/opencode .venv/bin/python -m pytest -q tests/test_native_scale.py
```

Each subprocess has a 180-second timeout. The report includes only runtime versions, platform, counts, timings and memory. Machine load and filesystem caches were uncontrolled.
