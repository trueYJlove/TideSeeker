type DateRange = { start: string; end: string };

const shanghai = new Intl.DateTimeFormat('en-CA', {
  timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', hourCycle: 'h23',
});

function shiftDay(day: string, count: number): string {
  const date = new Date(day);
  date.setUTCDate(date.getUTCDate() + count);
  return date.toISOString().slice(0, 10);
}

// A conservative request ceiling, not evidence that the exchange was open or
// that a provider has already published the close. The provider owns its calendar.
export function syncCutoff(now: Date): string {
  const parts = Object.fromEntries(shanghai.formatToParts(now).map(({ type, value }) => [type, value]));
  const today = `${parts.year}-${parts.month}-${parts.day}`;
  const day = Number(parts.hour) >= 16 ? today : shiftDay(today, -1);
  const weekday = new Date(day).getUTCDay();
  return weekday === 6 ? shiftDay(day, -1) : weekday === 0 ? shiftDay(day, -2) : day;
}

export function incrementalWindow(bounds: DateRange | null, cutoff: string): DateRange | null {
  if (!bounds || bounds.end >= cutoff) return null;
  return { start: shiftDay(bounds.end, 1), end: cutoff };
}
