/**
 * A small history router. Every view has a stable URL; the console serves the
 * app for any page path, so deep links and refresh work.
 *
 * Paths that belong to the server (/api, /classic, /assets) always load
 * normally and are never intercepted.
 */
import { savedScroll, saveScroll } from './place';

const SERVER_PATHS = /^\/(?:api|classic|assets)(?:\/|$)/;

export const route = $state({ path: location.pathname });

export function isAppPath(url: URL): boolean {
  return url.origin === location.origin && !SERVER_PATHS.test(url.pathname);
}

export function navigate(path: string, { replace = false } = {}): void {
  const url = new URL(path, location.origin);
  if (!isAppPath(url)) {
    location.assign(url);
    return;
  }
  saveScroll(route.path, scrollY);
  if (replace) history.replaceState(null, '', url);
  else history.pushState(null, '', url);
  route.path = url.pathname;
}

/**
 * Return to the saved scroll position for the current URL. Pages that load
 * data call this again once their content is in place.
 */
export function restorePlace(): void {
  const y = savedScroll(route.path);
  requestAnimationFrame(() => scrollTo({ top: y }));
}

/** Remove a one-time ?token= from the address bar once the cookie is set. */
export function dropTokenFromUrl(): void {
  const url = new URL(location.href);
  if (!url.searchParams.has('token')) return;
  url.searchParams.delete('token');
  history.replaceState(null, '', url);
}

export function startRouter(): () => void {
  history.scrollRestoration = 'manual';
  const onPop = () => {
    saveScroll(route.path, scrollY);
    route.path = location.pathname;
  };
  const onClick = (event: MouseEvent) => {
    if (event.defaultPrevented || event.button !== 0) return;
    if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    const anchor = (event.target as Element | null)?.closest?.('a[href]');
    if (!(anchor instanceof HTMLAnchorElement) || anchor.target || anchor.hasAttribute('download')) return;
    const url = new URL(anchor.href);
    if (!isAppPath(url) || (url.pathname === location.pathname && url.hash)) return;
    event.preventDefault();
    navigate(url.pathname + url.search + url.hash);
  };
  const onHide = () => saveScroll(route.path, scrollY);
  addEventListener('popstate', onPop);
  addEventListener('pagehide', onHide);
  document.addEventListener('click', onClick);
  return () => {
    removeEventListener('popstate', onPop);
    removeEventListener('pagehide', onHide);
    document.removeEventListener('click', onClick);
  };
}
