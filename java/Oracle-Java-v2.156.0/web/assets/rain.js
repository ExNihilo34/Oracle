// The background animation: columns of half-width katakana and digits falling in the accent
// colour. It runs behind the sign-in and setup screens and behind the main pane (the new-chat
// screen and the margins of a conversation). A CSS mask (.rain in app.css) keeps it out from
// behind text. Two strengths (Settings → Appearance → Background animation):
//   quiet: sparse, slow, very low alpha (about 6-8 % visible), heads only slightly brighter;
//   full:  denser and faster, clearly visible trails with a bright head, as in the film.
// <= 24 fps, devicePixelRatio aware, pauses when the page is hidden, and does nothing under
// prefers-reduced-motion.

const GLYPHS = 'ｱｲｳｴｵｶｷｸｹｺｻｼｽｾｿﾀﾁﾂﾃﾄﾅﾆﾇﾈﾉﾊﾋﾌﾍﾎﾏﾐﾑﾒﾓﾔﾕﾖﾗﾘﾙﾚﾛﾜｦﾝ0123456789';
const FRAME_MS = 1000 / 24;

function accentRGB() {
  const v = getComputedStyle(document.documentElement).getPropertyValue('--accent').trim() || '#56f58c';
  const m = /^#?([0-9a-f]{6})$/i.exec(v);
  const n = m ? parseInt(m[1], 16) : 0x56f58c;
  return `${(n >> 16) & 255}, ${(n >> 8) & 255}, ${n & 255}`;
}

export const RAIN_LEVELS = {
  quiet: { density: 0.32, speed: [0.05, 0.09], length: [6, 14], head: 0.16, trail: 0.1, flicker: 0.02, headRGB: '188, 230, 255' },
  full: { density: 0.62, speed: [0.12, 0.2], length: [9, 22], head: 0.85, trail: 0.42, flicker: 0.06, headRGB: '225, 246, 255' },
};

export function rainTheme(root = globalThis.document?.documentElement) {
  if (!root || root.classList.contains('theme-matrix')) return 'matrix';
  return root.classList.contains('theme-blue') ? 'blue' : '';
}

/** The level a settings object asks for: 'off' | 'quiet' | 'full'. */
export function rainLevel(settings) {
  if (!rainTheme() || !settings || settings.digitalRain === false) return 'off';
  return settings.rainStrength === 'full' ? 'full' : 'quiet';
}

/** Start the animation on a canvas. Returns {stop()}. enabled=false (or level 'off') draws nothing. */
export function startRain(canvas, { enabled = true, level = 'quiet' } = {}) {
  if (!canvas) return { stop() {} };
  const theme = rainTheme();
  if (!theme || !enabled || level === 'off' || !canvas.getContext) {
    canvas.hidden = true;
    return { stop() {} };
  }
  const reduce = matchMedia('(prefers-reduced-motion: reduce)');
  let animation;
  // OS preferences can change while the app is open. Pause without changing
  // the saved strength, and rebuild only when animation becomes appropriate.
  function syncMotion() {
    animation?.stop();
    animation = null;
    canvas.hidden = reduce.matches;
    if (!reduce.matches) animation = animate(canvas, level, theme);
  }
  reduce.addEventListener?.('change', syncMotion);
  syncMotion();
  return { stop() {
    reduce.removeEventListener?.('change', syncMotion);
    animation?.stop();
    canvas.hidden = true;
  } };
}

function animate(canvas, level, theme) {
  const look = RAIN_LEVELS[level] || RAIN_LEVELS.quiet;
  const headRGB = theme === 'matrix' ? (level === 'full' ? '199, 255, 214' : '133, 255, 166') : look.headRGB;
  canvas.hidden = false;
  const ctx = canvas.getContext('2d');
  if (!ctx) { canvas.hidden = true; return; }
  const rgb = accentRGB();
  const size = 15; // CSS px per glyph cell
  let w = 0;
  let hgt = 0;
  let dpr = 1;
  let columns = [];
  let raf = 0;
  let last = 0;
  let stopped = false;

  function makeDrop(col, initial) {
    const rows = Math.ceil(hgt / size);
    return {
      x: col * size + size / 2,
      y: initial ? Math.random() * rows : -Math.random() * rows * 0.6,
      speed: look.speed[0] + Math.random() * look.speed[1], // rows per frame
      length: look.length[0] + Math.floor(Math.random() * look.length[1]),
      chars: Array.from({ length: 24 }, () => GLYPHS[(Math.random() * GLYPHS.length) | 0]),
    };
  }

  function resize() {
    dpr = Math.min(2, window.devicePixelRatio || 1);
    w = canvas.clientWidth;
    hgt = canvas.clientHeight;
    canvas.width = Math.round(w * dpr);
    canvas.height = Math.round(hgt * dpr);
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.font = `${size - 2}px "Share Tech Mono", ui-monospace, "Cascadia Mono", "SF Mono", Menlo, Consolas, monospace`;
    ctx.textAlign = 'center';
    ctx.textBaseline = 'top';
    const count = Math.ceil(w / size);
    columns = [];
    for (let c = 0; c < count; c++) {
      if (Math.random() < look.density) columns.push(makeDrop(c, true));
    }
  }

  function draw() {
    ctx.clearRect(0, 0, w, hgt);
    const rows = hgt / size;
    for (const d of columns) {
      d.y += d.speed;
      if (Math.random() < look.flicker) d.chars[(Math.random() * d.chars.length) | 0] = GLYPHS[(Math.random() * GLYPHS.length) | 0];
      const head = Math.floor(d.y);
      for (let i = 0; i < d.length; i++) {
        const row = head - i;
        if (row < 0 || row > rows) continue;
        const fade = 1 - i / d.length;
        const alpha = i === 0 ? look.head : look.trail * fade;
        ctx.fillStyle = `rgba(${i === 0 ? headRGB : rgb}, ${alpha.toFixed(3)})`;
        ctx.fillText(d.chars[(row + d.chars.length * 4) % d.chars.length], d.x, row * size);
      }
      if (head - d.length > rows) Object.assign(d, makeDrop(Math.round((d.x - size / 2) / size), false));
    }
  }

  function loop(t) {
    if (stopped) return;
    raf = requestAnimationFrame(loop);
    if (t - last < FRAME_MS) return;
    last = t;
    draw();
  }

  const onVisibility = () => {
    cancelAnimationFrame(raf);
    if (!document.hidden && !stopped) raf = requestAnimationFrame(loop);
  };
  const ro = new ResizeObserver(() => resize());
  ro.observe(canvas);
  document.addEventListener('visibilitychange', onVisibility);
  resize();
  draw();
  raf = requestAnimationFrame(loop);

  function stop() {
    stopped = true;
    cancelAnimationFrame(raf);
    ctx.clearRect(0, 0, w, hgt);
    ro.disconnect();
    document.removeEventListener('visibilitychange', onVisibility);
  }
  return { stop };
}
