// The council of a reply (Oracle 2.3): a row above the reply's work row, "Council of 3" or
// "Magi: approved, 2 of 3" (while the seats work, the turn being written, shimmering), that opens
// to the council's work: the Magi's votes, the Triumvirate's outcome, then every turn (who did
// what, with which model) with what each seat wrote. Text that streams in while a turn is written
// is shown as it comes (a "councilText" event); a turn being written is open by itself while the
// row is open, and closes again when it's done unless it was opened by hand.
//
// Built for ui/chat.js: councilCard() returns {el, update(m, allowed)}. Outside strings (seat
// names, model names, what the seats wrote) only go into text nodes or through markdown.js. The PC
// checks the links of a finished reply, never what a seat wrote, so a seat's text always follows
// the live link rule (`allowed`, from chat.js): a link to an address the chat doesn't hold is
// shown as "label (address)".
import { renderMarkdown } from '../markdown.js';
import { h, icon, copyText } from './dom.js';
import { decorate } from './steps.js';
import { toast } from './toasts.js';
import {
  recordOf, turnsOf, turnTitle, turnMeta, turnActive, turnMarkdown, councilLabel, councilLive, magiTiles, magiResult,
  triView, styleWords, STAKES_WORDS, joinNames,
} from './council.js';

// What is open, by message id: the row, and the turns opened (or closed) by hand. Kept while the
// page lives, so a chat opened again shows the council as it was left.
const openRows = new Set();
const turnChoice = new Map(); // `${messageId}:${turnId}` -> true (opened) | false (closed)

const STATUS_WORDS = { waiting: 'Waiting', running: 'Writing', done: 'Done', error: 'Didn’t work', stopped: 'Stopped', skipped: 'Sat out' };

