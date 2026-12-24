# Native decision inspection · Linux spike, 24 December 2026

The host uses the SDK's Qt renderer in the calling Python process. It is a read-only prototype. N0/N1 have partial evidence; U4 remains closed.

## Reproduce from Ozagia

Requires a trusted sibling `../ozma-sdk-coherence` containing the candidate commit, Linux, Git, tar, Cargo/Rust, g++ (C++17), pkg-config, Qt5Widgets and Qt5Test development files. For headless tests install Xvfb and xauth. Cargo may fetch locked dependencies. Use a trusted desktop environment and library directory.

```sh
bash scripts/native_host_build.sh
OZAGIA_NATIVE_TEST=1 xvfb-run -a .venv/bin/python -m pytest -q tests/test_native_host.py
xvfb-run -a .venv/bin/python -m ozagia.native_host render --stdin <<'JSON'
{"title":"Needs you","rows":[{"id":"B","label":"Gate B","detail":"Evidence"}]}
JSON
.venv/bin/python -m ozagia.native_host view --stdin <<'JSON'
{"title":"Needs you","rows":[{"id":"A","label":"Gate A","detail":"Evidence A"},{"id":"B","label":"Gate B","detail":"Evidence B"}]}
JSON
```

`render` paints and grabs the Qt window, prints the frame revision, generation, surface and focused ID, then exits. Only the exact `render` action with **both** `OZAGIA_NATIVE_TEST=1` and `OZAGIA_NATIVE_TEST_PNG=/path/to/output.png` saves a screenshot. Use synthetic data and a trusted path; an existing file is overwritten. A save failure fails the render. `view` waits for input. Tab and Shift+Tab move focus; Space or Enter activates a button. Escape invokes Back when available, otherwise Close. Ctrl+F selects the current query in an enabled search field; Enter submits it. JSON input requires `--stdin`. Pass only authorized, display-safe projections. Without an open callback, opening a row displays plain text detail. Reverse queue order changes only the in-memory order; Back restores the selected ID.

```python
from ozagia.native_host import run
run(workspace.current, on_open=workspace.open, on_back=workspace.back, on_search=workspace.search)
```

`run(view: dict, on_open=None, on_back=None, on_search=None, *, on_submit=None)` blocks on the main thread until closed; requires its own QApplication. `on_open(row_id)`, `on_back()`, `on_search(query)` and `on_submit(value)` synchronously return fresh projections. The caller owns filtering, history, access checks, refresh and stale handle rejection. Missing or outdated libraries or missing display raise `RuntimeError`; a broken Qt platform plugin can abort the process. Rebuild for `host_step_v4` to use timeline monitoring. The v3 entry point remains available. No callbacks are accepted from stdin.

Explicitly watched local Code timelines, notification lists and session histories use a Qt timer. The host ticks every two seconds, except for Code timelines on rebuilt hosts with `host_step_v5`, which tick every 250 ms. The optional v5 entry point preserves the v4 and v3 ABI. [Recording refresh](native-timeline-worker.md) starts a background read and collects it on a later tick. Inbox and session checks still run on the UI thread, where slow storage or services can delay input. An unchanged observation leaves the existing widgets and interaction revision intact. A changed projection goes through SDK admission, replaces the old handles and restores focus where the prior row still has a unique matching label and detail. Leaving the page destroys the timer. In the terminal, `r` requests one tick while watching; there is no background terminal redraw.

```python
def draft(value):
    return {"title": "Draft", "rows": [], "input": {"label": "Note", "value": value}}

run(draft(""), on_submit=draft)
```

### Projection fields

