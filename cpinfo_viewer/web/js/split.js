// Resizable panes. A pane's size is stored as a FRACTION of its container (never pixels), so it
// follows the window; CSS clamps it so the pane and the rest both keep a readable minimum.
// Drag the handle, use arrow keys on it, or double-click it to go back to the theme's default.
import { prefs } from './util.js';

export const toFraction = (px, total) => (total > 0 ? px / total : 0);

// Same rule as cssWidth(), in pixels: the rest keeps restMin first, then the pane keeps min.
export function paneWidth(frac, total, min, restMin) {
  return Math.max(0, Math.min(Math.max(min, frac * total), total - restMin));
}

const cssWidth = (frac, min, restMin) =>
  `max(0px, min(max(${min}px, ${(frac * 100).toFixed(3)}%), calc(100% - ${restMin}px)))`;

// grid: the container whose CSS uses var(cssVar); pane: the element being sized (left of the handle).
export function splitPane(grid, handle, pane, { key, cssVar, min = 160, restMin = 320 }) {
  const saved = () => (prefs.get().panes || {})[key];
  const store = (frac) => prefs.set({ panes: { ...(prefs.get().panes || {}), [key]: frac } });
  const apply = (frac) => {
    if (frac == null) grid.style.removeProperty(cssVar);
    else grid.style.setProperty(cssVar, cssWidth(frac, min, restMin));
  };
  apply(saved());
  handle.setAttribute('role', 'separator');
  handle.setAttribute('aria-orientation', 'vertical');
  handle.tabIndex = 0;
  handle.title = 'Drag to resize, double-click to reset';
  const set = (px) => {
    const total = grid.clientWidth;
    const frac = toFraction(paneWidth(toFraction(px, total), total, min, restMin), total);
    apply(frac); store(frac);
  };
  handle.addEventListener('pointerdown', (e) => {
    e.preventDefault();
    handle.setPointerCapture(e.pointerId);
    const left = pane.getBoundingClientRect().left;
    const move = (ev) => set(ev.clientX - left);
    const up = () => { handle.removeEventListener('pointermove', move); handle.removeEventListener('pointerup', up); };
    handle.addEventListener('pointermove', move);
    handle.addEventListener('pointerup', up);
  });
  handle.addEventListener('dblclick', () => { apply(null); store(undefined); });
  handle.addEventListener('keydown', (e) => {
    if (e.key !== 'ArrowLeft' && e.key !== 'ArrowRight') return;
    e.preventDefault();
    const step = grid.clientWidth * 0.02 * (e.key === 'ArrowLeft' ? -1 : 1);
    set(pane.getBoundingClientRect().width + step);
  });
}
