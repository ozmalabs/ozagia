# N6 · Read-only code navigation

`ozagia.native_code.demo_view()` returns the shell's `title` and `rows` (`id`, `label`,
`detail`). The rows come from two in-memory Python files parsed by Ozagia's tag
extractor and resolved by `core.symbol_graph.build_symbol_graph`. The failure is
a supplied fixture observation. Opening the example runs neither target code nor a worker.

## Interactive controllers

`demo_controller(stack)` starts on the impact graph. The stack is accepted for host
compatibility; the demo allocates no external resources. Each `view()` returns a
title and selectable rows with `id`, `label`, and `detail`. Pass a current row ID to
`open(id)`. Handles expire when the projection changes. `back()` restores the
previous page and its selection (`focus`), or returns `None` at the root. Code and
diff pages set `layout`; `show_details` requests inline previews.

```python
from contextlib import ExitStack
from ozagia.native_code import demo_controller

with ExitStack() as stack:
    ui = demo_controller(stack)
    for row in ui.view()['rows'][:2]:
        print(row['label'])
    ui.open(ui.view()['rows'][1]['id'])  # test_price
    edge = next(r for r in ui.view()['rows'] if r['label'] == 'Edge evidence')
    print(ui.open(edge['id'])['rows'][0]['detail'])  # assert price() == 3
```

The tree displays shortest paths, with one selectable row per symbol:

```text
● calc.py::price
└─ tests/test_calc.py::test_price
```

* Select the root → **Diff** → **File symbols** → `calc.py::price` → **Impact**.
  **Worker timeline** shows the observed failure. Back on the graph, select the
  test → **Edge evidence** for the candidate line. Back five times restores the
  same diff. The graph's own **Edge evidence** lists all traversed directed edges,
  including cycles, resolution, confidence and counts. Page through repeated sites.
* Select a symbol for its definition, source, file symbols or a new traversal.
  Added and context rows in a diff open the corresponding selected source page
  with the line focused. Removed rows and headers lead to file symbols. A source
  line starting a definition opens that symbol; other lines lead to file symbols.
  **Source context** on a candidate reference focuses its line. **Confidence ≥ 0.9**
  filters edges. **Save view** stores direction, filter, root, limits and page
  for this controller only (32 entries).
* Controller pages contain up to 40 content rows plus controls. Previous/next
  replace the current page without consuming back history. Traversals use depth
  three (one for direct references), 50 nodes and 100 edges initially. On limited
  traversals **Expand graph** starts again at the root with 250, then 1,000 nodes,
  twice as many edges and depth eight (direct references stay one hop). Reroot
  for further exploration. The graph widget receives only links within the current
  page; **Edge evidence** pages through all traversed links, including cross-page
  ones. Labels and details truncate with `…` at 512 and 8,192
  characters respectively. The lower-level API below retains full source lines.

`local_controller(paths, symbol=None, direction='impact', *, baseline=None, recording=None)` takes an iterable of
explicit relative filenames under the current directory. It starts with symbols,
or resolves a full `file::qualname`, dotted qualname or bare name. Multiple matches
offer a choice; zero matches still allow file browsing. Example from this checkout:

```python
from ozagia.native_code import local_controller
ui = local_controller(['src/ozagia/native_code.py'], '_walk', 'callers')
print(ui.view()['title'])
```

The local reader requires POSIX descriptor-relative opens and `O_NOFOLLOW` at
every component. It rejects absolute paths, traversal, symlinks, nonregular files,
NUL bytes, invalid UTF-8 and files over 128 KiB. It accepts 1–512 inputs. It
captures text once without project discovery, target imports, cache refresh or
writes. Recreate the controller or use **Reload selected files** in the workspace
to see source edits. No baseline or worker data is
inferred from local files. Use these disposable controllers only for inputs
authorized for the session; use the owner API for revocable grants.

### Search symbols

Choose **Search symbols** on the demo impact graph or the local **Symbols**
list. Enter `price` (terminal: `>price`) to find both `calc.py::price` and
`tests/test_calc.py::test_price` in the demo. The controller's `submit(text)`
matches a case-insensitive literal substring of `file::qualname` across the
captured index, including results beyond the current browse page. Go through
**Files** → a path → **Search symbols** to limit results to that file. The
title shows the scope and match count. No baseline, disk or worker data is searched.

