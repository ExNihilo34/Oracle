// The quiet background animation for the sign-in and setup screens: sparse columns of half-width
// katakana and digits drifting slowly downward in the accent colour at very low alpha. A CSS radial
// mask (.rain in app.css) fades it out behind the centre content. <= 24 fps, devicePixelRatio
// aware, pauses when the page is hidden, and does nothing under prefers-reduced-motion.

const GLYPHS = 'ｱｲｳｴｵｶｷｸｹｺｻｼｽｾｿﾀﾁﾂﾃﾄﾅﾆﾇﾈﾉﾊﾋﾌﾍﾎﾏﾐﾑﾒﾓﾔﾕﾖﾗﾘﾙﾚﾛﾜｦﾝ0123456789';
const FRAME_MS = 1000 / 24;

function accentRGB() {
  const v = getComputedStyle(document.documentElement).getPropertyValue('--accent').trim() || '#3dd68c';
  const m = /^#?([0-9a-f]{6})$/i.exec(v);
  const n = m ? parseInt(m[1], 16) : 0x3dd68c;
  return `${(n >> 16) & 255}, ${(n >> 8) & 255}, ${n & 255}`;
}

/** Start the animation on a canvas. Returns {stop()}. enabled=false draws nothing. */
export function startRain(canvas, { enabled = true } = {}) {
  const reduce = matchMedia('(prefers-reduced-motion: reduce)');
  if (!enabled || reduce.matches || !canvas.getContext) {
    canvas.hidden = true;
    return { stop() {} };
  }
  const ctx = canvas.getContext('2d');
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
      speed: 0.05 + Math.random() * 0.09, // rows per frame: slow
      length: 6 + Math.floor(Math.random() * 14),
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
    ctx.font = `${size - 2}px ui-monospace, "Cascadia Mono", "SF Mono", Menlo, Consolas, monospace`;
    ctx.textAlign = 'center';
    ctx.textBaseline = 'top';
    const count = Math.ceil(w / size);
    columns = [];
    for (let c = 0; c < count; c++) {
      if (Math.random() < 0.32) columns.push(makeDrop(c, true)); // sparse
    }
  }

  function draw() {
    ctx.clearRect(0, 0, w, hgt);
    const rows = hgt / size;
    for (const d of columns) {
      d.y += d.speed;
      if (Math.random() < 0.02) d.chars[(Math.random() * d.chars.length) | 0] = GLYPHS[(Math.random() * GLYPHS.length) | 0];
      const head = Math.floor(d.y);
      for (let i = 0; i < d.length; i++) {
        const row = head - i;
        if (row < 0 || row > rows) continue;
        const fade = 1 - i / d.length;
        const alpha = i === 0 ? 0.16 : 0.1 * fade;
        ctx.fillStyle = `rgba(${rgb}, ${alpha.toFixed(3)})`;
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
  const onReduce = () => { if (reduce.matches) { stop(); canvas.hidden = true; } };
  const ro = new ResizeObserver(() => resize());
  ro.observe(canvas);
  document.addEventListener('visibilitychange', onVisibility);
  reduce.addEventListener?.('change', onReduce);
  resize();
  draw();
  raf = requestAnimationFrame(loop);

  function stop() {
    stopped = true;
    cancelAnimationFrame(raf);
    ro.disconnect();
    document.removeEventListener('visibilitychange', onVisibility);
    reduce.removeEventListener?.('change', onReduce);
  }
  return { stop };
}
