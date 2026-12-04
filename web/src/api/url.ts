/**
 * The daemon's address for an API path: the page's own origin, since the daemon
 * serves the PWA. Absolute so `fetch` takes it outside a browser page too.
 */
export function apiUrl(path: string): string {
  return new URL(path, window.location.href).href;
}