/** The council row of one reply. */
export function councilCard() {
  const label = h('span', { class: 'council-label' });
  const badge = h('span', { class: 'council-badge' });
  const toggle = h('button', { type: 'button', class: 'council-toggle', 'aria-expanded': 'false' },
    h('span', { class: 'council-icon' }, icon('council', 16)), label, badge, icon('chevronRight', 14, 'chev'));
  const lead = h('div', { class: 'council-lead', hidden: true });
  const list = h('ol', { class: 'council-turns' });
  const foot = h('p', { class: 'council-foot-line', hidden: true });
  const body = h('div', { class: 'council-body', hidden: true }, lead, list, foot);
  const el = h('div', { class: 'council', hidden: true }, toggle, body);
  const rows = new Map(); // turn id -> {el, head, title, meta, dot, text, sig, md, links}
  let msg = null;
  let links = null; // the live link rule's addresses for what the seats wrote (null: no rule)
  let last = {};

  toggle.addEventListener('click', () => {
    if (!msg) return;
    if (openRows.has(msg.id)) openRows.delete(msg.id);
    else openRows.add(msg.id);
    last = {};
    update(msg);
  });

  function turnOpen(m, turn, live) {
    const choice = turnChoice.get(`${m.id}:${turn.id}`);
    if (choice !== undefined) return choice;
    return live && turn.status === 'running';
  }

  function turnRow(m, turn) {
    const dot = h('span', { class: 'council-dot', 'aria-hidden': 'true' });
    const title = h('span', { class: 'council-turn-title' });
    const meta = h('span', { class: 'council-turn-meta' });
    const head = h('button', { type: 'button', class: 'council-turn-head', 'aria-expanded': 'false' },
      dot, h('span', { class: 'council-turn-text' }, title, meta), icon('chevronRight', 14, 'chev'));
    const text = h('div', { class: 'council-turn-body md' });
    const copy = h('button', { type: 'button', class: 'btn btn-ghost btn-sm council-copy' }, icon('copy', 14), 'Copy');
    const panel = h('div', { class: 'council-turn-panel', hidden: true }, text, h('div', { class: 'council-turn-actions' }, copy));
    const row = { el: h('li', { class: 'council-turn', 'data-turn': turn.id }, head, panel), head, title, meta, dot, text, panel, copy, sig: '', md: null, links: null, turn };
    head.addEventListener('click', () => {
      const key = `${msg.id}:${row.turn.id}`;
      const open = head.getAttribute('aria-expanded') === 'true';
      turnChoice.set(key, !open);
      last = {};
      update(msg);
    });
    copy.addEventListener('click', async () => {
      if (await copyText(row.turn.text || '')) {
        copy.replaceChildren(icon('check', 14), 'Copied');
        setTimeout(() => copy.replaceChildren(icon('copy', 14), 'Copy'), 1500);
      } else toast("Couldn't copy. Select the text and copy it instead.", { kind: 'error' });
    });
    return row;
  }

  function drawTurn(row, m, record, turn, live) {
    row.turn = turn;
    const open = turnOpen(m, turn, live);
    const text = typeof turn.text === 'string' ? turn.text : '';
    const status = STATUS_WORDS[turn.status] ? turn.status : 'done';
    const titleText = turnTitle(m, turn, record);
    const metaBits = [turnMeta(record, turn)];
    if (turn.status === 'error' || turn.status === 'skipped' || turn.status === 'stopped') {
      if (typeof turn.error === 'string' && turn.error) metaBits.push(turn.error);
    }
    if (turn.cut) metaBits.push('ran out of room');
    const sig = `${status}|${titleText}|${metaBits.join('|')}|${open ? 1 : 0}|${turn.thinking ? 1 : 0}|${text.length}`;
    if (row.sig === sig && row.links === links) return;
    row.sig = sig;
    row.el.dataset.status = status;
    row.el.dataset.kind = turn.kind;
    if (turn.vote) row.el.dataset.vote = turn.vote;
    row.dot.className = `council-dot is-${status}`;
    row.title.textContent = turnActive(turn) && live ? `${titleText.replace(/[….]$/, '')}…` : titleText;
    row.title.classList.toggle('is-live', turnActive(turn) && live);
    const meta = metaBits.filter(Boolean).join(' · ');
    row.meta.textContent = meta;
    row.meta.hidden = !meta;
    const canOpen = !!text || turnActive(turn);
    row.head.disabled = !canOpen;
    row.head.setAttribute('aria-expanded', String(open && canOpen));
    row.panel.hidden = !(open && canOpen);
    row.copy.hidden = !text || turnActive(turn);
    if (open && canOpen) {
      if (!text) {
        row.md = null;
        row.text.replaceChildren(h('p', { class: 'council-waiting' }, turn.thinking ? 'Thinking…' : turn.status === 'waiting' ? 'Waiting for its turn…' : 'Writing…'));
      } else if (row.md !== text || row.links !== links) {
        row.md = text;
        row.links = links;
        try {
          row.text.innerHTML = renderMarkdown(turnMarkdown(text, turn.kind));
          if (links) decorate(row.text, { allowed: links });
          row.text.classList.remove('is-plain');
        } catch {
          row.text.textContent = text;
          row.text.classList.add('is-plain');
        }
      }
    }
  }

  function drawMagi(record) {
    const tiles = magiTiles(record);
    if (!tiles.length) return null;
    const res = magiResult(record);
    const grid = h('div', { class: 'magi-tiles', role: 'list', 'aria-label': 'The judges’ votes' });
    for (const t of tiles) {
      const vote = t.vote === 'approve' ? 'Approve' : t.vote === 'deny' ? 'Deny' : t.status === 'running' ? 'Voting…' : t.status === 'skipped' ? 'Sat out' : t.status === 'done' ? 'No clear vote' : t.status === 'error' || t.status === 'stopped' ? 'No vote' : 'Waiting';
      const voteIcon = t.vote === 'approve' ? icon('check', 14) : t.vote === 'deny' ? icon('x', 14) : null;
      grid.appendChild(h('div', { class: `magi-tile${t.vote ? ` is-${t.vote}` : ''}${t.status === 'running' ? ' is-live' : ''}`, role: 'listitem' },
        h('div', { class: 'magi-name' }, t.seat.name || ''),
        h('div', { class: 'magi-role' }, [t.seat.roleLabel, t.seat.modelName].filter(Boolean).join(' · ')),
        h('div', { class: 'magi-vote' }, voteIcon, vote),
        t.stakes ? h('div', { class: 'magi-stakes' }, `Stakes: ${STAKES_WORDS[t.stakes].toLowerCase()}`) : null));
    }
    const out = [grid];
    if (res.title) {
      out.push(h('p', { class: `magi-result is-${res.result}` }, h('strong', {}, res.title), res.detail ? h('span', {}, ` · ${res.detail}`) : null));
    }
    return h('div', { class: 'magi' }, ...out);
  }

  function drawTri(record, m, shown) {
    const tri = triView(record, m);
    if (!tri) return null;
    const kids = [];
    // (The outcome is usually the row's own label already: then it isn't said twice.)
    if (tri.title && tri.title !== shown) kids.push(h('p', { class: `tri-title${tri.open.length ? ' is-open' : ''}` }, tri.title));
    if (tri.state !== 'unseated' && tri.state !== 'no-answer') {
      kids.push(h('p', { class: 'tri-tier' }, h('span', { class: `tri-tier-badge is-t${tri.tier}` }, tri.tierWords.label), ` ${tri.tierWords.help}`));
    }
    const listOf = (heading, items, cls) => (items.length ? h('div', { class: `tri-list ${cls}` }, h('h4', {}, heading), h('ul', {}, ...items.map((x) => h('li', {}, x)))) : null);
    kids.push(listOf('Open issues', tri.open, 'is-issues'));
    kids.push(listOf('Questions for you', tri.questions, 'is-questions'));
    const same = Array.isArray(record.sameModel) ? record.sameModel.filter((x) => typeof x === 'string') : [];
    if (same.length > 1) kids.push(h('p', { class: 'tri-same' }, icon('info', 14), `${joinNames(same)} used the same model.`));
    return h('div', { class: 'tri' }, ...kids.filter(Boolean));
  }

  function footLine(record) {
    const bits = [];
    const fin = record.final && (record.final.modelName || record.final.modelId);
    if (fin && record.phase !== 'seats') bits.push(`Final answer by ${fin}`);
    if (Number.isInteger(record.ms) && record.ms >= 1000) bits.push(`the council took ${Math.round(record.ms / 1000)} s`);
    if (record.sideBySide) bits.push('seats ran side by side');
    const line = bits.join(', ');
    return line ? `${line.slice(0, 1).toUpperCase()}${line.slice(1)}.` : '';
  }

  function update(m, allowed = links) {
    msg = m;
    links = allowed instanceof Set ? allowed : null;
    const record = recordOf(m);
    el.hidden = !record;
    if (!record) return;
    const live = councilLive(m, record);
    const isOpen = openRows.has(m.id);
    const lab = councilLabel(m, record);
    const style = styleWords(record.style).label;
    const labelKey = `${lab.text}|${lab.live ? 1 : 0}|${style}|${isOpen ? 1 : 0}`;
    if (last.label !== labelKey) {
      last.label = labelKey;
      label.textContent = lab.text;
      label.classList.toggle('is-live', lab.live);
      // (The style is in the label already for the Magi and the Triumvirate.)
      badge.textContent = style;
      badge.hidden = /^(Magi|Triumvirate)\b/.test(lab.text) || lab.live;
      toggle.setAttribute('aria-expanded', String(isOpen));
      toggle.setAttribute('aria-label', `${lab.text}${badge.hidden ? '' : `, ${style}`}. ${isOpen ? 'Hide' : 'Show'} the council’s work`);
      el.classList.toggle('is-open', isOpen);
      body.hidden = !isOpen;
    }
    if (!isOpen) return;
    // The Magi's votes, or the Triumvirate's outcome, above the turns.
    const leadKey = JSON.stringify([record.magi, record.tri, record.sameModel, turnsOf(record).map((t) => `${t.id}:${t.status}:${t.vote || ''}:${t.stakes || ''}`),
      (m.steps || []).filter((s) => s && s.stage === 'summary').map((s) => s.title), lab.text]);
    if (last.lead !== leadKey) {
      last.lead = leadKey;
      const block = record.style === 'magi' ? drawMagi(record) : record.style === 'triumvirate' ? drawTri(record, m, lab.text) : null;
      lead.hidden = !block;
      lead.replaceChildren(...(block ? [block] : []));
    }
    const turns = turnsOf(record);
    const want = [];
    for (const turn of turns) {
      let row = rows.get(turn.id);
      if (!row) {
        row = turnRow(m, turn);
        rows.set(turn.id, row);
      }
      drawTurn(row, m, record, turn, live);
      want.push(row.el);
    }
    for (const [id, row] of rows) if (!want.includes(row.el)) { row.el.remove(); rows.delete(id); }
    let ref = list.firstChild;
    for (const node of want) {
      if (node === ref) { ref = ref.nextSibling; continue; }
      list.insertBefore(node, ref);
    }
    const line = footLine(record);
    foot.hidden = !line;
    foot.textContent = line;
  }

  return { el, update };
}
