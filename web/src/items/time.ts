const clock = new Intl.DateTimeFormat(undefined, {
  hour: "numeric",
  minute: "2-digit",
});
const day = new Intl.DateTimeFormat(undefined, {
  weekday: "short",
  month: "short",
  day: "numeric",
  hour: "numeric",
  minute: "2-digit",
});

/** "3:44 PM": when an item was posted or answered. */
export function clockTime(iso: string): string {
  return clock.format(new Date(iso));
}

/** "Fri, Dec 4, 5:00 PM": a deadline, which may be days away. */
export function dayTime(iso: string): string {
  return day.format(new Date(iso));
}
