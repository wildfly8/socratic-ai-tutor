/** What the progress screen shows of a day: the learner's local day as the report gives it (`YYYY-MM-DD`), written for an English reader. */

const DAY = /^(\d{4})-(\d{2})-(\d{2})$/;

export function formatDay(day: string): string {
  const match = DAY.exec(day);
  if (match === null) return day;
  const date = new Date(Date.UTC(Number(match[1]), Number(match[2]) - 1, Number(match[3])));
  if (Number.isNaN(date.getTime()) || date.toISOString().slice(0, 10) !== day) return day; // not a day that exists: shown as it came
  return new Intl.DateTimeFormat('en', { month: 'long', day: 'numeric', timeZone: 'UTC' }).format(date);
}
