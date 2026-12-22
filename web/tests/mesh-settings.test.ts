import { cleanup, fireEvent, render, screen } from '@testing-library/svelte';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import MeshSettings from '../src/components/MeshSettings.svelte';

vi.mock('../src/lib/api', () => ({
  getJson: vi.fn(), postJson: vi.fn(), describeError: (e: unknown) => e instanceof Error ? e.message : 'Request failed',
}));
import { getJson } from '../src/lib/api';

const payload = { schema: 'ozagia.console.mesh_usage.v1', settled: 4, unknown: 1, input_tokens: 1200, output_tokens: 300,
  actual_micro_usd: 12345, reserved_micro_usd: 678, elapsed_ms: 2500 };

describe('MeshSettings usage', () => {
  afterEach(cleanup);
  beforeEach(() => { vi.mocked(getJson).mockReset(); });
  const settings = { policy: {}, dimensions: [], mesh: 'demo', principal: 'operator', revision: null };
  it('renders aggregate usage and refreshes it without showing raw data', async () => {
    vi.mocked(getJson).mockResolvedValueOnce(payload).mockResolvedValueOnce(settings).mockResolvedValueOnce({ ...payload, settled: 5 });
    const { container } = render(MeshSettings, { writable: false });
    expect(await screen.findByText('12,345 microUSD')).toBeTruthy();
    expect(screen.getByText('2.5 seconds')).toBeTruthy();
    expect(container.textContent).not.toContain('ozagia.console.mesh_usage.v1');
    await fireEvent.click(screen.getByRole('button', { name: 'Refresh usage' }));
    expect(await screen.findByText('5')).toBeTruthy();
    expect(getJson).toHaveBeenCalledWith('/api/system/inference/mesh/usage');
  });

  it('keeps errors graceful and ignores stale refresh replies', async () => {
    let resolveFirst!: (value: typeof payload) => void;
    vi.mocked(getJson).mockImplementationOnce(() => new Promise(resolve => { resolveFirst = resolve; }))
      .mockResolvedValueOnce(settings).mockResolvedValueOnce({ ...payload, settled: 9 });
    render(MeshSettings, { writable: false });
    await fireEvent.click(screen.getByRole('button', { name: 'Refresh usage' }));
    resolveFirst(payload);
    expect(await screen.findByText('9')).toBeTruthy();
  });

  it('shows a friendly failure when usage cannot be fetched', async () => {
    vi.mocked(getJson).mockRejectedValueOnce(new Error('Unavailable')).mockResolvedValueOnce(settings);
    render(MeshSettings, { writable: false });
    expect((await screen.findByRole('status')).textContent).toContain('Usage unavailable: Unavailable');
  });
});
