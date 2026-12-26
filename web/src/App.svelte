<script lang="ts">
  import { onMount, tick } from 'svelte';
  import Composer from './components/Composer.svelte';
  import GoalReview from './components/GoalReview.svelte';
  import Palette, { type Command } from './components/Palette.svelte';
  import Rail from './components/Rail.svelte';
  import { count, startInbox } from './lib/inbox.svelte';
  import { loadResearch, research } from './lib/research.svelte';
  import { investigationTitle } from './lib/research';
  import { lastProject } from './lib/place';
  import { dropTokenFromUrl, navigate, restorePlace, route, startRouter } from './lib/router.svelte';
  import { href, matchRoute } from './lib/routes';
  import { postJson } from './lib/api';
  import { clearParked } from './lib/assurance';
  import { loadSession, session } from './lib/session.svelte';
  import { canWrite, loadProject, loadSummary, projects, summary, writableProjects } from './lib/site.svelte';
  import { applyTheme, readPreference, savePreference, type ThemePreference } from './lib/theme';
  import Account from './routes/Account.svelte';
  import ComponentsPage from './routes/Components.svelte';
  import Goal from './routes/Goal.svelte';
  import Graph from './routes/Graph.svelte';
  import Home from './routes/Home.svelte';
  import Investigation from './routes/Investigation.svelte';
  import NotFound from './routes/NotFound.svelte';
  import Project from './routes/Project.svelte';
  import Projects from './routes/Projects.svelte';
  import Operations from './routes/Operations.svelte';
  import Research from './routes/Research.svelte';
  import Run from './routes/Run.svelte';
  import Runs from './routes/Runs.svelte';
  import Settings from './routes/Settings.svelte';
  import System from './routes/System.svelte';

  let paletteOpen = $state(false);
  let menu: HTMLDialogElement | undefined = $state();
  let theme = $state<ThemePreference>(readPreference(globalThis.localStorage ?? null));
  let density = $state('comfortable');
  let draft = $state('');
  let reviewOpen = $state(false);
  let reviewText = $state('');
  let composer: HTMLTextAreaElement | undefined = $state();
  const isMac = /Mac|iPhone|iPad/.test(navigator.platform);

  const current = $derived(matchRoute(route.path));
  const activeProject = $derived(
    current.name === 'project' || current.name === 'goal' || current.name === 'investigation' ? current.projectId : null,
  );
  const siteProjects = $derived(summary.value.status === 'ready' ? summary.value.data.projects : []);
  const readOnly = $derived(summary.value.status === 'ready' && !summary.value.data.writes);
  const projectName = $derived(
    activeProject ? (siteProjects.find((p) => p.id === activeProject)?.name ?? activeProject) : null,
  );

  // Commands mirror the rail, plus every loaded project and goal. Goal entries
  // come from journals already read on this visit; nothing is fetched to fill them.
  const commands = $derived.by<Command[]>(() => {
    const list: Command[] = [
      { id: 'home', label: 'Go to Needs you', hint: 'Home', run: () => navigate(href.home()) },
      { id: 'projects', label: 'Go to Projects', run: () => navigate(href.projects()) },
      { id: 'operations', label: 'Open worker activity graph', run: () => navigate(href.operations()) },
      { id: 'runs', label: 'Go to Runs', hint: session.value?.runner_access ? 'Agent · Unattended work' : 'Agent', run: () => navigate(href.runs()) },
      { id: 'research', label: 'Go to Research', run: () => navigate(href.research()) },
      { id: 'system', label: 'Go to System', run: () => navigate(href.system()) },
      { id: 'components', label: 'Go to Components', hint: 'System', run: () => navigate(href.components()) },
      { id: 'settings', label: 'Go to Settings', run: () => navigate(href.settings()) },
    ];
    if (session.value && (session.value.mode !== 'oidc' || session.value.system)) {
      list.push({ id: 'graph', label: 'Explore code relationships', hint: 'System', run: () => navigate(href.graph()) });
    }
    if (canWrite()) list.push({ id: 'new-goal', label: 'Describe a new goal', hint: 'Composer', run: focusComposer });
    for (const project of siteProjects) {
      list.push({ id: `project-${project.id}`, label: `Open ${project.name}`, hint: 'Project', run: () => navigate(href.project(project.id)) });
    }
    for (const [projectId, entry] of Object.entries(projects)) {
      if (entry.status !== 'ready') continue;
      for (const goal of [...entry.data.linked_intents, ...entry.data.standalone_intents].slice(0, 200)) {
        list.push({
          id: `goal-${projectId}-${goal.intent_id}`,
          label: goal.requested_outcome.slice(0, 120),
          hint: entry.data.project.name,
          run: () => navigate(href.goal(projectId, goal.intent_id)),
        });
      }
    }
    if (research.value.status === 'ready') {
      // Investigations are searched by question; "/open" names the action the palette runs.
      for (const project of research.value.data.projects) {
        for (const item of project.investigations.slice(0, 200)) {
          list.push({
            id: `investigation-${project.project_id}-${item.investigation_id}`,
            label: `/open ${investigationTitle(item)}`,
            hint: `Investigation · ${project.project_name}`,
            run: () => navigate(href.investigation(project.project_id, item.investigation_id)),
          });
        }
      }
    }
    list.push(
      { id: 'theme-dark', label: 'Theme: dark', run: () => setTheme('dark') },
      { id: 'theme-light', label: 'Theme: light', run: () => setTheme('light') },
      { id: 'theme-system', label: 'Theme: follow system', run: () => setTheme('system') },
    );
    return list;
  });

  // The investigation index is read when the palette first opens on this visit.
  $effect(() => {
    if (paletteOpen) loadResearch();
  });

  // Each page is titled with its name (WCAG 2.4.2). Needs you keeps the bare brand, so the count in the title stays short.
  const pageName = $derived.by(() => {
    switch (current.name) {
      case 'home':
        return null;
      case 'projects':
        return 'Projects';
      case 'operations':
        return 'Worker activity';
      case 'project':
        return projectName ?? 'Project';
      case 'goal':
        return projectName ? `${projectName} goal` : 'Goal';
      case 'runs':
        return 'Runs';
      case 'run':
        return 'Run';
      case 'research':
        return 'Research';
      case 'investigation':
        return 'Investigation';
      case 'system':
        return 'System';
      case 'graph':
        return 'Code relationships';
      case 'components':
        return 'Components';
      case 'account':
        return 'Security keys';
      case 'settings':
        return 'Settings';
      default:
        return 'Not found';
    }
  });

  // The tab title carries the count, so a background tab still shows it.
  $effect(() => {
    const n = count();
    const brand = pageName ? `${pageName} · ozAGIa` : 'ozAGIa';
    document.title = n ? `(${n}) ${brand}` : brand;
  });

  async function signOut() {
    clearParked();
    const result = await postJson<{ redirect: string }>('/auth/logout', {});
    location.assign(result.redirect || '/');
  }

  function setTheme(value: ThemePreference) {
    theme = value;
    savePreference(value);
  }

  function applyDensity(value: string) {
    density = value;
    if (value === 'compact') document.documentElement.dataset.density = value;
    else delete document.documentElement.dataset.density;
  }

  function setDensity(value: string) {
    applyDensity(value);
    try {
      localStorage.setItem('ozagia.density', value);
    } catch {
      // The choice lasts until the next page load.
    }
  }

  async function focusComposer() {
    await tick();
    composer?.focus();
  }

  function review(text: string) {
    reviewText = text;
    reviewOpen = true;
  }

  function saved(projectId: string, intentId: string) {
    draft = '';
    loadProject(projectId, true);
    loadSummary(true);
    navigate(href.goal(projectId, intentId));
  }

  onMount(() => {
    dropTokenFromUrl();
    applyTheme(theme);
    try {
      if (localStorage.getItem('ozagia.density') === 'compact') applyDensity('compact');
    } catch {
      // Use the default spacing when browser storage is unavailable.
    }
    loadSession();
    loadSummary();
    const stop = startRouter();
    const stopInbox = startInbox((item) => navigate(href.goal(item.project_id, item.intent_id)));
    const media = window.matchMedia?.('(prefers-color-scheme: light)');
    const onScheme = () => theme === 'system' && applyTheme('system');
    media?.addEventListener('change', onScheme);
    return () => {
      stop();
      stopInbox();
      media?.removeEventListener('change', onScheme);
    };
  });

  function typing(target: EventTarget | null): boolean {
    return target instanceof HTMLElement && (target.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(target.tagName));
  }

  function onkeydown(event: KeyboardEvent) {
    if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k') {
      event.preventDefault();
      paletteOpen = !paletteOpen;
    } else if (event.key === '/' && !typing(event.target) && !paletteOpen && !reviewOpen) {
      event.preventDefault();
      paletteOpen = true;
    }
  }

  // After navigation: close the menu, move focus to the new page heading so
  // keyboard and screen reader users land on the content, and restore place.
  let main: HTMLElement | undefined = $state();
  let firstRoute = true;
  $effect(() => {
    void route.path;
    if (menu?.open) menu.close();
    if (firstRoute) {
      firstRoute = false;
      restorePlace();
      return;
    }
    tick().then(() => {
      main?.querySelector<HTMLElement>('h1')?.focus({ preventScroll: true });
      restorePlace();
    });
  });
