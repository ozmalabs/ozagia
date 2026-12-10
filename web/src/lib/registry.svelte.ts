/** The owner project registry, for administration only. */
import { getJson } from './api';
import type { RegistryRow } from '../components/ops/ProjectAdmin.svelte';

export const registry = $state<{ rows: RegistryRow[] | null; managed: boolean }>({ rows: null, managed: false });

export async function loadRegistry(): Promise<void> {
  try {
    const data = await getJson<{ projects: RegistryRow[] }>('/api/project-registry');
    registry.rows = data.projects;
    registry.managed = true;
  } catch {
    // Not managed here: --project overrides are active, or the console is remote.
    registry.rows = null;
    registry.managed = false;
  }
}
