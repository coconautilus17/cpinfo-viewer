# Vendored libraries

- `gsap.min.js`: GSAP 3.15.1 core (https://gsap.com), under the GSAP Standard "no charge" license
  (https://gsap.com/standard-license). Loaded locally so the app keeps working on an offline lab network.
  Only `js/motion.js` uses it. Every theme gets short entrance motion; none with reduced motion.
- ThreeUI (https://github.com/MengTo/threeui), MIT, Copyright (c) 2026 Meng To. Not vendored as a library:
  `js/decode.js` adapts its article-heading decode effect, and the Cards theme's switches follow its
  Modern Toggle (track and thumb shading, easing curve).
