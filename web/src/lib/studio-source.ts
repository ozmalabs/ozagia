import { HistoryBuffer, present, type Snapshot, type Experience } from './graph-programs';
import { buildGraph } from './operations-graph';
import type { ProjectsPayload } from './types';

export const views = {
  Network: {schema:'ozma.experience/v1', layout:'orbit', style:'stars', grouping:'group'},
  Dependencies: {schema:'ozma.experience/v1', layout:'dependencies', style:'paths', nodeKinds:['work']},
  Workers: {schema:'ozma.experience/v1', layout:'matrix', style:'tiles', nodeKinds:['worker']},
} satisfies Record<string, Experience>;

/** One instance per authorized host session. Revisions count successful local observations. */
export function operationsSource() {
  let previous: Snapshot | undefined;
  let revision = 0;
  let generation = 0;
  let scopeKey = '';
  const history = new HistoryBuffer(24);
  function reset() { history.clear(); previous = undefined; scopeKey = ''; generation++; }
  function read(data: ProjectsPayload, at = Date.now()) {
    try {
      const projection = buildGraph(data);
      const scope = JSON.stringify(data.projects.map(p => p.project.project_id).sort());
      if (scopeKey !== scope) { reset(); scopeKey = scope; }
      const details = new Map(projection.nodes.map(n => [n.id, n.detail]));
      const nodes = projection.nodes.map(({id,kind,label,project,state,seq}) =>
        ({id,kind,label,group:project,state,seq})).sort((a,b)=>a.id.localeCompare(b.id));
      const frame = present({source:'ozagia.projects', revision:++revision,
        aperture:{id:'current-work',generation,scope:'visible-projects',omittedNodes:null,omittedEdges:null,
          stale:data.projects.some(p=>!!p.error || !!p.source?.stale_snapshot || !!p.stale_snapshot || p.source?.journal_state==='unavailable')},
        graph:{nodes,edges:projection.edges}}, views.Network, {width:920,height:620}, previous);
      // Incomplete reads cannot establish continued visibility of earlier records.
      if (frame.snapshot.aperture.stale || projection.warnings.length) history.clear();
      else history.push(frame.snapshot, at);
      previous = frame.snapshot.aperture.stale || projection.warnings.length ? undefined : frame.snapshot;
      return {...frame, at, details, warnings:projection.warnings};
    } catch (error) { reset(); throw error; }
  }
  return {read, reset, frames: () => history.frames()};
}
