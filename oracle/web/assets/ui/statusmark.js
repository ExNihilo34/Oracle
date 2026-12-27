// The logo in the sidebar's status row (what it shows: ui/statusmarkstate.js). A slow timer moves it
// instead of a CSS animation: that would draw at the screen's full rate (up to 240 times a second) all
// day long, next to a model that needs the graphics card. Nothing runs while the page or the sidebar is
// out of sight, in the states that stand still, and with "Reduce motion".
import { h } from './dom.js';
import { MOTION, START, advance, frame } from './statusmarkstate.js';

const SVG = 'http://www.w3.org/2000/svg';

function shape(tag, cls, attrs) {
  const el = document.createElementNS(SVG, tag);
  el.setAttribute('class', cls);
  for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, v);
  return el;
}

export function createStatusMark() {
  // The logo's own geometry (icons.js), moved so that it turns around the middle of the ring.
  const svg = shape('svg', 'sm-logo', { viewBox: '-24 -24 48 48', width: 16, height: 16, focusable: 'false' });
  svg.append(
    shape('circle', 'sm-ring', { r: 16.5, pathLength: 100 }),
    shape('path', 'sm-glyph', { d: 'M5.5 -21.2V-14' }),
    shape('path', 'sm-glyph sm-fade', { d: 'M5.5 -14V-7' }),
    shape('circle', 'sm-core', { r: 4.6 }),
    shape('path', 'sm-alert', { d: 'M0 -8V1.5M0 8.4V8.5' }),
    shape('path', 'sm-slash', { d: 'M-17 17L17 -17' }));
  const el = h('span', { class: 'status-mark', 'aria-hidden': 'true' }, h('span', { class: 'sm-glow' }), svg);
  const glow = el.firstChild;

  const reduce = matchMedia('(prefers-reduced-motion: reduce)');
  let look = '';
  let at = START;
  let timer = 0;
  let last = 0;
  let seen = false;

  const moves = () => !!MOTION[look] && seen && !document.hidden && !reduce.matches;

  function draw() {
    // With "Reduce motion" the logo stands upright and evenly lit; its shape and colour tell the state.
    const f = frame(reduce.matches ? START : at, look);
    svg.style.transform = f.angle ? `rotate(${f.angle.toFixed(1)}deg)` : '';
    svg.style.opacity = f.light.toFixed(2);
    glow.style.opacity = f.glow.toFixed(2);
    el.style.color = f.color ? `rgb(${f.color.join(' ')})` : '';
  }

  function tick() {
    const now = performance.now();
    at = advance(at, look, (now - last) / 1000);
    last = now;
    draw();
    timer = setTimeout(tick, 1000 / MOTION[look].fps);
  }

  function run() {
    clearTimeout(timer);
    draw();
    if (!moves()) return;
    last = performance.now();
    timer = setTimeout(tick, 1000 / MOTION[look].fps);
  }

  new IntersectionObserver((entries) => {
    seen = entries[entries.length - 1].isIntersecting;
    run();
  }).observe(el);
  document.addEventListener('visibilitychange', run);
  reduce.addEventListener?.('change', run);

  return {
    el,
    set(next) {
      if (next === look) return;
      look = next;
      el.dataset.look = next;
      if (!MOTION[next]) at = START;
      run();
    },
  };
}