</script>

{#snippet goalComposer(inline = false)}
  {#if canWrite()}
    <Composer {inline} bind:value={draft} bind:element={composer} onsubmit={review} oncommands={() => (paletteOpen = true)} />
  {/if}
{/snippet}

<svelte:window {onkeydown} />

<a class="skip button" href="#main">Skip to content</a>

<header class="topbar">
  <div class="left">
    <button type="button" class="button menu" data-variant="quiet" aria-haspopup="dialog" onclick={() => menu?.showModal()}>
      Menu
    </button>
    <a class="wordmark" href="/" aria-label="ozAGIa home">
      <svg viewBox="0 0 32 32" aria-hidden="true" focusable="false">
        <circle cx="16" cy="16" r="11" />
        <circle cx="16" cy="16" r="3" />
      </svg>
      <span>oz<strong>AGI</strong>a</span>
    </a>
    {#if projectName}
      <span class="scope" aria-hidden="true">/</span>
      <a class="scope" href={href.project(activeProject as string)}>{projectName}</a>
    {/if}
  </div>
  <div class="tools">
    <button type="button" class="button" data-variant="quiet" onclick={() => (paletteOpen = true)}>
      Commands <kbd class="shortcut">{isMac ? '⌘' : 'Ctrl'} K</kbd>
    </button>
    {#if session.value?.mode === 'oidc' && session.value.principal}
      <details class="user">
        <summary class="button" data-variant="quiet">{session.value.principal.name || session.value.principal.email || 'Signed in'}</summary>
        <div class="menu">
          <p class="who">
            {session.value.principal.email || session.value.principal.subject}
          </p>
          <a class="button" data-variant="quiet" href={href.account()}>Security keys</a>
          <button type="button" class="button" data-variant="quiet" onclick={signOut}>Sign out</button>
        </div>
      </details>
    {/if}
    <a class="button" data-variant="quiet" href={href.settings()}
      aria-current={current.name === 'settings' ? 'page' : undefined}>Settings</a>
  </div>
</header>

<div class="frame">
  <nav class="rail" aria-label="Site">
    <Rail {current} {activeProject} />
  </nav>

  <div class="column">
    {#if readOnly}
      <p class="readonly" role="note">Read-only view. Changes are made from a local workspace.</p>
    {/if}
    <main id="main" tabindex="-1" bind:this={main}>
      {#key route.path}
        {#if current.name === 'home'}
          <Home composer={goalComposer} />
        {:else if current.name === 'projects'}
          <Projects />
        {:else if current.name === 'operations'}
          <Operations />
        {:else if current.name === 'project'}
          <Project projectId={current.projectId} oncompose={focusComposer} />
        {:else if current.name === 'goal'}
          <Goal
            projectId={current.projectId}
            intentId={current.intentId}
            lens={current.lens}
            investigationId={current.investigationId}
            view={current.view}
          />
        {:else if current.name === 'runs'}
          <Runs goal={current.goal} />
        {:else if current.name === 'run'}
          <Run session={current.session} />
        {:else if current.name === 'research'}
          <Research />
        {:else if current.name === 'investigation'}
          <Investigation projectId={current.projectId} investigationId={current.investigationId} view={current.view} />
        {:else if current.name === 'system'}
          <System />
        {:else if current.name === 'graph'}
          <Graph />
        {:else if current.name === 'components'}
          <ComponentsPage />
        {:else if current.name === 'account'}
          <Account />
        {:else if current.name === 'settings'}
          <Settings area={current.area} {theme} {density} ontheme={setTheme} ondensity={setDensity} />
        {:else}
          <NotFound />
        {/if}
      {/key}
    </main>
    {#if current.name !== 'home' && canWrite()}
      <div class="dock">
        {@render goalComposer()}
      </div>
    {/if}
  </div>
</div>

<dialog bind:this={menu} class="sheet" aria-label="Site menu">
  <nav aria-label="Site">
    <Rail {current} {activeProject} />
  </nav>
  <form method="dialog"><button class="button" type="submit">Close menu</button></form>
</dialog>

<Palette bind:open={paletteOpen} {commands} />

{#if canWrite()}
  <GoalReview
    bind:open={reviewOpen}
    bind:outcome={reviewText}
    projects={writableProjects()}
    defaultProject={activeProject ?? lastProject()}
    onsaved={saved}
  />
{/if}

<style>
  .skip {
    position: absolute;
    left: var(--space-2);
    top: -4rem;
    z-index: 50;
  }

  .skip:focus {
    top: var(--space-2);
  }

  .topbar {
    position: sticky;
    top: 0;
    z-index: 10;
    height: var(--topbar-height);
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--space-4);
    padding: 0 var(--space-4);
    background: var(--color-bg);
    border-bottom: 1px solid var(--color-border);
  }

  .left {
    display: flex;
    align-items: center;
    gap: var(--space-3);
    min-width: 0;
  }

  .menu {
    display: none;
  }

  .wordmark {
    display: inline-flex;
    align-items: center;
    gap: var(--space-2);
    flex-shrink: 0;
    text-decoration: none;
    font-size: var(--text-lg);
    letter-spacing: 0.01em;
  }

  .wordmark svg {
    width: 1.5rem;
    height: 1.5rem;
  }

  .wordmark circle:first-child {
    fill: none;
    stroke: var(--color-brand);
    stroke-width: 4;
  }

  .wordmark circle:last-child {
    fill: var(--color-act);
  }

  .wordmark strong {
    color: var(--color-brand);
    font-weight: 700;
  }

  .scope {
    color: var(--color-text-muted);
    text-decoration: none;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }

  a.scope:hover {
    color: var(--color-text);
    text-decoration: underline;
  }

  .tools {
    display: flex;
    align-items: center;
    gap: var(--space-2);
    flex-shrink: 0;
  }

  .user {
    position: relative;
  }

  .user summary {
    list-style: none;
    display: block;
    max-width: 10rem;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .user summary::-webkit-details-marker {
    display: none;
  }

  .user .menu {
    position: absolute;
    right: 0;
    top: calc(100% + var(--space-1));
    z-index: 20;
    display: grid;
    gap: var(--space-1);
    min-width: 14rem;
    padding: var(--space-2);
    border: 1px solid var(--color-border-strong);
    border-radius: var(--radius-md);
    background: var(--color-surface-raised);
    box-shadow: var(--shadow-raised);
  }

  .who {
    font-size: var(--text-sm);
    color: var(--color-text-muted);
    padding: 0 var(--space-2);
    overflow-wrap: anywhere;
  }

  .frame {
    display: grid;
    grid-template-columns: var(--rail-width) minmax(0, 1fr);
    min-height: calc(100vh - var(--topbar-height));
  }

  .rail {
    border-right: 1px solid var(--color-border);
    padding: var(--space-4) var(--space-3);
    position: sticky;
    top: var(--topbar-height);
    align-self: start;
    max-height: calc(100vh - var(--topbar-height));
    overflow-y: auto;
  }

  .column {
    display: flex;
    flex-direction: column;
    min-width: 0;
  }

  .readonly {
    padding: var(--space-2) var(--space-5);
    border-bottom: 1px solid var(--color-border);
    color: var(--color-text-muted);
    font-size: var(--text-sm);
  }

  main {
    flex: 1;
    padding: var(--space-5);
    min-width: 0;
    max-width: 72rem;
    width: 100%;
  }

  main:focus {
    box-shadow: none;
  }

  .dock {
    position: sticky;
    bottom: 0;
    z-index: 5;
  }

  .sheet {
    margin: 0;
    height: 100vh;
    max-height: 100vh;
    width: min(20rem, 85vw);
    padding: var(--space-4) var(--space-3);
    border: none;
    border-right: 1px solid var(--color-border);
    background: var(--color-bg);
    color: var(--color-text);
  }

  .sheet::backdrop {
    background: var(--color-scrim);
  }

  .sheet form {
    margin-top: var(--space-4);
  }

  @media (max-width: 48rem) {
    .menu {
      display: inline-flex;
    }

    .frame {
      grid-template-columns: minmax(0, 1fr);
    }

    .rail {
      display: none;
    }

    main {
      padding: var(--space-4);
    }
  }

  @media (max-width: 30rem) {
    .topbar {
      padding: 0 var(--space-3);
      gap: var(--space-2);
    }

    .shortcut,
    .scope,
    .wordmark span {
      display: none;
    }

    .user summary {
      max-width: 4.5rem;
    }
  }
</style>