| Field | Meaning |
|---|---|
| `title: str`, `rows: list[dict]` | Required. An empty list displays “No items” unless an input form is active. |
| Row `id: str`, `label: str`, `detail: str` | Required; unique IDs. Detail may be empty. |
| `focus: str` | Optional row ID. Fallback is the first row; with no rows, input takes priority over search. |
| `layout: str` | Optional `list` (default), `board`, `code`, `diff` or `graph`. Other values are rejected. |
| Row `level: int` | In `graph`, marks a node. Distinct integer levels form columns in ascending order. Rows without a level remain ordinary controls. |
| Row `links: list[str]` | Optional outgoing row IDs in `graph`. Repeated references collapse. Only nodes on this page participate. References outside the diagram are flagged without displaying their IDs. |
| Row `group: str` | Optional on boards. First appearance determines column order per page; rows retain input order within each column. Missing or blank groups use “Ungrouped”. Columns stack at compact widths. |
| `show_details: bool` | `true` shows inline details. Code and diff always show details. With `on_open`, single-row and rehearsal views also show details. |
| `rehearsal: bool` | `true` labels temporary data. This flag grants no permissions. |
| `search: str` | Optional current single-line query, including `""`. Together with `on_search`, enables an SDK `text-input`. Without a callback the query is display-only. Omit the field on views without search. Clearing and submitting sends `""`. |
| `input: {label: str, value: str}` | Optional single-line field enabled by `on_submit`. Omitted when the callback is absent. Ctrl+I selects the current value. Enter submits the exact text, including whitespace or `""`. Search can coexist independently. |

Editable search and input values travel separately to the mounted Qt fields. SDK labels contain only “Search” and the supplied field label. Changes to these values alone leave the inventory revision unchanged. SDK proposals carry submitted text for exact validation. The host does not log values. The controls are ordinary visible text, available to desktop accessibility clients and in opt-in screenshots. Avoid secrets. Each fresh projection replaces both values; unsubmitted edits are discarded on navigation or submission of another field.

Text is limited to 1,024 Unicode characters (button text after escaping ampersands), except detail at 65,536. NUL is rejected. Titles, IDs and labels must be nonblank. Up to 12 rows appear per page, reduced for large inline details to stay within 256 SDK nodes. Detail labels split at 1,024 characters are reassembled before presentation. Qt uses a keyboard-focusable, read-only plain text control for long prose and code/diff. Source preserves indentation and scrolls horizontally; unified diff lines beginning `+`, `-` and `@@` retain those markers and receive distinct colors. The host never executes displayed source.

Graph geometry and directed arrows are painted by Qt from page-local ordinals in the revision-checked SDK inventory. The diagram is scrollable; long captions are abbreviated there. The full SDK row buttons below it retain their identities, Tab order and labels, with numbered links in visible text and accessible descriptions. Clicking a node activates its existing SDK button. The text rows remain usable without the graph; pages without levels display the list alone. Dense edges may overlap. There is no graph traversal, inference or automatic discovery of additional content in the host.

Private `_run` accepts the same arguments plus keyword-only `keys=iter([...])`. `search:<text>` sends Ctrl+F, Backspace, text and Enter; `search:` clears. Printable ASCII uses QtTest keystrokes; Unicode uses a Qt input-method commit. Other actions: `space`, `tab-space`, `backtab-space`, `enter`, `escape`, `render`, `""` (wait for real input). `render-board` and `render-source` are fixture-specific geometry and editor probes. `graph-click` checks for painted connector pixels and sends a Qt mouse click to the second node. `_rows(view)`, `_frame(title, rows, selected, focus, back, page, ...)` and `_Host.resolve(nodes, bindings, generation)` retain their previous return shapes.

## SDK and evidence

* Private `submit:<text>` uses Ctrl+I, Backspace, replacement text and Return. `backtab-enter` tests Shift+Tab followed by Return. `render-accessibility` walks Qt's mounted `QAccessibleInterface` hierarchy and returns visible label, button and text nodes in child order, including names, descriptions, focus, focusability, enabled and read-only states. It never requests editable values. This checks Qt semantics locally; AT-SPI transport and spoken output remain untested.
* Linux/Xvfb input follow-up: 35 focused tests passed. Tests cover independent search and input dispatch, clearing, Unicode, preserved whitespace, unavailable controls, keyboard exit, accessible field and board reading order, graph links and read-only source descriptions. The tree exposed duplicate button captions and static labels reporting focusability. Row captions now paint directly on the SDK button and static labels use `NoFocus`. A synthetic 980×680 board showed three columns, twelve two-line rows, both fields and Close without scrolling.

