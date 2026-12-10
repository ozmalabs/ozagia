<script lang="ts">
  import { onMount } from 'svelte';
  import Alert from '../components/Alert.svelte';
  import { describeError, getJson, postJson } from '../lib/api';
  import { REFUSAL_TEXT } from '../lib/assurance';
  import { session } from '../lib/session.svelte';
  import type { SecurityKey, SecurityKeysView } from '../lib/types';
  import { physicalAssertion, registerSecurityKey } from '../lib/webauthn';

  /**
   * The signed-in person's security keys. Physical approval on decisions,
   * evidence and policy changes needs one of them. Adding or removing a key
   * needs a fresh sign-in first, so a stolen session cannot change them.
   */
  let view = $state<SecurityKeysView | null>(null);
  let loadError = $state<string | null>(null);
  let label = $state('');
  let busy = $state(false);
  let notice = $state<string | null>(null);
  let failure = $state<string | null>(null);

  const signedIn = $derived(session.value?.mode === 'oidc');
  const full = $derived(view ? view.credentials.length >= view.max_credentials : false);
  const unavailable = $derived(view?.physical.reason ? (REFUSAL_TEXT[view.physical.reason] ?? 'Physical approval is not available here.') : null);

  async function load(): Promise<void> {
    try {
      view = await getJson<SecurityKeysView>('/api/webauthn/credentials');
      loadError = null;
    } catch (error) {
      view = null;
      loadError = describeError(error);
    }
  }

  /** Send the person to sign in again; the page returns here, and the step can then be taken. */
  async function signInAgain(digest: string): Promise<void> {
    const reply = await postJson<{ login_url: string }>('/api/assurance/reauth', {
      binding_digest: digest,
      return: '/account',
    });
    location.assign(reply.login_url);
    await new Promise<void>(() => {});
  }

  async function add(event: SubmitEvent): Promise<void> {
    event.preventDefault();
    notice = failure = null;
    busy = true;
    try {
      const binding = await getJson<{ binding_digest: string; reauth_ready: boolean }>('/api/webauthn/binding', {
        purpose: 'register',
      });
      if (!binding.reauth_ready) {
        await signInAgain(binding.binding_digest);
        return;
      }
      // With a key already registered, one of them approves the new one first.
      const approval = view?.credentials.length ? await physicalAssertion(binding.binding_digest) : undefined;
      const saved = await registerSecurityKey(label.trim() || undefined, approval);
      label = '';
      notice = `Added ${saved.label}.`;
      await load();
    } catch (error) {
      failure = describeError(error);
    } finally {
      busy = false;
    }
  }

  async function remove(key: SecurityKey): Promise<void> {
    notice = failure = null;
    busy = true;
    try {
      const binding = await getJson<{ binding_digest: string; reauth_ready: boolean }>('/api/webauthn/binding', {
        purpose: 'remove',
        credential_id: key.credential_id,
      });
      if (!binding.reauth_ready) {
        await signInAgain(binding.binding_digest);
        return;
      }
      // Any registered key, including this one, approves its removal.
      const approval = await physicalAssertion(binding.binding_digest);
      await postJson('/api/webauthn/credentials/remove', { credential_id: key.credential_id, webauthn: approval });
      notice = `Removed ${key.label}.`;
      await load();
    } catch (error) {
      failure = describeError(error);
    } finally {
      busy = false;
    }
  }

  function when(ms: number | null): string {
    return ms ? new Date(ms).toLocaleDateString() : 'never';
  }

  onMount(load);
</script>

<header class="head">
  <h1 tabindex="-1">Security keys</h1>
</header>

<p class="muted">
  Physical approval asks for one of these keys on decisions, evidence and policy changes. Any WebAuthn key or device
  that verifies you (with a PIN, fingerprint or similar) works. Adding or removing a key needs a fresh sign-in, and once
  you have a key, one of your keys must approve the change too. If you lose every key, ask the console's owner to
  remove them.
</p>

{#if loadError}
  <Alert urgent title="Security keys could not be read">
    <p>{loadError}</p>
  </Alert>
{:else if view}
  {#if unavailable}
    <Alert title="Physical approval is not available on this console">
      <p>{unavailable}</p>
    </Alert>
  {/if}

  {#if view.credentials.length}
    <ul class="keys" aria-label="Your security keys">
      {#each view.credentials as key (key.credential_id)}
        <li>
          <span class="name">{key.label}</span>
          <span class="meta">added {when(key.created_at)}, last used {when(key.last_used_at)}</span>
          <button type="button" class="button" data-variant="quiet" disabled={busy || !signedIn} onclick={() => remove(key)}>
            Remove {key.label}
          </button>
        </li>
      {/each}
    </ul>
  {:else}
    <p class="muted">No security keys yet. Physical approval needs at least one.</p>
  {/if}

  <form class="add" onsubmit={add}>
    <label for="key-label">Label <span class="hint">optional</span></label>
    <input id="key-label" maxlength="64" bind:value={label} disabled={busy || !signedIn || full || !!unavailable} />
    <button type="submit" class="button" data-variant="act" disabled={busy || !signedIn || full || !!unavailable}>
      {busy ? 'Waiting for the security key…' : 'Add a security key'}
    </button>
    {#if full}
      <p class="hint">An account can register at most {view.max_credentials} security keys.</p>
    {/if}
  </form>
{:else}
  <p class="muted" aria-busy="true">Reading your security keys…</p>
{/if}

{#if notice}<p role="status">{notice}</p>{/if}
{#if failure}<p class="problem" role="alert">{failure}</p>{/if}

<style>
  .keys {
    list-style: none;
    margin: var(--space-3) 0;
    padding: 0;
    display: grid;
    gap: var(--space-2);
  }

  .keys li {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--space-2) var(--space-3);
  }

  .name {
    font-weight: 600;
  }

  .meta {
    color: var(--color-text-muted);
    font-size: var(--text-sm);
  }

  .add {
    display: grid;
    gap: var(--space-2);
    max-width: 28rem;
    margin-top: var(--space-4);
  }
</style>
