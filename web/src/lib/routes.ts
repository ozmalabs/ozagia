export type Lens = 'overview' | 'plan' | 'history' | 'investigate';

/** The six research views, in tab order. Each is a lens on one investigation. */
export const INVESTIGATION_VIEWS = ['library', 'fetch', 'screening', 'evidence', 'consensus', 'citation'] as const;
export type InvestigationView = (typeof INVESTIGATION_VIEWS)[number];

/** Route table. Every view and object has a stable, shareable URL. */
export type Route =
  | { name: 'home' }
  | { name: 'projects' }
  | { name: 'operations' }
  | { name: 'project'; projectId: string }
  | { name: 'goal'; projectId: string; intentId: string; lens: Lens; investigationId?: string; view?: InvestigationView }
  /** The Runs composer. With `goal`, a run started here is for that goal and sends its instruction map. */
  | { name: 'runs'; goal?: { projectId: string; intentId: string } }
  | { name: 'run'; session: string }
  | { name: 'research' }
  | { name: 'investigation'; projectId: string; investigationId: string; view: InvestigationView }
  | { name: 'system' }
  | { name: 'graph' }
  | { name: 'components' }
  | { name: 'account' }
  | { name: 'settings'; area: 'personal' | 'system' | 'inference' }
  | { name: 'not-found' };

// Segments are percent-encoded IDs. Page URLs never contain a dot, so the
// server can tell them apart from static files; see encode() below.
const SEGMENT = '([A-Za-z0-9%][A-Za-z0-9_~%-]{0,383})';
const VIEWS = INVESTIGATION_VIEWS.join('|');
const TABLE: [RegExp, (m: RegExpMatchArray) => Route][] = [
  [/^\/$/, () => ({ name: 'home' })],
  [/^\/projects\/?$/, () => ({ name: 'projects' })],
  [/^\/projects\/activity\/?$/, () => ({ name: 'operations' })],
  [new RegExp(`^/p/${SEGMENT}/?$`), (m) => ({ name: 'project', projectId: decode(m[1]) })],
  [
    new RegExp(`^/p/${SEGMENT}/g/${SEGMENT}(?:/(plan|history))?/?$`),
    (m) => ({ name: 'goal', projectId: decode(m[1]), intentId: decode(m[2]), lens: (m[3] as Lens) ?? 'overview' }),
  ],
  [
    new RegExp(`^/p/${SEGMENT}/g/${SEGMENT}/investigate(?:/${SEGMENT}(?:/(${VIEWS}))?)?/?$`),
    (m) => {
      const route: Extract<Route, { name: 'goal' }> = {
        name: 'goal',
        projectId: decode(m[1]),
        intentId: decode(m[2]),
        lens: 'investigate',
      };
      if (m[3]) route.investigationId = decode(m[3]);
      if (m[4]) route.view = m[4] as InvestigationView;
      else if (m[3]) route.view = 'library';
      return route;
    },
  ],
  [
    new RegExp(`^/p/${SEGMENT}/g/${SEGMENT}/run/?$`),
    (m) => ({ name: 'runs', goal: { projectId: decode(m[1]), intentId: decode(m[2]) } }),
  ],
  [/^\/runs\/?$/, () => ({ name: 'runs' })],
  [new RegExp(`^/runs/${SEGMENT}/?$`), (m) => ({ name: 'run', session: decode(m[1]) })],
  [/^\/research\/?$/, () => ({ name: 'research' })],
  [
    new RegExp(`^/r/${SEGMENT}/${SEGMENT}(?:/(${VIEWS}))?/?$`),
    (m) => ({
      name: 'investigation',
      projectId: decode(m[1]),
      investigationId: decode(m[2]),
      view: (m[3] as InvestigationView) ?? 'library',
    }),
  ],
  [/^\/system\/?$/, () => ({ name: 'system' })],
  [/^\/system\/graph\/?$/, () => ({ name: 'graph' })],
  [/^\/system\/inference\/?$/, () => ({ name: 'settings', area: 'inference' })],
  [/^\/system\/components\/?$/, () => ({ name: 'components' })],
  [/^\/account\/?$/, () => ({ name: 'account' })],
  [/^\/settings(?:\/(system|inference))?\/?$/, (m) => ({ name: 'settings', area: (m[1] as 'system' | 'inference') ?? 'personal' })],
];

function decode(value: string): string {
  try {
    return decodeURIComponent(value);
  } catch {
    return value;
  }
}

export function matchRoute(path: string): Route {
  for (const [pattern, build] of TABLE) {
    const match = path.match(pattern);
    if (match) return build(match);
  }
  return { name: 'not-found' };
}

/** Percent-encode an ID for a URL segment, including "." so page paths stay dot-free. */
function encode(value: string): string {
  return encodeURIComponent(value).replace(/\./g, '%2E');
}

export const href = {
  home: () => '/',
  projects: () => '/projects',
  operations: () => '/projects/activity',
  project: (projectId: string) => `/p/${encode(projectId)}`,
  goal: (projectId: string, intentId: string, lens: Lens = 'overview') =>
    `/p/${encode(projectId)}/g/${encode(intentId)}${lens === 'overview' ? '' : `/${lens}`}`,
  runs: () => '/runs',
  /** The Runs composer for one goal: its runs send the goal's instruction map. */
  goalRun: (projectId: string, intentId: string) => `/p/${encode(projectId)}/g/${encode(intentId)}/run`,
  run: (session: string) => `/runs/${encode(session)}`,
  research: () => '/research',
  investigation: (projectId: string, investigationId: string, view: InvestigationView = 'library') =>
    `/r/${encode(projectId)}/${encode(investigationId)}/${view}`,
  /** The Investigate lens of a goal, optionally with one investigation and one of its views. */
  goalInvestigate: (
    projectId: string,
    intentId: string,
    investigationId?: string,
    view: InvestigationView = 'library',
  ) =>
    `/p/${encode(projectId)}/g/${encode(intentId)}/investigate${
      investigationId ? `/${encode(investigationId)}/${view}` : ''
    }`,
  system: () => '/system',
  inference: () => '/system/inference',
  graph: () => '/system/graph',
  components: () => '/system/components',
  account: () => '/account',
  settings: (area: 'personal' | 'system' | 'inference' = 'personal') => area === 'personal' ? '/settings' : `/settings/${area}`,
};

/** The rail section a route belongs to, for aria-current. */
export function section(route: Route): 'home' | 'projects' | 'runs' | 'research' | 'system' | null {
  switch (route.name) {
    case 'home':
      return 'home';
    case 'projects':
    case 'project':
    case 'goal':
      return 'projects';
    case 'runs':
    case 'run':
      return 'runs';
    case 'research':
    case 'investigation':
      return 'research';
    case 'system':
    case 'graph':
    case 'components':
      return 'system';
    default:
      return null;
  }
}
