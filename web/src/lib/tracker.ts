/**
 * Tracker links are actionable only for HTTPS GitHub issue/PR and Jira Cloud
 * browse URLs, the same rules as the classic console. Anything else is shown
 * as text, with no link or tab stop.
 */
export function trackerUrl(value: unknown, provider: string, { comment = false } = {}): URL | null {
  // Reject browser-normalised forms: slash, backslash and whitespace tricks.
  if (typeof value !== 'string' || !/^https:\/\/[^/?#]/i.test(value) || /[\s\x00-\x1f\x7f-\x9f\\]/.test(value)) return null;
  let url: URL;
  try {
    url = new URL(value);
  } catch {
    return null;
  }
  if (url.protocol !== 'https:' || !url.hostname || url.username || url.password) return null;
  if (/^https:\/\/[^/?#]*@/i.test(value) || (!comment && /[?#]/.test(value))) return null;
  if (provider === 'github') {
    if (url.host !== 'github.com' || !/^\/[\w.-]+\/[\w.-]+\/(issues|pull)\/[1-9]\d*\/?$/.test(url.pathname)) return null;
  } else if (provider === 'jira') {
    if (!/^[a-z0-9-]+\.atlassian\.net$/.test(url.host) || !/^\/browse\/[A-Z][A-Z0-9_]*-[1-9]\d*\/?$/.test(url.pathname)) return null;
  } else {
    return null;
  }
  return url;
}
