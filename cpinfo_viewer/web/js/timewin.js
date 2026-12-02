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
// <input type="datetime-local"> value in the browser's time zone, the same zone the chart axes use.
export function toInput(t) {
  const d = new Date(t * 1000);
  return `${d.getFullYear()}-${p2(d.getMonth() + 1)}-${p2(d.getDate())}T${p2(d.getHours())}:${p2(d.getMinutes())}`;
}

export function fromInput(s) {
  if (!s) return null;
  const ms = new Date(s).getTime();
  return Number.isFinite(ms) ? Math.round(ms / 1000) : null;
}
