(() => {
  'use strict';
  const el = id => document.getElementById(id);
  const draft = el('draft');
  const messages = el('messages');
  const history = el('history');
  let state = 'checking';
  let busy = false;
  let operation = null;
  let timer;

  function controls() {
    const saving = Boolean(operation && operation.post);
    el('refresh').disabled = Boolean(operation);
    for (const id of ['pair', 'withdraw', 'leave', 'cancel']) el(id).disabled = saving;
    el('clear').disabled = saving || (!messages.childElementCount && !draft.value);
    el('send').disabled = saving || busy || state !== 'paired' || !draft.value.trim();
    draft.readOnly = saving;
    el('count').textContent = draft.value.length + ' / 4,000';
  }

  function show(next) {
    state = next;
    if (el('status').dataset.state !== state) {
      el('status').dataset.state = state;
      el('status').textContent = {
        unpaired: 'Unpaired', pending: 'Pending', paired: 'Paired', offline: 'Offline'
      }[state];
    }
    el('gate').hidden = state === 'paired';
    el('chat').hidden = !el('gate').hidden;
    el('pair').hidden = state !== 'unpaired';
    el('withdraw').hidden = state !== 'pending';
    el('device').hidden = state === 'offline' || state === 'paired';
    if (state !== 'paired') {
      busy = false;
      messages.replaceChildren();
      draft.value = '';
      el('peer').textContent = el('minutes').textContent = el('notice').textContent = '';
      el('work').hidden = true;
    }
  }

  function offline(detail) {
    show('offline');
    el('heading').textContent = 'Can’t reach Oracle';
    el('device').textContent = '';
    el('guide').textContent = 'Check Tailscale on both devices and sharing in Oracle on your PC. Refresh to reconnect.';
    el('gate-error').textContent = detail;
    controls();
  }

  function conversation(items, sent) {
    // Keep existing nodes, text selections and scroll position on unchanged polls.
    const follow = sent || history.scrollHeight - history.scrollTop - history.clientHeight < 64;
    let i = 0;
    while (i < items.length && i < messages.childElementCount) {
      const existing = messages.children[i];
      if (existing.dataset.role !== items[i].role ||
          existing.lastElementChild.textContent !== items[i].content) break;
      i++;
    }
    while (messages.childElementCount > i) messages.lastElementChild.remove();
    for (; i < items.length; i++) {
      const item = items[i];
      const article = document.createElement('article');
      const label = document.createElement('strong');
      const body = document.createElement('p');
      article.dataset.role = item.role;
      if (item.role === 'user') article.className = 'mine';
      label.textContent = item.role === 'user' ? 'You' : 'Oracle';
      body.dir = 'auto';
      body.textContent = item.content;
      article.append(label, body);
      messages.append(article);
    }
    el('empty').hidden = items.length > 0;
    if (follow) history.scrollTop = history.scrollHeight;
  }

  function render(data, path) {
    const previous = state;
    if (!['unpaired', 'pending', 'paired'].includes(data.state)) throw new Error();
    show(data.state);
    if (state === 'paired') {
      busy = data.busy;
      el('peer').textContent = data.name;
      el('minutes').textContent = data.minutes + ' min left';
      if (el('notice').textContent !== data.note) el('notice').textContent = data.note;
      el('work').hidden = !busy;
      if (path === '/ask' || path === '/clear') draft.value = '';
      conversation(data.messages, path === '/ask' || previous !== 'paired');
      return;
    }
    el('device').textContent = data.name;
    if (state === 'pending') {
      el('gate-error').textContent = '';
      el('heading').textContent = 'Approve on your PC';
      el('guide').textContent = 'Open Pair requests in Oracle. Check that the device name matches, then approve within two minutes. This page will update automatically.';
    } else {
      el('heading').textContent = 'Pair this device';
      el('guide').textContent = 'Connect through Tailscale to chat with Oracle on your PC. Each device needs approval on the PC.';
      if (path === '/leave') el('gate-error').textContent = previous === 'pending' ? 'Request cancelled.' : 'Device disconnected.';
      else if (previous === 'pending') el('gate-error').textContent = 'The request expired or was declined.';
      else if (previous === 'paired') el('gate-error').textContent = 'The PC ended this pairing.';
      else if (previous !== state) el('gate-error').textContent = '';
    }
  }

  async function request(path, payload = {}) {
    const post = path !== '/state';
    if (operation) {
      if (!post || operation.post) return;
      operation.controller.abort(); // A manual action supersedes a background check.
    }
    clearTimeout(timer);
    const op = { post, controller: new AbortController() };
    operation = op;
    controls();
    const timeout = setTimeout(() => op.controller.abort(), 10000);
    try {
      const options = {
        method: post ? 'POST' : 'GET', signal: op.controller.signal, cache: 'no-store',
        redirect: 'error', mode: 'same-origin', credentials: 'omit', referrerPolicy: 'same-origin',
        headers: { 'X-Oracle-Device': '1', 'Content-Type': 'application/json' }
      };
      if (post) options.body = JSON.stringify(payload);
      const response = await fetch(path, options);
      const data = await response.json();
      if (operation !== op) return;
      if (response.ok) render(data, path);
      else if (post && [400, 409, 413, 429].includes(response.status)) {
        el(state === 'paired' ? 'notice' : 'gate-error').textContent = data.error;
      } else offline(data.error || 'Refresh to check access.');
    } catch (_) {
      if (operation === op) offline(post ? 'The action could not be confirmed. Check the chat before retrying.' : '');
    } finally {
      clearTimeout(timeout);
      if (operation === op) {
        operation = null;
        controls();
        timer = setTimeout(refresh, busy || state === 'pending' ? 2000 : 12000);
      }
    }
  }

  function refresh() { request('/state'); }
  function reset() {
    clearTimeout(timer);
    if (operation) operation.controller.abort();
    operation = null;
    offline('');
  }
  el('refresh').onclick = refresh;
  el('pair').onclick = () => request('/pair');
  el('withdraw').onclick = () => request('/leave');
  el('cancel').onclick = () => request('/cancel');
  el('clear').onclick = () => {
    if (confirm('Clear the conversation and draft on this device and stop any reply?')) request('/clear');
  };
  el('leave').onclick = () => {
    if (confirm('Disconnect this device and erase its chat? You’ll need PC approval to return.')) request('/leave');
  };
  draft.oninput = controls;
  draft.onkeydown = event => {
    if (event.key === 'Enter' && (event.ctrlKey || event.metaKey) && !event.isComposing) {
      event.preventDefault();
      if (!el('send').disabled) el('send').click();
    }
  };
  el('question').onsubmit = event => {
    event.preventDefault();
    if (!el('send').disabled) request('/ask', { message: draft.value.trim() });
  };
  window.addEventListener('offline', () => { reset(); timer = setTimeout(refresh, 12000); });
  window.addEventListener('online', refresh);
  window.addEventListener('pagehide', reset);
  window.addEventListener('pageshow', event => { if (event.persisted) refresh(); });
  refresh();
})();
