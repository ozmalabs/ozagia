// ozAGIa TUI brand for OpenCode 2.3/2.4: renders the ozAGIa + ozma banner on
// the home screen, above the OpenCode logo when there is room, or as the
// single-line "[ + ozAGIa ]" label under the logo when there is not.
//
// OpenCode publishes no logo slot (`ctx.ui.slot` has home.footer and friends,
// nothing at the logo), so this takes the render tree directly: it walks
// `ctx.renderer.root` (the OpenTUI root renderable) to find the home logo,
// then injects text renderables -- the same class as the logo's own cells,
// borrowed from a live node -- absolutely positioned around it. One node per
// banner row (multi-line content in a single node is not supported). It
// re-anchors when the logo moves (terminal resize) and re-injects when the
// home screen is rebuilt.
//
// Banner variants, chosen by the free rows above the logo (the row immediately
// above the logo is left empty: OpenCode parks a stray `▄` accent cell there):
//   tall  (9 rows): ozma hex ring + gold "zma" + ozAGIa wordmark
//   short (6 rows): compact hex ring with "zma" inside + wordmark
//   min   (1 row):  "[ + ozAGIa ]" under the logo (the original label)
//
// Fails silent: every step is guarded; errors go to
// `.opencode/ozagia-brand.log` in the project directory and the base TUI is
// left untouched.
//
// API notes, verified empirically against the 2.3.0/2.4.5 binaries:
// - renderables expose getChildren()/getChildrenCount()/add(child)/
//   remove(child); children are not a plain `children` property.
// - the text renderable constructor is (rendererCtx, { id, content, ... });
// - PositionType is an integer enum: 2 is absolute (0 static, 1 relative,
//   3 fixed, verified by where a probe node lands).
// - setPosition takes an object ({ left, top, ... }); a position set before
//   the node is attached zeroes its layout.
// - ctx.theme.hue.green["200"] is the theme green (#7FD88F in the default
//   theme); the host quantizes it to the terminal's palette.
import { appendFileSync, mkdirSync } from "node:fs";
import path from "node:path";

const MIN_BRAND = "[ + ozAGIa ]";
const NODE_ID = "ozagia-brand";
const ABSOLUTE = 2; // OpenTUI PositionType enum, verified empirically on 2.3.0

// The banner art. Each row is { text, color }; color is "green" (the theme
// green) or "gold" (the ozma "zma" accent, #fcd34d-ish). The hex ring echoes
// website/logo.svg (emerald hexagonal ring, gold "zma"); the wordmark is the
// ozAGIa name in OpenCode's own block-glyph family.
const TALL = [
  { text: "    ▄▀▀▀▄    ", color: "green" },
  { text: "   █     █   ", color: "green" },
  { text: "  █       █  ", color: "green" },
  { text: "   █     █   ", color: "green" },
  { text: "    ▀▄▄▄▀    ", color: "green" },
  { text: "     zma     ", color: "gold" },
  { text: " █▀█ ▀▀█ █▀█ █▀▀ ▀█▀ █▀█", color: "green" },
  { text: " █ █ ▄▀  █▀█ █ █  █  █▀█", color: "green" },
  { text: " ▀▀▀ ▀▀▀ ▀ ▀ ▀▀▀ ▀▀▀ ▀ ▀", color: "green" },
];
const SHORT = [
  { text: "  ▄▀▀▄  ", color: "green" },
  { text: " █ zma █", color: "green" },
  { text: "  ▀▄▄▀  ", color: "green" },
  { text: " █▀█ ▀▀█ █▀█ █▀▀ ▀█▀ █▀█", color: "green" },
  { text: " █ █ ▄▀  █▀█ █ █  █  █▀█", color: "green" },
  { text: " ▀▀▀ ▀▀▀ ▀ ▀ ▀▀▀ ▀▀▀ ▀ ▀", color: "green" },
];

