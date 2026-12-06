// The rows of waiting messages above the message box (the words and rules: ui/queuestate.js).
import { h, icon, iconButton } from './dom.js';
import { T, queueLabel, previewOf } from './queuestate.js';

/**
 * The rows. onSendNow(item), onEdit(item, text) and onRemove(item) return promises; a row is
 * disabled while its call is on its way. render(queue, generating) draws the current state and
 * keeps a row that is being edited as it is.
 */
export function createQueue({ onSendNow, onEdit, onRemove }) {
  const label = h('div', { class: 'queue-label', id: 'queue-label' });
  const list = h('ul', { class: 'queue-list', 'aria-labelledby': 'queue-label' });
  const el = h('section', { class: 'queue', 'aria-label': T.region, hidden: true }, label, list);
  let items = [];
  let generating = false;
  let editing = null; // { id, draft }
  const busy = new Set();

  async function run(item, fn) {
    if (busy.has(item.id)) return;
    busy.add(item.id);
    draw();
    try {
      await fn();
    } finally {
      busy.delete(item.id);
      draw();
    }
  }

  function row(item) {
    const isBusy = busy.has(item.id);
    if (editing && editing.id === item.id) {
      const area = h('textarea', { class: 'queue-edit', rows: '2', 'aria-label': T.editLabel, value: editing.draft });
      const fit = () => { area.style.height = 'auto'; area.style.height = `${Math.min(area.scrollHeight, 132)}px`; };
      const save = () => {
        const text = area.value;
        if (!text.trim() && !(item.images || []).length) return;
        run(item, async () => {
          const ok = await onEdit(item, text);
          if (ok !== false) editing = null;
        });
      };
      const cancel = () => { editing = null; draw(); };
      area.addEventListener('input', () => { editing.draft = area.value; fit(); });
      area.addEventListener('keydown', (e) => {
        if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); cancel(); }
        else if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); save(); }
      });
      const li = h('li', { class: 'queue-item is-editing', 'data-id': item.id },
        area,
        h('div', { class: 'queue-actions' },
          h('button', { type: 'button', class: 'btn btn-ghost btn-sm', onClick: cancel }, T.cancel),
          h('button', { type: 'button', class: 'btn btn-primary btn-sm', disabled: isBusy, onClick: save }, T.save)));
      requestAnimationFrame(() => { fit(); if (!li.contains(document.activeElement)) { area.focus(); area.setSelectionRange(area.value.length, area.value.length); } });
      return li;
    }
    const pics = Array.isArray(item.images) ? item.images.length : 0;
    const send = h('button', {
      type: 'button', class: 'btn btn-secondary btn-sm queue-send', disabled: isBusy,
      'data-tip': generating ? T.sendNowTip : T.sendNowIdleTip, onClick: () => run(item, () => onSendNow(item)),
    }, icon('arrowUp', 14), T.sendNow);
    const edit = iconButton('pencil', T.edit, { size: 16, cls: 'sm', onClick: () => { editing = { id: item.id, draft: item.content || '' }; draw(); } });
    const remove = iconButton('x', T.remove, { size: 16, cls: 'sm', onClick: () => run(item, () => onRemove(item)) });
    edit.disabled = isBusy;
    remove.disabled = isBusy;
    return h('li', { class: `queue-item${isBusy ? ' is-busy' : ''}`, 'data-id': item.id },
      pics && (item.content || '').trim() ? h('span', { class: 'queue-pics', 'aria-label': pics === 1 ? '1 image' : `${pics} images` }, icon('image', 14)) : null,
      h('span', { class: 'queue-text' }, previewOf(item)),
      h('div', { class: 'queue-actions' }, send, edit, remove));
  }

  function draw() {
    if (editing && !items.some((q) => q.id === editing.id)) editing = null;
    el.hidden = items.length === 0;
    label.textContent = items.length ? queueLabel(items.length, generating) : '';
    const keep = editing && list.querySelector('.queue-item.is-editing');
    const focusedEdit = keep && keep.contains(document.activeElement);
    const fresh = items.map((item) => (focusedEdit && item.id === editing.id ? keep : row(item)));
    list.replaceChildren(...fresh);
    if (focusedEdit) keep.querySelector('textarea')?.focus();
  }

  return {
    el,
    render(queue, isGenerating) {
      items = queue;
      generating = !!isGenerating;
      draw();
    },
    get editing() { return !!editing; },
  };
}
