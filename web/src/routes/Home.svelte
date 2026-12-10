<script lang="ts">
  import Alert from '../components/Alert.svelte';
  import Chip from '../components/Chip.svelte';
  import EmptyState from '../components/EmptyState.svelte';
  import InboxItem from '../components/InboxItem.svelte';
  import Row from '../components/Row.svelte';
  import { relativeTime } from '../lib/format';
  import { inbox, loadInbox, notificationsSupported, setNotify } from '../lib/inbox.svelte';
  import { href } from '../lib/routes';
  import { session } from '../lib/session.svelte';

  const data = $derived(inbox.value.status === 'ready' ? inbox.value.data : null);
  const problems = $derived(data?.sources.filter((s) => s.affects_answer) ?? []);
</script>

<h1 tabindex="-1">Needs you</h1>

<!-- Announces items that arrive while the page is open, without moving focus. -->
<p class="visually-hidden" role="status" aria-live="polite">{inbox.announcement}</p>

{#each problems as source (source.project_id)}
  <Alert title="{source.name}: this list may be incomplete">
    <p>
      {source.state === 'unavailable' ? 'Its journal could not be read.' : (source.detail ?? 'Part of its journal was not read.')}
    </p>
  </Alert>
{/each}

{#if session.value?.mode === 'oidc' && Object.keys(session.value.roles).length === 0 && !session.value.system}
  <EmptyState title="You have no project access yet">
    <p>
      You are signed in, but no project has been shared with you. Ask a project owner to grant you a role. They will
      need your account ID:
    </p>
    <p><code class="id">{session.value.principal?.subject}</code></p>
  </EmptyState>
{:else if inbox.value.status === 'error'}
  <Alert urgent title="What needs you could not be read">
    <p>{inbox.value.message}</p>
  </Alert>
  <p><button type="button" class="button" onclick={loadInbox}>Try again</button></p>
{:else if !data}
  <p class="muted" aria-busy="true">Reading journals…</p>
{:else}
  {#if data.items.length}
    <ul class="list" aria-label="Items that need you, most urgent first">
      {#each data.items as item (item.id)}
        <InboxItem {item} />
      {/each}
    </ul>
  {:else}
    <EmptyState title="Nothing needs you">
      <p>
        {data.running.length
          ? 'Work is running. Anything that needs a decision or fails will appear here.'
          : 'No decisions, failures or stale work across your projects.'}
      </p>
    </EmptyState>
  {/if}

  {#if data.unlinked_decisions}
    <p class="muted">
      {data.unlinked_decisions} goal{data.unlinked_decisions === 1 ? '' : 's'} not linked to any project
      {data.unlinked_decisions === 1 ? 'is' : 'are'} also waiting for a decision. Link
      {data.unlinked_decisions === 1 ? 'it' : 'them'} from a project page to see
      {data.unlinked_decisions === 1 ? 'it' : 'them'} here.
    </p>
  {/if}

  {#if data.running.length}
    <section aria-labelledby="home-running">
      <h2 id="home-running">Running <span class="count num">{data.running.length}</span></h2>
      <ul class="list">
        {#each data.running as run (run.attempt_id)}
          <Row title={run.title} href={href.goal(run.project_id, run.intent_id)}>
            {#snippet meta()}
              {run.worker_ref ?? 'Manual attempt'}{#if run.started_at}{' · started '}{relativeTime(run.started_at)}{/if}
            {/snippet}
            {#snippet status()}<Chip label="Running" tone="running" />{/snippet}
          </Row>
        {/each}
      </ul>
    </section>
  {/if}

  {#if data.snoozed.length}
    <details class="snoozed">
      <summary>Snoozed <span class="num">({data.snoozed.reduce((n, i) => n + i.members.length, 0)})</span></summary>
      <ul class="list">
        {#each data.snoozed as item (item.id)}
          <InboxItem {item} snoozed />
        {/each}
      </ul>
    </details>
  {/if}

  <footer class="settings">
    {#if data.personal && notificationsSupported()}
      <label>
        <input type="checkbox" checked={inbox.notify} onchange={(e) => setNotify(e.currentTarget.checked)} />
        Notify me on this device when a new decision needs me
      </label>
    {/if}
    <p class="muted">
      Listed from project-linked goals: decisions, failed work, blocked operations and stale work. Tracker drafts and
      research contradictions are not listed yet.
    </p>
  </footer>
{/if}

<style>
  .list {
    margin: var(--space-4) 0 0;
    padding: 0;
    border: 1px solid var(--color-border);
    border-radius: var(--radius-md);
  }

  section,
  .snoozed {
    margin-top: var(--space-5);
    display: grid;
    gap: var(--space-3);
  }

  .count {
    color: var(--color-text-muted);
    font-weight: 400;
    margin-left: var(--space-1);
  }

  summary {
    cursor: pointer;
    color: var(--color-text-muted);
  }

  .muted {
    color: var(--color-text-muted);
    margin-top: var(--space-4);
    font-size: var(--text-sm);
  }

  .settings {
    margin-top: var(--space-6);
    padding-top: var(--space-4);
    border-top: 1px solid var(--color-border);
    font-size: var(--text-sm);
  }

  .settings label {
    display: flex;
    gap: var(--space-2);
    align-items: center;
  }

  .settings input {
    min-height: auto;
  }
</style>
