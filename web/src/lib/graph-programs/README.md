# Graph programs

Authoring, validation, programs and rendering live in [Ozma Studio](https://github.com/ozmalabs/ozmastudio/tree/main/graph). Ozagia supplies authorized graph projections, view selection and interactions. `web/vendor/studio-graph/studio.json` records the upstream commit and distribution hashes. `python3 scripts/studio_graphs.py --check` verifies the local copy. Follow the [cross-repository DAG](https://github.com/ozmalabs/ozmastudio/blob/main/plans/graph-experience.md) for updates; edit sources in Studio only.

Run `npm --prefix web run build:graphs` from the repository root. Copy `web/dist/graph-programs/` into any ES module host. The output includes type declarations and has zero runtime dependencies. There is no Svelte, network, storage or Ozagia dependency. Use `model.js` and `layout.js` alone for non-browser hosts.

```js
import { validate, orbit, paint } from './graph-programs/index.js';

const graph = validate({
  nodes: [
    {id: 's1', label: 'Inlet', kind: 'sensor', group: 'A', state: 'normal'},
    {id: 'r1', label: 'Relay', kind: 'relay', group: 'A', state: 'alarm'}
  ],
  edges: [{source: 's1', target: 'r1', kind: 'feeds'}]
});
const scene = orbit(graph, {width: 800, height: 500});
paint(document.querySelector('canvas'), scene, {
  camera: {x: 0, y: 0, zoom: 1}, style: 'stars',
  color: node => node.state === 'alarm' ? '#ff7567' : '#55efd0'
});
```

Give the canvas CSS dimensions. `paint` returns screen coordinates for hit testing. Alternatively use `scene.marks` and `scene.links` to drive SVG, native widgets, a terminal, a table or another output. `orbit`, `layers` and `matrix` accept the same inputs. `layers` orders directed dependencies, condensing cycles to a shared rank; `orbit` and `matrix` group by `node.group` or an optional `groupBy` function. Supply stable input order for stable placement. Styles `stars`, `paths` and `tiles` are independent of layout; tiles hide edges.

`changes(previous, current)` returns IDs for additions, changed labels/details/states, increased per-node sequence and endpoints of new links. A first snapshot or unchanged redraw returns an empty set. Removed data disappears. This is a sampled comparison; changes between observations can be missed. The host chooses when to fetch, whether to animate and how to express coverage. Supply only authorized data, clear it on lost access, and reset the comparison baseline when switching sources.
