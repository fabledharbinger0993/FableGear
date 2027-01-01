/* ════════════════════════════════════════════════════════════════════════
   FableGear — shared / context_menu
   The app's right-click menu. One delegated listener for the whole window;
   rooms register what they want a right-click to do on their own elements
   (fgRegisterContextMenu) and this file draws the menu.

   Why it is ours and not the system's: the native window (pywebview, see
   main.py) runs with debug off, and in that mode pywebview empties the Mac
   WebView's own menu. So a right-click shows nothing at all unless a menu
   is registered here — including in text fields, which is why this file
   carries a Cut / Copy / Paste menu for them.

   Every menu names what it was opened on (kind + name in its header) and
   lights that element while it is open, so it is never a guess what an
   action is about to apply to.

   Shift + right-click skips all of this and lets the host's own menu show
   (a browser's Inspect, when the UI is opened in a tab).
   ──────────────────────────────────────────────────────────────────────── */

let _fgCtxEl = null;
let _fgCtxTarget = null;
const _fgCtxRegs = [];

function fgCloseContextMenu() {
  if (_fgCtxEl) { _fgCtxEl.remove(); _fgCtxEl = null; }
  if (_fgCtxTarget) { _fgCtxTarget.classList.remove('fg-ctx-target'); _fgCtxTarget = null; }
}

/* items: [{label, onClick, disabled, title, hint, danger, keepOpen, submenu} | {sep:true}]
     title    — a short note under the label. On a disabled item it is the
                reason the item is unavailable.
     hint     — right-aligned text, e.g. a keyboard shortcut.
     submenu  — the item opens a second level (draws a chevron).
   ctx:   {kind, name, target, keepFocus}
     kind/name — what the menu was opened on, shown in the header.
     target    — the element to light while the menu is open.
     keepFocus — leave keyboard focus where it is (text fields). */
function fgShowContextMenu(x, y, items, ctx) {
  const c = ctx || {};
  const target = c.target || null;
  fgCloseContextMenu();

  const menu = document.createElement('div');
  menu.className = 'fg-ctx-menu';
  menu.setAttribute('role', 'menu');
  // Keep focus (and a text field's selection) where it is when an item is pressed.
  menu.addEventListener('mousedown', (e) => e.preventDefault());

  if (c.kind || c.name) {
    const head = document.createElement('div');
    head.className = 'fg-ctx-head';
    if (c.kind) {
      const k = document.createElement('span');
      k.className = 'fg-ctx-kind';
      k.textContent = c.kind;
      head.appendChild(k);
    }
    if (c.name) {
      const n = document.createElement('span');
      n.className = 'fg-ctx-name';
      n.textContent = c.name;
      n.title = c.name;
      head.appendChild(n);
    }
    menu.appendChild(head);
    menu.setAttribute('aria-label', [c.kind, c.name].filter(Boolean).join(': '));
  }

  const body = document.createElement('div');
  body.className = 'fg-ctx-body';
  items.forEach(it => {
    if (it.sep) {
      const hr = document.createElement('div');
      hr.className = 'fg-ctx-sep';
      hr.setAttribute('role', 'separator');
      body.appendChild(hr);
      return;
    }
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'fg-ctx-item' + (it.danger ? ' fg-ctx-danger' : '');
    btn.setAttribute('role', 'menuitem');
    const label = document.createElement('span');
    label.className = 'fg-ctx-label';
    label.textContent = it.label;
    btn.appendChild(label);
    if (it.hint || it.submenu) {
      const hint = document.createElement('span');
      hint.className = 'fg-ctx-hint';
      hint.textContent = it.submenu ? '›' : it.hint;
      btn.appendChild(hint);
    }
    if (it.title) {
      const note = document.createElement('span');
      note.className = 'fg-ctx-note';
      note.textContent = it.title;
      btn.appendChild(note);
    }
    if (it.disabled) {
      // aria-disabled, not disabled: the item stays reachable so its reason can be read.
      btn.setAttribute('aria-disabled', 'true');
    } else {
      btn.addEventListener('click', (e) => {
        e.stopPropagation();
        if (it.keepOpen) { it.onClick(); return; }
        fgCloseContextMenu();
        it.onClick();
      });
    }
    body.appendChild(btn);
  });
  menu.appendChild(body);
  document.body.appendChild(menu);

  const r = menu.getBoundingClientRect();
  menu.style.left = Math.max(4, Math.min(x, window.innerWidth - r.width - 4)) + 'px';
  menu.style.top = Math.max(4, Math.min(y, window.innerHeight - r.height - 4)) + 'px';
  _fgCtxEl = menu;
  if (target) { target.classList.add('fg-ctx-target'); _fgCtxTarget = target; }
  if (!c.keepFocus) menu.querySelector('.fg-ctx-item:not([aria-disabled])')?.focus();
}

