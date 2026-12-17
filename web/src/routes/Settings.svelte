<script lang="ts">
  import { inbox, notificationsSupported, setNotify } from '../lib/inbox.svelte';
  import { href } from '../lib/routes';
  import { session } from '../lib/session.svelte';
  import type { ThemePreference } from '../lib/theme';
  import OperatorSettings from '../components/OperatorSettings.svelte';
  import { readRunTimeout, saveRunTimeout } from '../lib/run-preferences';
  import { FOLLOW_UP_TIMEOUT_MAX_S, timeoutText } from '../lib/runs';

  let { area, theme, density, ontheme, ondensity }: {
    area: 'personal' | 'system' | 'inference';
    theme: ThemePreference;
    density: string;
    ontheme: (value: ThemePreference) => void;
    ondensity: (value: string) => void;
  } = $props();
  let notificationPending = $state(false);
  let notificationMessage = $state('');
  let timeout = $state<number | undefined>(readRunTimeout());
  let timeoutMessage = $state('');
  const personal = $derived(inbox.value.status === 'ready' && inbox.value.data.personal);

  function saveTimeout(event: SubmitEvent) {
    event.preventDefault();
    try {
      saveRunTimeout(timeout ?? 0);
      timeoutMessage = 'Saved in this browser.';
    } catch (failure) {
      timeoutMessage = failure instanceof RangeError ? failure.message : 'This browser could not save the preference.';
    }
  }

  async function changeNotifications(checkbox: HTMLInputElement) {
    const enabled = checkbox.checked;
    notificationPending = true;
    notificationMessage = '';
    try {
      if (!(await setNotify(enabled)) && enabled) {
        notificationMessage = 'Notifications are off. To enable them, allow notifications in your browser’s site settings.';
      }
    } catch {
      notificationMessage = 'The browser could not change notification permission.';
    } finally {
      checkbox.checked = inbox.notify;
      notificationPending = false;
    }
  }
</script>

<h1 tabindex="-1">{area === 'inference' ? 'Inference' : area === 'system' ? 'Deployment details' : 'Settings'}</h1>
<nav aria-label="Settings sections">
  <a href={href.settings()} aria-current={area === 'personal' ? 'page' : undefined}>Personal</a>
  {#if session.value?.system || area !== 'personal'}
    <a href={href.system()}>System</a>
    <a href={href.inference()} aria-current={area === 'inference' ? 'page' : undefined}>Inference</a>
  {/if}
</nav>
{#if area !== 'personal'}
  <OperatorSettings {area} />
{:else}
<p class="intro">Appearance and notification preferences are saved in this browser.</p>

<section aria-labelledby="appearance-title">
  <h2 id="appearance-title">Appearance</h2>
  <label for="settings-theme">Theme</label>
  <select id="settings-theme" value={theme} onchange={(event) => ontheme(event.currentTarget.value as ThemePreference)}>
    <option value="dark">Dark</option>
    <option value="light">Light</option>
    <option value="system">Follow system</option>
  </select>
  <label for="settings-density">Spacing</label>
  <select id="settings-density" value={density} onchange={(event) => ondensity(event.currentTarget.value)}>
    <option value="comfortable">Comfortable</option>
    <option value="compact">Compact</option>
  </select>
</section>

<section aria-labelledby="notifications-title">
  <h2 id="notifications-title">Notifications</h2>
  {#if personal && notificationsSupported()}
    <label class="checkbox">
      <input type="checkbox" checked={inbox.notify} disabled={notificationPending}
        onchange={(event) => changeNotifications(event.currentTarget)} />
      Notify me when an urgent decision needs me
    </label>
    <p>Notifications are only delivered while Ozagia is open in this browser.</p>
    <p role="status">{notificationMessage}</p>
  {:else if !notificationsSupported()}
    <p>This browser does not provide site notifications here.</p>
  {:else if inbox.value.status === 'idle' || inbox.value.status === 'loading'}
    <p aria-busy="true">Checking notification availability…</p>
  {:else}
    <p>Personal notifications are unavailable for this console session.</p>
  {/if}
</section>

{#if session.value?.mode === 'oidc' && session.value.principal}
  <section aria-labelledby="account-title">
    <h2 id="account-title">Account</h2>
    <a href={href.account()}>Manage security keys</a>
  </section>
{/if}
<section aria-labelledby="run-default-title">
  <h2 id="run-default-title">Run defaults</h2>
  <p>This browser uses this time limit for new runs and follow-ups. You can override it before sending.</p>
  <form onsubmit={saveTimeout}>
    <label for="settings-timeout">Default time limit (seconds)</label>
    <input id="settings-timeout" type="number" min="1" max={FOLLOW_UP_TIMEOUT_MAX_S} required bind:value={timeout}
      oninput={() => (timeoutMessage = '')} />
    {#if timeout}<span>{timeoutText(timeout)}</span>{/if}
    <button class="button" type="submit">Save run default</button>
  </form>
  <p role="status">{timeoutMessage}</p>
</section>
{/if}

<style>
  nav { display: flex; flex-wrap: wrap; gap: var(--space-3); margin-top: var(--space-3); }
  nav a[aria-current] { font-weight: 700; }
  form { display: flex; flex-wrap: wrap; align-items: center; gap: var(--space-2); }
  .intro, section p {
    color: var(--color-text-muted);
  }

  .intro {
    margin-top: var(--space-2);
  }

  section {
    display: grid;
    justify-items: start;
    gap: var(--space-2);
    margin-top: var(--space-5);
    padding-top: var(--space-4);
    border-top: 1px solid var(--color-border);
  }

  select {
    min-width: 10rem;
    margin-bottom: var(--space-2);
  }

  .checkbox {
    display: flex;
    gap: var(--space-2);
    align-items: baseline;
  }

  .checkbox input {
    min-height: auto;
  }
</style>