Each submission trims surrounding whitespace and starts at page one. The input
accepts one line up to 1,024 characters. Empty input or **Clear search** lists
all symbols in scope. Select a match to open its graph. **Back** restores the
query, result page and selected row; another **Back** focuses **Search symbols**
on the original page. The separate `/filter` on browse lists filters displayed
labels within the controller page.

### Comparing local files and inspecting worker samples

```python
from pathlib import Path
from ozagia.native_code import local_controller

ui = local_controller(['calc.py', 'tests/test_calc.py'], 'price',
                      baseline=Path('previous'), recording=Path('project.json'))
```

Both keyword arguments are optional. `previous/calc.py` and
`previous/tests/test_calc.py` must both exist in this example. The same relative
path, regular-file and symlink checks apply to both inputs. A missing, unsafe or
invalid input aborts the entire open. **Changed files** lists selected paths
whose bytes differ. Comparison uses unified text diffs (2,000 lines per side);
the symbol graph always uses the selected version. There is no rename, deletion,
repository discovery or baseline graph inference.

**Worker timeline** accepts a trusted single-project export from [Operations](../../web/README.md#worker-activity-and-reusable-graph-programs)
(**Save project recording** v1 or **Save delta capture** JSONL, `ozagia.projects`,
`current-work`, `project:ID`) or a [local publisher](studio-feed.md) snapshot or
complete-snapshot `.history` (`ozagia.local`, `project:ID`, `linked-current-work`).
The reader checks the entire offline document before exposing any rows. Limits:
10 MiB, 10,000 frames, 500,000 expanded nodes plus edges. It requires fixed
aperture metadata, nondecreasing sample times, increasing revisions, matching
delta bases, complete assignment paths and matching project groups. It rejects
stale flags, known omissions, mixed generations, duplicate identities, ambiguous
assignments, dangling links and unsupported feeds. Unknown omission counts are
allowed. This subset excludes repeated revisions, raw journals and `ozagia.events`.

Each row represents one visible assignment in one sample; selecting it shows the
worker → attempt and intent → work → attempt links, revision and attempt sequence.
Worker, work and attempt states are distinct. Repeated samples can show the same
assignment. Browser identifiers are hashed locally; publisher IDs are already
pseudonymous. Free-form labels and details stay out of the projection. Neither
export identifies source symbols or proves causation, so the timeline is project
context only. A sampled revision can skip mutations. The caller must authorize
retention and pair the files and capture with the intended project. The reader
cannot authenticate an export, check current registration, infer a code revision,
revoke a downloaded copy, operate a worker or refresh a live feed.

### Refreshing a selected recording

With `--source calc.py --recording project.json`, **Worker timeline** opens the
cached observations. Choose **Refresh worker timeline** beside it to reread only
`project.json` and open the resulting timeline. Back returns to the refresh action.
Browsing, paging and Back never poll the file. Source, baseline, graph, saved views
and navigation stay pinned. The title reports the result, last accepted revision
and total observed assignments across frames, including zero for an empty graph.

Refresh repeats the bounded regular-file checks in the original working directory
and validates the whole export. Project, source and generation must match. The
latest revision cannot move backwards. Overlapping revisions must match previously
accepted graphs (including node and edge order); new revisions must be consecutive
from the last accepted one. An accepted document replaces the timeline, so use a
history export to retain earlier observations. A failed refresh marks the previous
samples **cached**, exposes no replacement rows and allows retry. For a gap, supply
the missing frames and retry. To intentionally start over with a sampled jump or
new generation, verify the project pairing and use **Reload selected files** at the
workspace root. That separate action reloads all inputs and resets navigation and
saved views. Revision continuity cannot establish that every mutation was sampled.

**Watch worker timeline** enables automatic checks for this selection. The native
host calls `tick()` every 250 ms (two seconds with v4) while the timeline reports `watching=True`.
Opening assignment evidence or leaving the timeline pauses checks; returning
resumes them. **Stop watching** disables checks. Toggling adds no Back entry.
No thread runs in the controller. An idle tick checks file identity, size and
timestamps and returns `None` without reading the recording or replacing row
handles. A change triggers at most one bounded read and the same validation as
manual refresh. A changed timeline or refusal status returns an updated page.
Use manual refresh to force a read on filesystems with coarse timestamps.

## Lower-level example

From the Ozagia checkout, run `.venv/bin/python` and try:

```python
from ozagia.native_code import View, demo_workspace

nav = demo_workspace()
diff = nav.open(View("head", "diff", "calc.py", base="base", focus="calc.py:5", scroll=4))
impact = nav.open(View("head", "graph", "calc.py::price"))
nav.save("price impact")
print(impact["timeline"], impact["tree"])
edge = impact["links"][0]
print(nav.open(View("head", "reference", edge["source"], target=edge["target"]))["rows"])
nav.back()
assert nav.back() == diff
assert nav.restore("price impact") == impact
```

`price` changes from 3 to 4. The impact path reaches `test_price`; the candidate
reference at `tests/test_calc.py:4` still expects 3. The UI can report that the
worker observed failure. A static reference alone cannot establish the cause.

## Host contract

Create one `Navigator(owner)` per principal and project. `owner(revision)` must
check current grants and immutable revision identity every time and return `None`
or raise `PermissionError` on denial. Return a `Snapshot` with **only authorized**
logical paths and their existing `core.repo_map` cache `files` entries (`tags`,
`sha256`), a bounded `read(path)` callback pinned to that revision, and a `partial`
flag for incomplete coverage. Supply the same UTF-8 text and newline normalization
as repo-map. Keep filesystem resolution, containment and access control in the
owner. A missing or mismatched text digest suppresses source and diff rows.
Graph labels refer to the pinned index; source verification happens on open.
`index_texts(mapping)` is a small in-memory alternative for disposable inputs.
No index refresh, target writes or stored graph files are required.

Supply `events` as an already authorized, revision-scoped sequence of
`(cursor, symbol_id, worker_label, result)` and `cursor` as the preceding position
in that scoped stream. A gap or oversized batch clears observations and sets
`refresh_required`; fetch a fresh snapshot before displaying further events.
Call `refresh()` on access changes and replace all prior host projections, including
Studio selections and comparison baselines. Denial clears local history and saved
views. Discard the navigator on principal/project switch.

* `View(revision)` lists indexed paths; `page="symbols"` searches symbol IDs.
  Both accept a case-insensitive `query` and zero-based `offset`. Open `source`
  with a path, `definition` with a symbol ID, and `diff` with a path and `base`.
  Diff requires the file at both endpoints. Source and diff offsets count lines;
  `reference` offsets select distinct candidate lines for one directed edge.
* `graph` accepts `direction` of `callers`, `references`, `callees` (one hop),
  `impact` or `dependencies` (breadth first), and minimum `confidence`. These are
  syntactic references, including non-call uses. The resolver merges repeated
  references and omits self-links. Matching tags by scope and name can miss or
  overmatch aliases. Ambiguous candidates retain their confidence and count.
* `rows` and `tree` share Studio node IDs. The tree adds shortest paths, levels
  and parents. `links` retains directed cross-links and cycles for inspection.
  `studio` feeds the vendored `model.js` validator. `partial` signals incomplete
  indexing or unresolved tags; `limited` signals a traversal cutoff. Hosts must
  surface these flags and the observation notice alongside the projections.
* Bounds: 512 indexed files, 12,000 tags, 128 Ki characters per source, 2,000
  lines per diff endpoint, 100 rows per page, 100 events, depth 8, 100 graph nodes,
  twice the node budget in edges, 32 history entries and 32 in-memory saved views.

## Checks and remaining integration

`.venv/bin/python -m pytest -q tests/test_native_code*.py` — **37 passed**, including
the vendored Studio validator and both export encoders under Node, a disposable
registered OutcomeStore project and its actual publisher output, a 311-node graph,
diff-to-reference focus restoration, explicit recording refresh, refusal and retry
with pinned source and baseline. `.venv/bin/ruff check src/ozagia/native_code*.py
tests/test_native_code*.py` passed. Coverage includes scoped draft search, controller navigation, local
file restrictions, pagination, saved filters, focus, cycle and budget handling,
ambiguous and repeated references, stale reads, scope reduction, denial, a feed gap
and diff return. These checks exercise the Python projections. Native widget focus,
screen-reader behavior, Studio rendering, production authorization and live journal
binding still require host integration and qualification.
