/** The desktop breakpoint, as in design/tokens.css: the phone layout is below it. */
export const DESKTOP = "(width >= 701px)";

/** Whether the screen is laid out for a desktop right now. */
export function onDesktop(): boolean {
  return window.matchMedia(DESKTOP).matches;
}
