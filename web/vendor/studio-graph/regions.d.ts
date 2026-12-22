import { type SemanticLevel } from './semantic.js';
import { type Graph } from './model.js';
/** Apply the experience filter before membership, counts and internal links. */
export declare function regions(graph: Graph, kinds: readonly string[] | undefined, mode: string, zoom: number, previous?: SemanticLevel, entered?: string): {
    graph: Graph;
    level: SemanticLevel;
    members: undefined;
    entered: undefined;
} | {
    graph: Graph;
    level: SemanticLevel;
    members: undefined;
    entered: string;
} | {
    graph: Graph;
    level: SemanticLevel;
    members: Map<string, string[]>;
    entered: undefined;
};
