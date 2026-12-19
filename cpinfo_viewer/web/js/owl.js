// The owl in the top bar (web/icon.svg, drawn inline so its eyes can move). It winks now and then, when the Viewer
// opens and when a search box is picked, and spins its head, blinking, when a file is added. Nothing moves with
// reduced motion.

const WINK_GAP = [25000, 95000];       // a wink on its own every 25 to 95 seconds
let last = 0;
let el = null;

/** A box for finding things: type=search, or a field whose placeholder starts with Find, Search or Filter. */
export function isSearchField(t) {
  if (!t || t.tagName !== 'INPUT') return false;
  return t.type === 'search' || /^(find|search|filter)\b/i.test(t.placeholder || '');
}

/** The SVG with every id (and its url(#), href="#" uses) prefixed, and its <title> dropped (the link has a name). */
export function prefixIds(svg, prefix) {
  return svg.replace(/<title[^>]*>[\s\S]*?<\/title>/, '')
    .replace(/\bid="([^"]+)"/g, `id="${prefix}$1"`)
    .replace(/url\(#([^)]+)\)/g, `url(#${prefix}$1)`)
    .replace(/((?:xlink:)?href)="#([^"]+)"/g, `$1="#${prefix}$2"`);
}

const still = () => typeof matchMedia === 'function' && matchMedia('(prefers-reduced-motion: reduce)').matches;

/** One wink of the right eye (at most one every 1.2 s). */
export function wink() {
  const now = Date.now();
  if (!el || still() || now - last < 1200) return;
  last = now;
  el.classList.remove('wink');
  void el.getBoundingClientRect();     // restart the animation
  el.classList.add('wink');
}

/** The head spins once and both eyes blink while it turns: a file was added. */
export function spin() {
  if (!el || still()) return;
  last = Date.now();                   // no wink on top of it
  el.classList.remove('wink', 'spin');
  void el.getBoundingClientRect();
  el.classList.add('spin');
}

function later() {
  const [lo, hi] = WINK_GAP;
  setTimeout(() => { if (document.visibilityState === 'visible') wink(); later(); }, lo + Math.random() * (hi - lo));
}

/** Put the owl into `host` and start its winks. */
export async function mountOwl(host) {
  if (!host) return;
  try {
    const svg = await (await fetch('/icon.svg')).text();
    host.innerHTML = prefixIds(svg, 'owl-');
  } catch { return; }                  // the bar still says the name
  // both eyes, for the blink: the right one is a group, the left one a <use> of the eye drawing
  for (const e of host.querySelectorAll('#owl-right-eye, use')) {
    if (e.tagName === 'g' || (e.getAttribute('href') || e.getAttribute('xlink:href')) === '#owl-owl-eye') e.classList.add('owl-eye');
  }
  el = host;
  document.addEventListener('focusin', (e) => { if (isSearchField(e.target)) wink(); });
  later();
}