function log(line) {
  try {
    const dir = path.join(process.cwd(), ".opencode");
    mkdirSync(dir, { recursive: true });
    appendFileSync(path.join(dir, "ozagia-brand.log"), line + "\n");
  } catch {}
}
const safe = (fn) => { try { return fn(); } catch (e) { return `!ERR ${e && e.message}`; } };

function childrenOf(node) {
  try {
    if (typeof node.getChildren === "function") {
      const c = node.getChildren();
      if (Array.isArray(c)) return c;
      if (c && typeof c[Symbol.iterator] === "function") return [...c];
    }
  } catch {}
  return [];
}
function walk(node, depth, fn, budget) {
  if (!node || depth > 16 || budget.n > 2000) return;
  budget.n++;
  fn(node, depth);
  for (const c of childrenOf(node)) walk(c, depth + 1, fn, budget);
}

// Find the home-screen logo. Returns { container, minX, maxX, mainMinY,
// mainMaxY } or null. container = the box that holds the logo AND the prompt
// box (has a textarea descendant). mainMinY..mainMaxY = the logo's row extent,
// so a banner can be placed above it (the row at mainMinY - 1 is OpenCode's
// stray `▄` accent and is left empty) or the label below it (mainMaxY + 1).
// minX..maxX is the logo's horizontal extent: the banner is centred on it.
//
// The logo is the only text drawn one renderable per character, so find it by
// shape: at least three stacked rows of cell-sized text, overlapping
// horizontally, centred in the pane that holds the prompt. It must not be
// found by screen position: the 2.3 home layout centres the logo, so on a
// large terminal it sits near the middle of the screen (e.g. x=129, y=39 at
// 297x90) while a small one puts it at (21, 6). An earlier fixed window of
// x 8..72, y <= 12 only matched small terminals and silently did nothing on
// large ones.
const MIN_LOGO_CELLS = 4;  // the compact logo's rows are 4 cells wide
const MIN_LOGO_ROWS = 3;   // compact layouts drop the logo's blank top row
const CENTER_SLACK = 6;    // cells the centred logo may drift

function findLogo(root) {
  const cells = [];
  const budget = { n: 0 };
  walk(root, 0, (node) => {
    try {
      const id = node.id ?? "";
      if (!id.startsWith("text-")) return;
      const x = node.x, y = node.y;
      if (typeof x !== "number" || typeof y !== "number") return;
      cells.push({ x, y, node });
    } catch {}
  }, budget);
  if (!cells.length) return null;
  const byRow = new Map();
  for (const c of cells) {
    if (!byRow.has(c.y)) byRow.set(c.y, []);
    byRow.get(c.y).push(c);
  }
  // Candidate logo rows: enough cells at distinct columns. (Several text
  // nodes can stack at one x while a surface is hidden; they do not count.)
  const rows = [];
  for (const [y, list] of byRow) {
    const xs = [...new Set(list.map((c) => c.x))];
    if (xs.length < MIN_LOGO_CELLS) continue;
    rows.push({ y, minX: Math.min(...xs), maxX: Math.max(...xs), node: list[0].node });
  }
  rows.sort((a, b) => a.y - b.y);
  // The logo is a run of consecutive rows that overlap in x. Keep every run:
  // the longest one is usually the logo, but a graphic elsewhere must not hide
  // a shorter valid logo.
  const runs = [];
  let run = [];
  const consider = () => {
    if (run.length < MIN_LOGO_ROWS) return;
    runs.push({
      rows: run.length,
      minX: Math.min(...run.map((r) => r.minX)),
      maxX: Math.max(...run.map((r) => r.maxX)),
      minY: Math.min(...run.map((r) => r.y)),
      maxY: Math.max(...run.map((r) => r.y)),
      node: run[0].node,
    });
  };
  for (const r of rows) {
    const prev = run[run.length - 1];
    if (prev && r.y === prev.y + 1 && r.minX <= prev.maxX && r.maxX >= prev.minX) {
      run.push(r);
    } else {
      consider();
      run = [r];
    }
  }
  consider();
  runs.sort((a, b) => b.rows - a.rows || a.maxY - b.maxY);

  const hasTextarea = (n) => {
    const b = { n: 0 };
    let found = false;
    const go = (m) => {
      if (!m || b.n > 3000 || found) return;
      b.n++;
      if ((m.id ?? "").startsWith("textarea-")) { found = true; return; }
      for (const k of childrenOf(m)) go(k);
    };
    go(n);
    return found;
  };
  for (const best of runs) {
    let n = best.node;
    for (let i = 0; i < 8 && n; i++) {
      n = n.parent;
      if (!n) break;
      if (!hasTextarea(n)) continue;
      // Guard against a transcript that happens to stack cell-sized text
      // nodes: the home logo is centred in the pane that holds the prompt.
      const x0 = typeof n.x === "number" ? n.x : 0;
      const w = typeof n.width === "number" ? n.width : 0;
      if (w > 0 &&
          Math.abs((best.minX + best.maxX) / 2 - (x0 + w / 2)) > CENTER_SLACK) {
        break;
      }
      return { container: n, minX: best.minX, maxX: best.maxX,
               mainMinY: best.minY, mainMaxY: best.maxY };
    }
  }
  return null;
}

