/**
 * JSON client for the console API. The console sets an HttpOnly cookie when
 * the page is opened with ?token=, so requests carry no token themselves.
 */
export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    message: string,
  ) {
    super(message);
  }
}

export class WriteReplyLost extends Error {}

type Params = Record<string, string | number | undefined>;

let csrf: string | null = null;

/** Set by the session: signed-in writes carry this header (X-Ozagia-CSRF). */
export function setCsrf(value: string | null): void {
  csrf = value;
}

function signIn(): never {
  location.assign(`/auth/login?${new URLSearchParams({ return: location.pathname })}`);
  throw new ApiError(401, 'signin_required', 'Signing in…');
}

function url(path: string, params?: Params): string {
  const query = new URLSearchParams();
  for (const [key, value] of Object.entries(params ?? {})) {
    if (value !== undefined) query.set(key, String(value));
  }
  const text = query.toString();
  return text ? `${path}?${text}` : path;
}

async function parse<T>(response: Response): Promise<T> {
  let body: unknown = null;
  let readable = true;
  try {
    body = await response.json();
  } catch {
    // A reply cut short (for example by a navigation) or not JSON.
    readable = false;
  }
  if (!response.ok) {
    const error = (body as { error?: { code?: string; message?: string } } | null)?.error;
    if (response.status === 401 && error?.code === 'signin_required') signIn();
    if (response.status === 401) {
      throw new ApiError(401, 'unauthorized',
        'This console needs its access token. Open the address it printed when it started, which ends in ?token=.');
    }
    throw new ApiError(response.status, error?.code ?? 'http_error', error?.message ?? `HTTP ${response.status}`);
  }
  // A successful reply that cannot be read is an error, never a value: callers
  // store what parse returns, and a null there breaks their readers.
  if (!readable) throw new ApiError(response.status, 'invalid_response', 'The console sent a reply that could not be read.');
  return body as T;
}

export async function getJson<T>(path: string, params?: Params, signal?: AbortSignal): Promise<T> {
  const response = await fetch(url(path, params), { credentials: 'same-origin', signal });
  return parse<T>(response);
}

export async function postJson<T>(path: string, body: unknown): Promise<T> {
  const payload = JSON.stringify(body);
  const response = await fetch(path, {
    method: 'POST',
    credentials: 'same-origin',
    headers: { 'Content-Type': 'application/json', ...(csrf ? { 'X-Ozagia-CSRF': csrf } : {}) },
    body: payload,
  }).catch((error: unknown) => {
    throw new WriteReplyLost('The browser did not receive a reply from the console.', { cause: error });
  });
  return parse<T>(response);
}

/** Random suffix for intent IDs and idempotency keys; works outside secure contexts. */
export function randomId(): string {
  const bytes = new Uint8Array(16);
  crypto.getRandomValues(bytes);
  return Array.from(bytes, (b) => b.toString(16).padStart(2, '0')).join('');
}

export function describeError(error: unknown): string {
  if (error instanceof ApiError) return error.message;
  if (error instanceof Error) return error.message;
  return 'The request failed.';
}
