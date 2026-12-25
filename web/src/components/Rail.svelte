<script lang="ts">
  import { href, section, type Route } from '../lib/routes';
  import { count } from '../lib/inbox.svelte';
  import { summary } from '../lib/site.svelte';
  import { session } from '../lib/session.svelte';

  let { current, activeProject = null }: { current: Route; activeProject?: string | null } = $props();
  const active = $derived(section(current));
  const runsHint = $props.id();
</script>

<ul class="sections">
  <li>
    <a href={href.home()} aria-current={active === 'home' ? 'page' : undefined}>
      Needs you
      {#if count()}<span class="badge num" aria-hidden="true">{count()}</span><span class="visually-hidden"
          >, {count()} {count() === 1 ? 'item' : 'items'}</span
        >{/if}
    </a>
  </li>
  <li>
    <a href={href.projects()} aria-current={current.name === 'projects' ? 'page' : undefined}>Projects</a>
    {#if summary.value.status === 'ready' && summary.value.data.projects.length}
      <ul class="projects" aria-label="Projects">
        {#each summary.value.data.projects as project (project.id)}
          <li>
            <a
              href={href.project(project.id)}
              aria-current={activeProject === project.id ? (current.name === 'project' ? 'page' : 'location') : undefined}
            >
              <span class="name">{project.name}</span>
              {#if project.journal === 'absent'}<span class="note">no journal</span>{/if}
              {#if project.journal === 'unavailable'}<span class="note warn">unavailable</span>{/if}
            </a>
          </li>
        {/each}
      </ul>
    {/if}
  </li>
  <li><a href={href.runs()} aria-current={active === 'runs' ? 'page' : undefined}
    aria-describedby={session.value?.runner_access ? runsHint : undefined}>Runs
    {#if session.value?.runner_access}<span id={runsHint} class="note" aria-hidden="true">Unattended work</span>{/if}
  </a></li>
  <li><a href={href.research()} aria-current={active === 'research' ? 'page' : undefined}>Research</a></li>
  <li><a href={href.system()} aria-current={active === 'system' ? 'page' : undefined}>System</a></li>
</ul>

<style>
  ul {
    margin: 0;
    padding: 0;
    display: grid;
    gap: var(--space-1);
  }

  li {
    list-style: none;
  }

  a {
    display: flex;
    align-items: baseline;
    justify-content: space-between;
    gap: var(--space-2);
    padding: var(--space-2) var(--space-3);
    border-radius: var(--radius-sm);
    color: var(--color-text-muted);
    text-decoration: none;
  }

  a:hover {
    color: var(--color-text);
    background: var(--color-surface);
  }

  a[aria-current='page'] {
    color: var(--color-text);
    background: var(--color-surface-raised);
    font-weight: 600;
  }

  a[aria-current='location'] {
    color: var(--color-text);
  }

  @media (forced-colors: active) {
    a[aria-current='page'] {
      outline: 2px solid CanvasText;
      outline-offset: -2px;
    }
  }

  .projects {
    margin: var(--space-1) 0 var(--space-2) var(--space-3);
    padding-left: var(--space-2);
    border-left: 1px solid var(--color-border);
  }

  .projects a {
    padding-block: var(--space-1);
    font-size: var(--text-sm);
  }

  .name {
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .note {
    flex-shrink: 0;
    font-size: var(--text-xs);
    color: var(--color-text-ambient);
  }

  .note.warn {
    color: var(--color-danger);
  }

  .badge {
    min-width: 1.5rem;
    padding: 0 var(--space-2);
    border-radius: 999px;
    background: var(--color-act);
    color: var(--color-act-contrast);
    font-size: var(--text-xs);
    font-weight: 700;
    text-align: center;
    line-height: 1.5rem;
  }

</style>
