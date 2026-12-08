// Oracle's voice in the page (Oracle 2.2): says sentences one after another. Each sentence is
// turned into speech on the PC (POST /api/speech, docs/API.md), the next one while the one before
// is playing, so a long reply flows without gaps. Used by "Read aloud" on a reply and by voice
// conversations (ui/talk.js). One speaker plays at a time on a page.
import { api } from '../api.js';

const AHEAD = 2; // sentences asked for before they are needed
let playing = null; // the Speaker that is playing now

/**
 * onState("speaking" | "idle"), onLevel(0..1) about 20 times a second while it plays,
 * onError(message) when a sentence couldn't be said (the rest still is, unless it's the voice
 * itself that is missing: then it stops).
 */
export class Speaker {
  constructor({ onState = () => {}, onLevel = () => {}, onError = () => {} } = {}) {
    Object.assign(this, { onState, onLevel, onError });
    this.ctx = null;
    this.analyser = null;
    this.queue = []; // {text, opts, data: Promise<AudioBuffer|null>}
    this.source = null;
    this.ended = true; // no more sentences will come
    this.active = false;
    this.gen = 0;
    this.meter = 0;
    this.aborts = new Set();
  }

  /** Make (or wake) the audio output. Call it from a click or a key press: phones only allow sound after one. */
  unlock() {
    const Ctx = window.AudioContext || window.webkitAudioContext;
    if (!Ctx) return false;
    if (!this.ctx || this.ctx.state === 'closed') {
      this.ctx = new Ctx();
      this.analyser = this.ctx.createAnalyser();
      this.analyser.fftSize = 512;
      this.analyser.connect(this.ctx.destination);
    }
    if (this.ctx.state === 'suspended') this.ctx.resume().catch(() => {});
    // A short silence played inside the gesture keeps iOS Safari's audio unlocked.
    try {
      const buf = this.ctx.createBuffer(1, 1, 22050);
      const src = this.ctx.createBufferSource();
      src.buffer = buf;
      src.connect(this.ctx.destination);
      src.start(0);
    } catch { /* fine */ }
    return true;
  }

  /** Add a sentence. opts: {voice, language, speed} (default: the settings on the PC). */
  say(text, opts = {}) {
    if (!text || !text.trim()) return;
    if (!this.ctx) this.unlock();
    this.ended = false;
    this.queue.push({ text, opts, data: null });
    this.fetchAhead();
    if (!this.active) this.next(this.gen);
  }

  /** No more sentences will come: idle once the last one has been said. */
  end() {
    this.ended = true;
    if (!this.active && !this.queue.length) this.setIdle();
  }

  /** Stop at once and forget what was still to be said. */
  stop() {
    this.gen += 1;
    for (const a of this.aborts) a.abort();
    this.aborts.clear();
    this.queue = [];
    this.ended = true;
    if (this.source) {
      try { this.source.onended = null; this.source.stop(); } catch { /* already */ }
      this.source = null;
    }
    if (this.active) this.setIdle();
  }

  close() {
    this.stop();
    if (this.ctx) this.ctx.close().catch(() => {});
    this.ctx = null;
  }

  get speaking() { return this.active; }

  setIdle() {
    this.active = false;
    cancelAnimationFrame(this.meter);
    this.onLevel(0);
    if (playing === this) playing = null;
    this.onState('idle');
  }

  fetchAhead() {
    for (const item of this.queue.slice(0, AHEAD + 1)) {
      if (!item.data) item.data = this.fetch(item);
    }
  }

  async fetch(item) {
    const ctrl = new AbortController();
    this.aborts.add(ctrl);
    const gen = this.gen;
    try {
      const body = { text: item.text };
      for (const k of ['voice', 'language', 'speed']) if (item.opts[k]) body[k] = item.opts[k];
      const bytes = await api.audio('/api/speech', body, { signal: ctrl.signal });
      if (gen !== this.gen || !this.ctx) return null;
      return await new Promise((resolve, reject) => {
        // (Safari still wants the callback form.)
        const p = this.ctx.decodeAudioData(bytes, resolve, reject);
        if (p && typeof p.then === 'function') p.then(resolve, reject);
      });
    } catch (err) {
      if (err && err.name === 'AbortError') return null;
      if (gen === this.gen) {
        this.onError(err?.message || String(err));
        // The voice itself is missing or off (409): nothing else can be said either.
        if (err && err.status === 409) this.stop();
      }
      return null;
    } finally {
      this.aborts.delete(ctrl);
    }
  }

  async next(gen) {
    if (gen !== this.gen) return;
    const item = this.queue[0];
    if (!item) {
      if (this.ended) this.setIdle();
      else this.active = false; // (waiting for the next sentence of a reply still being written)
      return;
    }
    if (!this.active) {
      this.active = true;
      if (playing && playing !== this) playing.stop();
      playing = this;
      this.onState('speaking');
      this.watchLevel();
    }
    if (!item.data) item.data = this.fetch(item);
    const buffer = await item.data;
    if (gen !== this.gen) return;
    this.queue.shift();
    this.fetchAhead();
    if (!buffer || !this.ctx) { this.next(gen); return; }
    const src = this.ctx.createBufferSource();
    src.buffer = buffer;
    src.connect(this.analyser);
    this.source = src;
    src.onended = () => {
      if (this.source === src) this.source = null;
      this.next(gen);
    };
    try { src.start(); } catch { this.next(gen); }
  }

  watchLevel() {
    const data = new Uint8Array(this.analyser ? this.analyser.fftSize : 0);
    const tick = () => {
      if (!this.active) return;
      if (this.analyser) {
        this.analyser.getByteTimeDomainData(data);
        let sum = 0;
        for (let i = 0; i < data.length; i++) { const x = (data[i] - 128) / 128; sum += x * x; }
        const rms = Math.sqrt(sum / Math.max(1, data.length));
        this.onLevel(Math.max(0, Math.min(1, (20 * Math.log10(rms + 1e-9) + 50) / 40)));
      }
      this.meter = requestAnimationFrame(tick);
    };
    cancelAnimationFrame(this.meter);
    this.meter = requestAnimationFrame(tick);
  }
}
