import { orbit, layers, matrix } from './layout.js';
import { spatial } from './spatial.js';
import { dependencies } from './dependencies.js';
import { validate } from './model.js';
const layouts = { orbit, layers, matrix, spatial, dependencies };
const styles = new Set(['stars', 'tiles', 'paths']);
const groupings = new Set(['group', 'kind', 'state', 'none']);
function check(experience) {
    if (!experience || typeof experience !== 'object' || experience.schema !== 'ozma.experience/v1')
        throw new Error('Unsupported experience schema');
    if (typeof experience.layout !== 'string' || !Object.hasOwn(layouts, experience.layout))
        throw new Error('Unsupported experience layout');
    if (Object.keys(experience).some(key => !['schema', 'layout', 'nodeKinds', 'style', 'grouping', 'palette'].includes(key)))
        throw new Error('Unsupported experience field');
    if (!styles.has(experience.style))
        throw new Error(`Unsupported experience style: ${experience.style}`);
    if (experience.grouping !== undefined && !groupings.has(experience.grouping))
        throw new Error(`Unsupported experience grouping: ${experience.grouping}`);
    if (experience.nodeKinds !== undefined && (!Array.isArray(experience.nodeKinds) || experience.nodeKinds.some(k => typeof k !== 'string')))
        throw new Error('nodeKinds must be an array of strings');
    if (experience.palette !== undefined && (!experience.palette || typeof experience.palette !== 'object' || Array.isArray(experience.palette) || Object.values(experience.palette).some(v => typeof v !== 'string')))
        throw new Error('palette must map state names to color strings');
}
/** Resolve a portable experience into geometry. Style and palette remain declarative paint hints. */
export function compose(graph, experience, options, camera) {
    check(experience);
    validate(graph);
    const kinds = experience.nodeKinds && new Set(experience.nodeKinds);
    const nodes = kinds ? graph.nodes.filter(node => kinds.has(node.kind)) : graph.nodes;
    const ids = new Set(nodes.map(node => node.id));
    const filtered = { nodes, edges: graph.edges.filter(edge => ids.has(edge.source) && ids.has(edge.target)) };
    const grouping = experience.grouping ?? 'group';
    const groupBy = grouping === 'none' ? () => '' : grouping === 'group' ? (node) => node.group ?? '' : (node) => node[grouping] ?? '';
    if (experience.layout === 'spatial')
        return spatial(filtered, { ...options, groupBy }, camera);
    return layouts[experience.layout](filtered, { ...options, groupBy });
}