* Inspected `fb2e773` against `00f7f426a5f4f604c73494000abb641896a26715`. The InterfaceIntent draft-1 schema and Rust `interface_intent.rs` are unchanged. The candidate adds the Rust widget importer, native GTK/Qt bindings, admissibility work and delivery workspace schemas. Its `spec/prose/ozagia-workspace.md` describes authenticated browser delivery, a separate path.
* The script archives the exact candidate to temporary storage, uses `rust/Cargo.lock` and `rust/ozma-interaction/Cargo.lock` with `--locked`, and builds debug artifacts under `~/.cache/ozagia/native-<full commit>` (override `OZAGIA_NATIVE_DIR` at build and runtime). No SDK checkout or product pins changed. SDK MIT, copyright 2026 Ozma Labs Pty Ltd; preserve the notice and permission text (installed as `SDK-LICENSE`). Qt and transitive dependency redistribution obligations need packaging review. No packaged distribution tested.
* Tested Python 3.14.8, rustc 1.100.1, `ozma-interaction` and `ozma-widget-intent` 0.1.0, Qt 5.15.13 on Linux/Xvfb. Earlier checks covered list and detail resolver inputs with jsonschema against `interface-intent-draft-1` and `interface-host-snapshot-v1` from the archive.
* Follow-up: 17 focused tests passed including seven opt-in cases. QtTest covers grouped keyboard traversal, reflow at 390 pixels, Enter/Escape, read-only fixed-width code and diff over a chunk boundary, query replacement, Unicode, clearing and empty results. A separate X11 XTest Tab/Return check opened a row in a live Xvfb window after resizing from 980 to 390 pixels. SDK `submit` proposals are checked for application, revision, target, binding and exact value before invoking the search callback.
* `ozma_widget_compile` and `ozma_widget_bind` generate Application/1 and InterfaceIntent/1 records for local buttons. A companion copy adds a same-surface group. A short-lived Rust helper runs `resolve_candidates` per frame with one Qt candidate and no writer bindings. The host requires admission and exact subject coverage before `ozmaQtRender` validates and mounts the original inventory. Qt dispatch returns an activation; `ozma_widget_propose` checks revision and binding before Python routes the local operation. The revision identifies the inventory, **not** domain state. The host declares Qt capabilities; it does not independently attest device availability or permissions.
* QtTest trace: Space A → Space Back → Tab/Space B → Shift+Tab/Space Reverse → Space Back → paint. Actual Qt focus B, frame 6, same revision as fresh BA. Callback trace: open B → Back → freshly ordered CBA focused B. Expired proposal rejected. Also exercised the demo workspace callbacks through home → section → detail → Back under Xvfb. No domain writer or model client is connected by the host.

* Graph extension: 22 focused tests passed. The graph fixture includes an ordinary control, negative and zero levels, a cycle, a self-link and an unavailable target. QtTest verified actual connector pixels and pointer selection of the same row as Tab/Space, revision changes, list fallback and opt-in PNG capture. Combined host, workspace and code tests under Xvfb: 49 passed; one local Pyright case skipped.

## Gaps

This is a widget-import bridge with a host-authored same-surface constraint and Python navigation. Direct arbitrary intent synthesis to Widget IR, a separately serialized Interaction IR reducer, owner receipts, automatic revocation, concurrent refresh, and independent terminal/browser trace parity remain open. SDK import marks bound controls as editing tasks even for local navigation. A single Qt candidate exercises admission only. GTK4 development metadata was unavailable. Qt supplies board geometry and plain text presentation over SDK groups and labels. No drag-and-drop, side-by-side review, anchored comments, graph, virtual tree or grid interaction is qualified. Long labels may require scrolling. No exact scroll restoration, real keyboard hardware, screen-reader, theme parity, release packaging, latency, large-scale or user comparison qualification. Role fixtures and access filtering belong upstream; the generic host cannot redact projection contents or sandbox Python callbacks.
