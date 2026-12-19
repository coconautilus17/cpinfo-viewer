// Motion for every theme (GSAP, vendor/gsap.min.js). Short entrances only: a page's blocks settle in when it
// opens, a newly opened tab slides in, and the open section's text fades up when you switch tabs.
// Each theme has its own feel (distance and pace). Console also "decodes" its headings, like a terminal
// redrawing (adapted from ThreeUI's article-heading decode, MIT, see vendor/README.md).
// Nothing waits on an animation, and reduced motion (or no GSAP) gets none.
import { decode } from './decode.js';

const root = document.documentElement;
const reduce = matchMedia('(prefers-reduced-motion: reduce)');

// y: travel in px, d: duration in s, ease: GSAP ease, stagger: between blocks
const FEEL = {
  panes: { y: 6, d: 0.24, ease: 'power2.out', stagger: 0.03 },
  studio: { y: 10, d: 0.34, ease: 'power3.out', stagger: 0.04 },
  cards: { y: 14, d: 0.42, ease: 'back.out(1.4)', stagger: 0.05 },
  workbench: { y: 0, d: 0.16, ease: 'power1.out', stagger: 0.02 },
  report: { y: 12, d: 0.5, ease: 'power2.out', stagger: 0.06 },
  console: { y: 0, d: 0.12, ease: 'steps(4)', stagger: 0.03 },
  columns: { y: 8, d: 0.3, ease: 'power2.out', stagger: 0.03 },
};

function feel() {
  if (!window.gsap || reduce.matches) return null;
  return FEEL[root.dataset.theme] || FEEL.panes;
}

const CLEAR = 'transform,opacity,visibility';

// A page has just been drawn: bring its top-level blocks in, a few at a time.
function settle(app, f) {
  const page = app.firstElementChild;
  if (!page) return;
  const blocks = [...(page.children.length > 1 ? page.children : page.firstElementChild?.children || [])]
    .filter((el) => el.offsetParent !== null).slice(0, 10);
  if (!blocks.length) return;
  window.gsap.from(blocks, { y: f.y, autoAlpha: 0, duration: f.d, ease: f.ease, stagger: f.stagger, clearProps: CLEAR });
  if (root.dataset.theme === 'console') page.querySelectorAll('h1').forEach((el) => decode(el));
}

export function watch(app) {
  let pending = false;
  let timer = 0;
  // route() empties #app, then the page draws (often after a fetch): animate once it has settled.
  new MutationObserver(() => {
    if (!app.firstElementChild) { pending = true; return; }
    const f = feel();
    if (!pending || !f) return;
    clearTimeout(timer);
    timer = setTimeout(() => { pending = false; settle(app, f); }, 40);
  }).observe(app, { childList: true });

  // The tab strip is redrawn whole: when it gains a tab, slide the new (last) one in;
  // when the open tab changes, fade the section text up.
  const counts = new WeakMap();
  const active = new WeakMap();
  new MutationObserver((records) => {
    const f = feel();
    for (const r of records) {
      // Console: the host name decodes when General Info is drawn (it arrives after the page shell).
      if (f && root.dataset.theme === 'console') {
        for (const n of r.addedNodes) {
          if (n.nodeType !== 1) continue;
          (n.matches('.gi-host') ? [n] : n.querySelectorAll('.gi-host')).forEach((el) => decode(el));
        }
      }
      const strip = r.target;
      if (!strip.classList?.contains('tabs')) continue;
      const tabs = strip.querySelectorAll(':scope > .tab');
      const n = tabs.length;
      const on = strip.querySelector(':scope > .tab.on')?.textContent || '';
      const before = counts.get(strip) ?? n;
      const wasOn = active.get(strip);
      counts.set(strip, n);
      active.set(strip, on);
      if (!f) continue;
      if (n > before) {
        window.gsap.from(tabs[n - 1], { y: Math.max(f.y / 2, 0), autoAlpha: 0, duration: f.d * 0.8, ease: f.ease, clearProps: CLEAR });
        if (root.dataset.theme === 'console') decode(tabs[n - 1]);
      }
      if (wasOn !== undefined && on !== wasOn) {
        const content = strip.parentElement?.querySelector('.content');
        if (content) window.gsap.from(content, { autoAlpha: 0.35, duration: Math.min(f.d, 0.25), ease: 'power1.out', clearProps: CLEAR });
      }
    }
  }).observe(app, { subtree: true, childList: true });
}
