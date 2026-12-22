import { admit } from './aperture.js';
import { compose } from './experience.js';
/** Compose two independent projections from one admitted, detached snapshot. */
export function compareViews(input, primary, secondary, options, camera) {
    const snapshot = admit(input);
    const primaryScene = compose(snapshot.graph, primary, options, camera);
    const secondaryScene = compose(structuredClone(snapshot.graph), secondary, options);
    const secondaryIds = new Set(secondaryScene.marks.map(mark => mark.node.id));
    return {
        primary: primaryScene,
        secondary: secondaryScene,
        shared: new Set(primaryScene.marks.map(mark => mark.node.id).filter(id => secondaryIds.has(id))),
    };
}