/* Second level (a playlist or folder choice), drawn in place of the first. */
function fgContextPicker(x, y, ctx, title, choices, onPick, backItems) {
  const items = [
    { label: '‹ Back', keepOpen: true, onClick: () => fgShowContextMenu(x, y, backItems, ctx) },
    { sep: true },
  ];
  if (!choices.length) items.push({ label: `No ${title} yet`, disabled: true });
  choices.forEach(c => items.push({ label: c.label, onClick: () => onPick(c) }));
  fgShowContextMenu(x, y, items, ctx);
}

/* Register a menu. build(el, event) returns {kind, name, items, target?,
   keepFocus?}, true if it opened a menu itself, or null to let the next
   registration try. Lower priority runs
   first; rooms use the default and the catch-all sits last. */
function fgRegisterContextMenu(selector, build, priority) {
  _fgCtxRegs.push({ selector, build, priority: priority == null ? 50 : priority });
  _fgCtxRegs.sort((a, b) => a.priority - b.priority);
}

function _fgCtxToast(msg, type) { if (typeof showToast === 'function') showToast(msg, type); }

/* ── Text fields ──────────────────────────────────────────────────────── */

function _fgCtxIsTextField(el) {
  if (el.matches('textarea')) return true;
  return el.matches('input') && /^(text|search|number|url|email|tel|password|)$/.test(el.getAttribute('type') || '');
}

function _fgCtxFieldSelection(el) {
  try { return el.selectionEnd > el.selectionStart; }
  catch (_) { return !!el.value; }   // number fields expose no selection range
}

fgRegisterContextMenu('input, textarea', (el) => {
  if (!_fgCtxIsTextField(el)) return null;
  const locked = el.readOnly || el.disabled;
  const hasSel = _fgCtxFieldSelection(el);
  const secret = el.type === 'password';
  const run = (cmd) => { el.focus(); document.execCommand(cmd); };
  return {
    kind: 'Text field',
    name: el.getAttribute('aria-label') || el.placeholder || '',
    keepFocus: true,
    items: [
      { label: 'Cut', hint: '⌘X', disabled: locked || !hasSel || secret, onClick: () => run('cut') },
      { label: 'Copy', hint: '⌘C', disabled: !hasSel || secret, onClick: () => run('copy') },
      { label: 'Paste', hint: '⌘V', disabled: locked, onClick: async () => {
          el.focus();
          try {
            const text = await navigator.clipboard.readText();
            if (text) document.execCommand('insertText', false, text);
          } catch (_) {
            _fgCtxToast('Press ⌘V to paste here.', 'info');
          }
        } },
      { sep: true },
      { label: 'Select all', hint: '⌘A', disabled: !el.value, onClick: () => { el.focus(); el.select(); } },
    ],
  };
}, 10);

/* ── Highlighted text (log lines, readouts, messages) ─────────────────── */

fgRegisterContextMenu('body', (el, e) => {
  const sel = window.getSelection();
  const text = sel ? sel.toString() : '';
  if (!text.trim() || !(e.target instanceof Node) || !sel.containsNode(e.target, true)) return null;
  const flat = text.trim().replace(/\s+/g, ' ');
  return {
    kind: 'Selected text',
    name: flat.length > 60 ? flat.slice(0, 57) + '…' : flat,
    keepFocus: true,
    items: [
      { label: 'Copy', hint: '⌘C', onClick: () => document.execCommand('copy') },
    ],
  };
}, 60);

