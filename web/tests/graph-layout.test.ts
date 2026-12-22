import { describe, expect, it } from 'vitest';
import type { Graph } from '../src/lib/graph-programs/model.js';
import { layers, matrix, orbit } from '../src/lib/graph-programs/layout.js';
import { changes, subset, validate } from '../src/lib/graph-programs/model.js';

const graph: Graph = {
  nodes: [
    { id: 'a', label: 'A', kind: 'task', group: 'one' },
    { id: 'b', label: 'B', kind: 'task', group: 'one' },
    { id: 'c', label: 'C', kind: 'task', group: 'two' },
  ],
  edges: [{ source: 'a', target: 'b', kind: 'depends' }, { source: 'b', target: 'c', kind: 'depends' }],
};
const options = { width: 400, height: 240 };

describe('graph layout programs', () => {
  it('maps a sensor fleet without inventing activity from ordering or redraws', () => {
    const fleet = validate({nodes: Array.from({length:2000},(_,i)=>({
      id:`sensor-${i}`, kind:'thermometer', label:`Room ${i}`, state:'nominal', group:`floor-${i%5}`
    })),edges:[]});
    expect(changes(null,fleet).size).toBe(0);
    expect(changes(fleet,{nodes:[...fleet.nodes].reverse(),edges:[]}).size).toBe(0);
    const next = structuredClone(fleet);
    next.nodes[12].state='overheat';
    expect([...changes(fleet,next)]).toEqual(['sensor-12']);
    expect(subset(next,n=>n.state==='overheat').nodes).toHaveLength(1);
    for(const program of [orbit,layers,matrix]) {
      const s=program(next,options);
      expect(s.marks.every(m=>m.x>=0 && m.y>=0 && m.x<=s.width && m.y<=s.height)).toBe(true);
    }
  });
  it('rejects ambiguous identities and unresolved links',()=>{
    expect(()=>validate({...graph,nodes:graph.nodes.slice(1)})).toThrow(/endpoint/);
    expect(()=>validate({...graph,nodes:[...graph.nodes,graph.nodes[0]]})).toThrow(/duplicate/);
  });
  it('returns deterministic orbit marks and resolves valid links', () => {
    const first = orbit(graph, options);
    expect(orbit(graph, options)).toEqual(first);
    expect(first.marks).toHaveLength(3);
    expect(first.links.map(({ from, to }) => [from.node.id, to.node.id])).toEqual([['a', 'b'], ['b', 'c']]);
  });

  it('assigns increasing layers and tolerates cycles', () => {
    const result = layers(graph, options);
    expect(result.marks.find((m) => m.node.id === 'a')!.x).toBeLessThan(result.marks.find((m) => m.node.id === 'c')!.x);
    const cyclic = layers({ ...graph, edges: [...graph.edges, { source: 'c', target: 'a', kind: 'back' }] }, options);
    expect(cyclic.marks.every((m) => Number.isFinite(m.x) && Number.isFinite(m.y))).toBe(true);
  });

  it('tiles all nodes inside the requested matrix area', () => {
    const result = matrix(graph, options);
    expect(result.width).toBe(options.width);
    expect(result.height).toBe(options.height);
    expect(result.marks).toHaveLength(3);
    expect(result.marks.every((m) => m.x >= 0 && m.x <= result.width && m.y >= 0 && m.y <= result.height)).toBe(true);
    expect(result.marks.every((m) => m.r > 0)).toBe(true);
  });

  it('scales layers into a readable logical scene for large graphs', () => {
    const nodes = Array.from({ length: 1200 }, (_, i) => ({ id: String(i), label: String(i), kind: 'item' }));
    const result = layers({ nodes, edges: [] }, options);
    expect(result.marks).toHaveLength(1200);
    expect(result.height).toBeGreaterThan(options.height);
  });
});
