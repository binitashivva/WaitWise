// Every datetime the API returns is naive hospital-local text with no offset, e.g.
// "2026-12-29T11:05:00". Never run these through `new Date(...)` and reformat with the
// browser's own time zone -- that silently substitutes whatever zone the browser happens to be
// in. A clock-time display is just slicing the string.

export function clockTime(value: string | null | undefined): string | null {
  if (!value) return null;
  return value.slice(11, 16);
}

export function clockTimeWithSeconds(value: string | null | undefined): string | null {
  if (!value) return null;
  return value.slice(11, 19);
}

const WEEKDAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
const MONTHS = [
  "Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec",
];

/**
 * "2026-12-28" -> "Mon 28 Dec 2026". A plain calendar date, not an instant, so there is no
 * time zone to get wrong -- but this still avoids `new Date(value)` plus local formatting,
 * using Date.UTC only to run the calendar math (which day of the week a y-m-d is).
 */
export function formatDate(value: string | null | undefined): string {
  if (!value) return "";
  const [year, month, day] = value.slice(0, 10).split("-").map(Number);
  const weekday = WEEKDAYS[new Date(Date.UTC(year, month - 1, day)).getUTCDay()];
  return `${weekday} ${day} ${MONTHS[month - 1]} ${year}`;
}
