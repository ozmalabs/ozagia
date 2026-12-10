<script lang="ts">
  import { onMount } from 'svelte';
  import Palette, { type Command } from './components/Palette.svelte';
  import ComponentsPage from './routes/Components.svelte';
  import Home from './routes/Home.svelte';
  import NotFound from './routes/NotFound.svelte';
  import { dropTokenFromUrl, navigate, route, startRouter } from './lib/router.svelte';
  import { applyTheme, readPreference, savePreference, type ThemePreference } from './lib/theme';

  let paletteOpen = $state(false);
  let theme = $state<ThemePreference>(readPreference(globalThis.localStorage ?? null));
  const isMac = /Mac|iPhone|iPad/.test(navigator.platform);

  const NAV = [
    { path: '/', label: 'Home' },
    { path: '/system/components', label: 'Components' },
  ];

  const commands: Command[] = [
    { id: 'home', label: 'Go to Home', hint: 'Needs you', run: () => navigate('/') },
    { id: 'components', label: 'Go to Components', hint: 'System', run: () => navigate('/system/components') },
    { id: 'classic', label: 'Open classic console', hint: 'All current views', run: () => location.assign('/classic') },
    { id: 'theme-dark', label: 'Theme: dark', run: () => setTheme('dark') },
    { id: 'theme-light', label: 'Theme: light', run: () => setTheme('light') },
    { id: 'theme-system', label: 'Theme: follow system', run: () => setTheme('system') },
  ];

  function setTheme(value: ThemePreference) {
    theme = value;
    savePreference(value);
  }

  onMount(() => {
    dropTokenFromUrl();
    applyTheme(theme);
    const stop = startRouter();
    const media = window.matchMedia?.('(prefers-color-scheme: light)');
    const onScheme = () => theme === 'system' && applyTheme('system');
    media?.addEventListener('change', onScheme);
    return () => {
      stop();
      media?.removeEventListener('change', onScheme);
    };
  });

  function onkeydown(event: KeyboardEvent) {
    if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k') {
      event.preventDefault();
      paletteOpen = !paletteOpen;
    }
  }

  // Move focus to the page heading after navigation so keyboard and screen
  // reader users land on the new content.
  let main: HTMLElement | undefined = $state();
  let firstRoute = true;
  $effect(() => {
    void route.path;
    if (firstRoute) {
      firstRoute = false;
      return;
    }
    queueMicrotask(() => main?.querySelector<HTMLElement>('h1')?.focus());
  });

  const page = $derived(
    route.path === '/' ? Home : route.path === '/system/components' ? ComponentsPage : NotFound,
  );
</script>

<svelte:window {onkeydown} />

<a class="skip button" href="#main">Skip to content</a>

<header class="topbar">
  <a class="wordmark" href="/" aria-label="ozAGIa home">
    <svg viewBox="0 0 32 32" aria-hidden="true" focusable="false">
      <circle cx="16" cy="16" r="11" />
      <circle cx="16" cy="16" r="3" />
    </svg>
    <span>oz<strong>AGI</strong>a</span>
  </a>
  <div class="tools">
    <button type="button" class="button" data-variant="quiet" onclick={() => (paletteOpen = true)}>
      Commands <kbd class="shortcut">{isMac ? '⌘' : 'Ctrl'} K</kbd>
    </button>
    <label class="theme">
      <span class="visually-hidden">Theme</span>
      <select value={theme} onchange={(e) => setTheme(e.currentTarget.value as ThemePreference)}>
        <option value="dark">Dark</option>
        <option value="light">Light</option>
        <option value="system">System</option>
      </select>
    </label>
  </div>
</header>

<div class="frame">
  <nav class="rail" aria-label="Site">
    <ul>
      {#each NAV as item (item.path)}
        <li>
          <a href={item.path} aria-current={route.path === item.path ? 'page' : undefined}>{item.label}</a>
        </li>
      {/each}
    </ul>
    <p class="classic"><a href="/classic">Classic console</a></p>
  </nav>

  <main id="main" tabindex="-1" bind:this={main}>
    {#key route.path}
      {@const Page = page}
      <Page />
    {/key}
  </main>
</div>

<Palette bind:open={paletteOpen} {commands} />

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

  .wordmark {
    display: inline-flex;
    align-items: center;
    gap: var(--space-2);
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

  .tools {
    display: flex;
    align-items: center;
    gap: var(--space-2);
  }

  .frame {
    display: grid;
    grid-template-columns: var(--rail-width) minmax(0, 1fr);
    min-height: calc(100vh - var(--topbar-height));
  }

  .rail {
    border-right: 1px solid var(--color-border);
    padding: var(--space-4) var(--space-3);
    display: flex;
    flex-direction: column;
    justify-content: space-between;
  }

  .rail ul {
    margin: 0;
    padding: 0;
    display: grid;
    gap: var(--space-1);
  }

  .rail li {
    list-style: none;
  }

  .rail a {
    display: block;
    padding: var(--space-2) var(--space-3);
    border-radius: var(--radius-sm);
    color: var(--color-text-muted);
    text-decoration: none;
  }

  .rail a:hover {
    color: var(--color-text);
    background: var(--color-surface);
  }

  .rail a[aria-current='page'] {
    color: var(--color-text);
    background: var(--color-surface-raised);
    font-weight: 600;
  }

  .classic a {
    font-size: var(--text-sm);
  }

  main {
    padding: var(--space-5);
    min-width: 0;
  }

  main:focus {
    box-shadow: none;
  }

  @media (max-width: 30rem) {
    .topbar {
      padding: 0 var(--space-3);
      gap: var(--space-2);
    }

    .shortcut {
      display: none;
    }
  }

  @media (max-width: 48rem) {
    .frame {
      grid-template-columns: minmax(0, 1fr);
    }

    .rail {
      border-right: none;
      border-bottom: 1px solid var(--color-border);
      padding: var(--space-2) var(--space-3);
      flex-direction: row;
      align-items: center;
      gap: var(--space-3);
      overflow-x: auto;
    }

    .rail ul {
      grid-auto-flow: column;
    }

    main {
      padding: var(--space-4);
    }
  }
</style>