/* ── Queue items (the staging panel is open in both rooms) ────────────── */

fgRegisterContextMenu('.staging-item[data-path]', (el) => ({
  kind: 'Queue item',
  name: el.querySelector('.staging-item-name')?.textContent || '',
  target: el,
  items: [
    { label: 'Remove from queue', onClick: () => stagingRemovePath(el.dataset.path) },
    { sep: true },
    { label: 'Clear the whole queue…', danger: true, onClick: () => stagingClear() },
  ],
}));

/* ── Anywhere else ────────────────────────────────────────────────────── */

fgRegisterContextMenu('body', () => {
  const inRecord = document.body.classList.contains('fg-space-record');
  const items = [];
  if (typeof setFableGearSpace === 'function') {
    items.push(inRecord
      ? { label: 'Go to Chop Shop', onClick: () => setFableGearSpace('chop') }
      : { label: 'Go to Record Room', onClick: () => setFableGearSpace('record') });
    items.push({ sep: true });
  }
  if (typeof toggleStagingPanel === 'function') items.push({ label: 'Show the queue', onClick: () => toggleStagingPanel() });
  if (typeof openUndoPanel === 'function') items.push({ label: 'Undo history', onClick: () => openUndoPanel() });
  if (typeof openSettings === 'function') items.push({ label: 'Settings', onClick: () => openSettings() });
  if (!items.length) return null;
  return { kind: 'FableGear', name: inRecord ? 'Record Room' : 'Chop Shop', items };
}, 100);

/* ── Wiring ───────────────────────────────────────────────────────────── */

document.addEventListener('contextmenu', (e) => {
  // A control that handles its own right-click (deck hot-cue pads) already did.
  if (e.defaultPrevented || e.shiftKey) return;
  const t = e.target;
  if (!(t instanceof Element)) return;
  if (t.closest('.fg-ctx-menu')) { e.preventDefault(); return; }
  for (const reg of _fgCtxRegs) {
    const el = t.closest(reg.selector);
    if (!el) continue;
    const spec = reg.build(el, e);
    if (!spec) continue;
    e.preventDefault();
    if (spec === true) return;   // the builder opened its own menu
    // Opened from the keyboard (Menu key, Shift+F10) there is no pointer position.
    let x = e.clientX, y = e.clientY;
    if (!x && !y) { const r = el.getBoundingClientRect(); x = r.left + 12; y = r.bottom - 4; }
    fgShowContextMenu(x, y, spec.items, spec);
    return;
  }
  fgCloseContextMenu();
});

document.addEventListener('click', (e) => { if (_fgCtxEl && !e.target.closest('.fg-ctx-menu')) fgCloseContextMenu(); });
document.addEventListener('keydown', (e) => {
  if (!_fgCtxEl) return;
  if (e.key === 'Escape') { fgCloseContextMenu(); return; }
  const move = { ArrowDown: 1, ArrowUp: -1, Home: 'first', End: 'last' }[e.key];
  if (!move) return;
  const live = [..._fgCtxEl.querySelectorAll('.fg-ctx-item')];
  if (!live.length) return;
  e.preventDefault();
  const at = live.indexOf(document.activeElement);
  let next;
  if (move === 'first') next = 0;
  else if (move === 'last') next = live.length - 1;
  else next = at < 0 ? (move > 0 ? 0 : live.length - 1) : (at + move + live.length) % live.length;
  live[next].focus();
});
window.addEventListener('blur', fgCloseContextMenu);
window.addEventListener('resize', fgCloseContextMenu);
document.addEventListener('scroll', (e) => {
  if (_fgCtxEl && !(e.target instanceof Element && e.target.closest('.fg-ctx-menu'))) fgCloseContextMenu();
}, true);
