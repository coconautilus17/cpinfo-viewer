// The CPView time window: one [start, end] in epoch seconds shared by every chart, the close-up and the picker.
// Pure functions, so the maths is tested on its own (tests/js/timewin.test.mjs).
const MIN_SPAN = 60;   // never zoom in past one minute: CPView samples once a minute

// Keep a window inside the data, keeping its width where possible.
export function clampWin([s, e], [lo, hi]) {
  let w = Math.max(MIN_SPAN, e - s);
  if (w >= hi - lo) return [lo, hi];
  if (e - s < MIN_SPAN) { const mid = (s + e) / 2; s = mid - w / 2; }
  s = Math.min(Math.max(s, lo), hi - w);
  return [Math.round(s), Math.round(s + w)];
}

// Zoom by `factor` (0.5 = twice as close) keeping time `t` where it is on screen.
export function zoomAt([s, e], full, t, factor) {
  return clampWin([t - (t - s) * factor, t + (e - t) * factor], full);
}

// Move by a fraction of the window's own width (negative = earlier).
export function panBy([s, e], full, frac) {
  const d = (e - s) * frac;
  return clampWin([s + d, e + d], full);
}

// The scrollbar: `frac` 0..1 places the window from the first to the last possible position.
export function scrollTo([s, e], [lo, hi], frac) {
  const w = e - s;
  const start = lo + Math.max(0, Math.min(1, frac)) * Math.max(0, hi - lo - w);
  return clampWin([start, start + w], [lo, hi]);
}

const p2 = (x) => String(x).padStart(2, '0');

// ---------- display zone: undefined = the browser's, 'UTC', or an IANA name (Asia/Jerusalem, Etc/GMT-3) ----------
const fmts = new Map();
function partsFmt(tz) {
  if (!fmts.has(tz)) {
    fmts.set(tz, new Intl.DateTimeFormat('en-US', { timeZone: tz, hourCycle: 'h23', year: 'numeric', month: '2-digit',
      day: '2-digit', hour: '2-digit', minute: '2-digit', second: '2-digit' }));
  }
  return fmts.get(tz);
}

/** The wall clock at epoch t in zone tz: {y, mo, d, h, mi, s} (mo 1-12). */
export function wallParts(t, tz) {
  const fixed = tz && tz.match(/^UTC([+-])(\d\d):(\d\d)$/);   // a bare offset (no zone name in the cpinfo)
  if (fixed) {
    const d = new Date((t + (fixed[1] === '-' ? -1 : 1) * (fixed[2] * 3600 + fixed[3] * 60)) * 1000);
    return { y: d.getUTCFullYear(), mo: d.getUTCMonth() + 1, d: d.getUTCDate(), h: d.getUTCHours(), mi: d.getUTCMinutes(), s: d.getUTCSeconds() };
  }
  if (!tz) {
    const d = new Date(t * 1000);
    return { y: d.getFullYear(), mo: d.getMonth() + 1, d: d.getDate(), h: d.getHours(), mi: d.getMinutes(), s: d.getSeconds() };
  }
  const o = {};
  for (const { type, value } of partsFmt(tz).formatToParts(new Date(t * 1000))) o[type] = +value;
  return { y: o.year, mo: o.month, d: o.day, h: o.hour % 24, mi: o.minute, s: o.second };
}

/** The zone's offset from UTC at epoch t, in seconds (east positive). */
export function offsetAt(t, tz) {
  const w = wallParts(Math.floor(t), tz);
  return Date.UTC(w.y, w.mo - 1, w.d, w.h, w.mi, w.s) / 1000 - Math.floor(t);
}

export function fmtOffset(sec) {
  const a = Math.abs(sec);
  return `UTC${sec < 0 ? '-' : '+'}${p2(Math.floor(a / 3600))}:${p2(Math.floor((a % 3600) / 60))}`;
}

// <input type="datetime-local"> value in the display zone, the same zone the chart axes use.
export function toInput(t, tz) {
  const w = wallParts(t, tz);
  return `${w.y}-${p2(w.mo)}-${p2(w.d)}T${p2(w.h)}:${p2(w.mi)}`;
}

export function fromInput(s, tz) {
  if (!s) return null;
  const m = s.match(/^(\d{4})-(\d\d)-(\d\d)T(\d\d):(\d\d)/);
  if (!m) return null;
  if (!tz) {
    const ms = new Date(s).getTime();
    return Number.isFinite(ms) ? Math.round(ms / 1000) : null;
  }
  const wall = Date.UTC(+m[1], +m[2] - 1, +m[3], +m[4], +m[5]) / 1000;   // the wall time read as UTC
  let t = wall - offsetAt(wall, tz);
  t = wall - offsetAt(t, tz);                                           // once more, for a DST change in between
  return t;
}

/** The zone picker's options: the machine's zone (when known: its offset now and where it was read), the browser's,
 * UTC, then every other zone. machine: {zone, from} or null. */
export function zoneChoices(machine, t, all) {
  const out = [];
  if (machine && machine.zone) {
    out.push({ value: 'machine', label: `Machine · ${machine.zone} (${fmtOffset(offsetAt(t, machine.zone))}${machine.from ? ', ' + machine.from : ''})` });
  }
  let mine = '';
  try { mine = Intl.DateTimeFormat().resolvedOptions().timeZone || ''; } catch { /* no Intl zone */ }
  out.push({ value: 'browser', label: `My browser${mine ? ' · ' + mine : ''}` }, { value: 'UTC', label: 'UTC' });
  for (const z of all) if (z !== 'UTC') out.push({ value: z, label: z });
  return out;
}

/** The zone a picker value stands for (undefined: the browser's). */
export function zoneOf(choice, machine) {
  if (choice === 'browser') return undefined;
  if (!choice || choice === 'machine') return machine && machine.zone ? machine.zone : undefined;
  return choice;
}
