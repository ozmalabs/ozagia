import { afterEach, describe, expect, it, vi } from 'vitest';
import { ApiError, getJson } from '../src/lib/api';

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('getJson', () => {
  it('returns a readable reply', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => new Response('{"ok":true}', { status: 200 })));
    await expect(getJson<{ ok: boolean }>('/api/x')).resolves.toEqual({ ok: true });
  });

  it('treats a successful reply that cannot be read as an error, never as null', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => new Response('{"ok":', { status: 200 })));
    const error = await getJson('/api/x').then(
      () => null,
      (failure: unknown) => failure,
    );
    expect(error).toBeInstanceOf(ApiError);
    expect((error as ApiError).code).toBe('invalid_response');
  });

  it('keeps the server code for an error reply', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => new Response('{"error":{"code":"forbidden","message":"no"}}', { status: 403 })),
    );
    const error = await getJson('/api/x').then(
      () => null,
      (failure: unknown) => failure,
    );
    expect((error as ApiError).code).toBe('forbidden');
    expect((error as ApiError).status).toBe(403);
  });
});
