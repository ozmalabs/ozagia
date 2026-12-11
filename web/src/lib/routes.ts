export type Lens = 'overview' | 'plan' | 'history';

/** Route table. Every view and object has a stable, shareable URL. */
export type Route =
  | { name: 'home' }
  | { name: 'projects' }
  | { name: 'project'; projectId: string }
  | { name: 'goal'; projectId: string; intentId: string; lens: Lens }
  | { name: 'runs' }
  | { name: 'run'; session: string }
  | { name: 'research' }
  | { name: 'system' }
  | { name: 'components' }
  | { name: 'account' }
  | { name: 'not-found' };

// Segments are percent-encoded IDs. Page URLs never contain a dot, so the
// server can tell them apart from static files; see encode() below.
const SEGMENT = '([A-Za-z0-9%][A-Za-z0-9_~%-]{0,383})';
const TABLE: [RegExp, (m: RegExpMatchArray) => Route][] = [
  [/^\/$/, () => ({ name: 'home' })],
  [/^\/projects\/?$/, () => ({ name: 'projects' })],
  [new RegExp(`^/p/${SEGMENT}/?$`), (m) => ({ name: 'project', projectId: decode(m[1]) })],
  [
    new RegExp(`^/p/${SEGMENT}/g/${SEGMENT}(?:/(plan|history))?/?$`),
    (m) => ({ name: 'goal', projectId: decode(m[1]), intentId: decode(m[2]), lens: (m[3] as Lens) ?? 'overview' }),
  ],
  [/^\/runs\/?$/, () => ({ name: 'runs' })],
  [new RegExp(`^/runs/${SEGMENT}/?$`), (m) => ({ name: 'run', session: decode(m[1]) })],
  [/^\/research\/?$/, () => ({ name: 'research' })],
  [/^\/system\/?$/, () => ({ name: 'system' })],
  [/^\/system\/components\/?$/, () => ({ name: 'components' })],
  [/^\/account\/?$/, () => ({ name: 'account' })],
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
  project: (projectId: string) => `/p/${encode(projectId)}`,
  goal: (projectId: string, intentId: string, lens: Lens = 'overview') =>
    `/p/${encode(projectId)}/g/${encode(intentId)}${lens === 'overview' ? '' : `/${lens}`}`,
  runs: () => '/runs',
  run: (session: string) => `/runs/${encode(session)}`,
  research: () => '/research',
  system: () => '/system',
  components: () => '/system/components',
  account: () => '/account',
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
      return 'research';
    case 'system':
    case 'components':
      return 'system';
    default:
      return null;
  }
}