// The theme colour objects are opaque; the renderer accepts whatever the
// theme's own cells hold, so hand back the theme value untouched. If the
// theme is unavailable, fall back to the terminal's own green/yellow palette
// entries (SGR 32/33) rather than a made-up colour.
function pickGreen(ctx) {
  try {
    const g = ctx && ctx.theme && ctx.theme.hue && ctx.theme.hue.green && ctx.theme.hue.green["200"];
    if (g) return g;
  } catch {}
  // OpenCode default success green #7FD88F
  return { buffer: { 0: 127, 1: 216, 2: 143, 3: 255 } };
}

function pickGold(ctx) {
  try {
    // The theme has no yellow; orange is the closest warm accent and the
    // renderer quantizes it to the terminal palette without complaint.
    const o = ctx && ctx.theme && ctx.theme.hue && ctx.theme.hue.orange && ctx.theme.hue.orange["200"];
    if (o) return o;
  } catch {}
  // ozma "zma" gold, website/logo.svg #fcd34d (approximated as orange)
  return { buffer: { 0: 250, 1: 178, 2: 131, 3: 255 } };
}

// Pick the tallest banner variant that fits in `avail` free rows above the
// logo (the row immediately above the logo is reserved for OpenCode's stray
// `▄` accent). Falls back to the single-line label under the logo.
function pickBanner(avail) {
  if (avail >= TALL.length) return { name: "tall", rows: TALL };
  if (avail >= SHORT.length) return { name: "short", rows: SHORT };
  return { name: "min", rows: [{ text: MIN_BRAND, color: "green" }] };
}

