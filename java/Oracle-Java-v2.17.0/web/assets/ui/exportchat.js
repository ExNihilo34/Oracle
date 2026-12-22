// Download a chat as Markdown (Oracle 3.0): the chat's title menu and the quick-jump (Ctrl+K) offer
// "Download as Markdown". The file is made here in the page from the chat it already has; nothing
// new is asked of the PC. What a reply thought (its reasoning) and the tools' steps stay out; the
// web pages a reply cited are listed under it.
//
// No DOM here except downloadChat: tests/web/polish.test.mjs runs chatMarkdown and chatFileName.
import { fileName } from './artifactparse.js';

const DEFAULT_TITLE = 'Oracle chat';

function when(iso, locale) {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '';
  try {
    return new Intl.DateTimeFormat(locale, { dateStyle: 'medium', timeStyle: 'short' }).format(d);
  } catch {
    return d.toISOString();
  }
}

/** The sources a finished reply cited (web pages with an address), as Markdown lines. */
function sourceLines(m) {
  const list = Array.isArray(m.sources) ? m.sources : [];
  return list
    .filter((s) => s && s.cited && s.kind === 'web' && /^https?:\/\//i.test(String(s.url || '')))
    .map((s, i) => `${Number(s.n) || i + 1}. [${String(s.title || s.site || s.url).replace(/[[\]\n]/g, ' ').trim()}](${String(s.url).replace(/[()\s<>]/g, (ch) => `%${ch.charCodeAt(0).toString(16).toUpperCase().padStart(2, '0')}`)})`);
}

/**
 * The chat as one Markdown document: its title, when it was saved, then each message under
 * "You" or "Oracle" (with the model's name and the time). Messages still being written, or
 * without words, are left out (a reply that was only a picture shows "[1 picture]").
 */
export function chatMarkdown(chat, { now = new Date(), locale } = {}) {
  const title = String(chat?.title || '').trim() || DEFAULT_TITLE;
  const out = [`# ${title.replace(/\n+/g, ' ')}`, '', `_Saved from Oracle on ${when(now.toISOString(), locale)}_`];
  for (const m of Array.isArray(chat?.messages) ? chat.messages : []) {
    if (!m || (m.role !== 'user' && m.role !== 'assistant')) continue;
    if (m.pending) continue;
    const text = String(m.content || '').replace(/\s+$/, '');
    const pictures = Array.isArray(m.images) ? m.images.length : 0;
    if (!text && !pictures) continue;
    const who = m.role === 'user' ? 'You' : 'Oracle';
    const model = m.role === 'assistant' && m.modelName ? ` (${String(m.modelName)})` : '';
    const at = m.createdAt ? when(m.createdAt, locale) : '';
    out.push('', '---', '', `**${who}**${model}${at ? ` · ${at}` : ''}`, '');
    if (pictures) out.push(`_[${pictures === 1 ? '1 picture' : `${pictures} pictures`}]_`, '');
    if (text) out.push(text, '');
    const sources = m.role === 'assistant' ? sourceLines(m) : [];
    if (sources.length) out.push('Sources:', '', ...sources, '');
  }
  return `${out.join('\n').replace(/\n{3,}/g, '\n\n').replace(/\s+$/, '')}\n`;
}

/** The file's name: the chat's title, made safe for Windows and macOS, ending in .md. */
export function chatFileName(chat) {
  return fileName(String(chat?.title || '').trim() || DEFAULT_TITLE, 'markdown', 'markdown');
}

/** Save the chat as a .md file (the browser's own download). */
export function downloadChat(chat) {
  const url = URL.createObjectURL(new Blob([chatMarkdown(chat)], { type: 'text/markdown;charset=utf-8' }));
  const a = document.createElement('a');
  a.href = url;
  a.download = chatFileName(chat);
  a.rel = 'noopener';
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
}
