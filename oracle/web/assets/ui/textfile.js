// A text file put into the message box (Oracle 3.10, from the native Windows app): its words go
// into the message, where the person sees and can change them before sending. Nothing is uploaded.
//
// No DOM here: tests/web/textfile.test.mjs runs it.

export const MAX_FILE_BYTES = 256 * 1024;
export const MAX_FILES = 5;
export const PICK = '.txt,.md,.markdown,.csv,.tsv,.log,.json,.jsonl,.xml,.yaml,.yml,.toml,.ini,.cfg,.html,.css,.js,.mjs,.ts,.tsx,.jsx,.py,.java,.kt,.swift,.c,.h,.cpp,.hpp,.cs,.go,.rs,.rb,.php,.sh,.ps1,.bat,.sql,.tex,.srt,.vtt,text/*';

const ENDINGS = new Set(PICK.split(',').filter((x) => x.startsWith('.')).map((x) => x.slice(1)));
const ending = (name) => (/\.([a-z0-9]+)$/i.exec(String(name || ''))?.[1] || '').toLowerCase();

/** Does the file's name or kind say it is text (its bytes are checked when it is read)? */
export const looksLikeText = (f) => !!f && (ENDINGS.has(ending(f.name)) || /^text\//.test(f.type || ''));

/** Can these files go into a message? */
export const canGoIntoMessage = (files) => files.length > 0 && files.length <= MAX_FILES && files.every(looksLikeText)
  && files.reduce((sum, f) => sum + (f.size || 0), 0) <= MAX_FILE_BYTES;

/** The text of a file's bytes; throws when it isn't text. */
export function decodeText(bytes, name = 'This file') {
  const b = bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes);
  const label = b[0] === 0xFF && b[1] === 0xFE ? 'utf-16le' : b[0] === 0xFE && b[1] === 0xFF ? 'utf-16be' : 'utf-8';
  let text = null;
  try {
    text = new TextDecoder(label, { fatal: true }).decode(b);
  } catch { /* said below */ }
  if (text === null || text.includes('\0')) throw new Error(`“${name}” isn’t a text file Oracle can read.`);
  return text.replace(/\r\n?/g, '\n');
}

/** A file's text as it stands in the message: its name, then the text between fences it can't close. */
export function asMessage(name, text) {
  const longest = Math.max(2, ...(text.match(/`{3,}/g) || []).map((x) => x.length));
  const fence = '`'.repeat(longest + 1);
  const label = String(name || 'file').replace(/[\r\n`]/g, ' ').trim();
  return `${label}:\n${fence}\n${text.replace(/\n+$/, '')}\n${fence}`;
}

/** The message with the files' words after what is there already. */
export function withFiles(message, parts) {
  const before = String(message || '').replace(/\s+$/, '');
  return `${before ? `${before}\n\n` : ''}${parts.join('\n\n')}\n\n`;
}

/** Read the files: their parts of the message, in order. */
export async function readFiles(files) {
  const parts = [];
  for (const f of files) parts.push(asMessage(f.name, decodeText(await f.arrayBuffer(), f.name)));
  return parts;
}
