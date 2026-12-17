/** Who is signed in, their roles, and the CSRF token for writes. */
import { getJson, setCsrf } from './api';
import { setParkedPrincipal } from './assurance';

export interface SessionInfo {
  mode: 'token' | 'oidc' | 'public' | 'anonymous';
  signed_in: boolean;
  principal: { issuer: string; subject: string; name: string; email: string } | null;
  roles: Record<string, 'viewer' | 'contributor' | 'approver' | 'owner'>;
  system: boolean;
  runner_access?: boolean;
  writes: boolean;
  csrf: string | null;
  signin: boolean;
}

export const session = $state<{ value: SessionInfo | null }>({ value: null });

const RANK = { viewer: 0, contributor: 1, approver: 2, owner: 3 } as const;

export async function loadSession(): Promise<void> {
  try {
    const info = await getJson<SessionInfo>('/api/session');
    session.value = info;
    setCsrf(info.csrf);
    setParkedPrincipal(info.principal ? `${info.principal.issuer} ${info.principal.subject}` : '');
  } catch {
    session.value = null;
    setParkedPrincipal('');
  }
}

/** Whether the signed-in person can make changes needing `role` on the project. */
export function allows(projectId: string, role: keyof typeof RANK = 'contributor'): boolean {
  const info = session.value;
  if (!info || !info.writes) return false;
  const have = info.roles[projectId];
  return have !== undefined && RANK[have] >= RANK[role];
}

export function hasSystem(): boolean {
  return !!session.value?.system;
}