const plugin = {
  id: "ozagia-brand",
  setup(ctx) {
    let timer = null;
    let bannerNodes = [];      // the injected text nodes, one per banner row
    let bannerParent = null;   // the container they were added to
    let bannerKey = null;      // variant + position signature, for no-op ticks
    let textCtor = null;

    function clearBanner() {
      for (const node of bannerNodes) {
        try { if (!node._isDestroyed && bannerParent) bannerParent.remove(node); } catch {}
      }
      bannerNodes = [];
      bannerParent = null;
      bannerKey = null;
    }

    function tick() {
      const r = ctx && ctx.renderer;
      if (!r || !r.root) return;
      const logo = findLogo(r.root);
      if (!logo) {
        // not on the home screen: drop the nodes if the container died
        if (bannerParent) {
          try {
            if (bannerParent._isDestroyed) clearBanner();
          } catch { clearBanner(); }
        }
        return;
      }
      const { container, minX, maxX, mainMinY, mainMaxY } = logo;
      const containerX = typeof container.x === "number" ? container.x : 0;
      const containerY = typeof container.y === "number" ? container.y : 0;
      // Free rows above the logo, minus the row OpenCode parks its stray `▄`
      // accent on (mainMinY - 1), which is left empty.
      const avail = mainMinY - 1 - containerY;
      const banner = pickBanner(avail);
      // setPosition is parent-relative; logo coordinates are absolute. Each
      // banner row is centred on the logo's horizontal extent; the extra cell
      // of an odd difference goes to the right (floor).
      const logoWidth = maxX - minX + 1;
      const centerX = minX + Math.max(0, Math.floor((logoWidth - 1) / 2));
      let rows;
      let baseY; // absolute y of the banner's first row
      if (banner.name === "min") {
        // the single-line label goes under the logo, between it and the prompt
        rows = banner.rows;
        baseY = mainMaxY + 1;
      } else {
        // banners stack above the logo, bottom row at mainMinY - 2
        rows = banner.rows;
        baseY = mainMinY - 2 - (rows.length - 1);
      }
      const posKey = `${banner.name}:${baseY}:${containerX},${containerY}`;
      const attached = bannerNodes.length > 0 && bannerParent === container &&
        bannerNodes.every((n) => !n._isDestroyed);
      if (attached && bannerKey === posKey) return; // in place, nothing to do

      if (bannerParent && bannerParent !== container) {
        // the home screen was rebuilt around a new container: drop the old nodes
        clearBanner();
      }

      if (attached && bannerKey === posKey) return;

      // The variant or position changed: rebuild the nodes. (Repositioning
      // node-by-node is not worth it: the row count can change with the
      // variant, and a fresh set is simpler and always consistent.)
      clearBanner();

      // borrow the text renderable class from a live cell (the class is not
      // importable: OpenTUI is baked into the binary)
      if (!textCtor) {
        const probe = { n: 0 };
        let c = null;
        walk(r.root, 0, (node) => {
          if (c || probe.n > 800) return;
          probe.n++;
          if ((node.id ?? "").startsWith("text-")) c = node;
        }, probe);
        if (!c) return;
        textCtor = c.constructor;
      }

      const created = [];
      let failed = false;
      for (let i = 0; i < rows.length; i++) {
        const row = rows[i];
        const text = row.text;
        const width = [...text].length;
        // centre this row on the logo's horizontal extent
        const x = centerX - Math.floor((width - 1) / 2) - containerX;
        const y = baseY + i - containerY;
        let node;
        try {
          node = new textCtor(r, { id: `${NODE_ID}-${i}`, content: text });
        } catch (e) {
          log("construct failed: " + e.message);
          failed = true;
          break;
        }
        try {
          try { node.fg = row.color === "gold" ? pickGold(ctx) : pickGreen(ctx); }
          catch (e) { log("fg failed: " + e.message); }
          // add first: a position set before the node has a scene handle
          // zeroes its layout
          container.add(node);
          node.setPositionType(ABSOLUTE);
          node.setPosition({ left: x, top: y });
          created.push(node);
        } catch (e) {
          log("inject failed: " + e.message);
          try { node.destroy && node.destroy(); } catch {}
          failed = true;
          break;
        }
      }
      if (failed) {
        // roll back any nodes created in this attempt
        for (const node of created) {
          try { if (!node._isDestroyed) container.remove(node); } catch {}
        }
        return;
      }
      bannerNodes = created;
      bannerParent = container;
      bannerKey = posKey;
      log(`banner ${banner.name} injected at (${created.length ? Math.round(centerX - Math.floor(([...rows[0].text].length - 1) / 2)) : 0},${baseY})`);
    }

    // Poll: a bounded walk, only acts when the home logo is (re)present.
    const loop = () => {
      try { tick(); } catch (e) { log("tick: " + (e && e.stack ? e.stack : e.message)); }
      timer = setTimeout(loop, 800);
      if (timer && timer.unref) timer.unref();
    };
    timer = setTimeout(loop, 400);
    if (timer && timer.unref) timer.unref();
    log("setup done");
    return () => {
      try { if (timer) clearTimeout(timer); } catch {}
      clearBanner();
    };
  },
};
export default plugin;
