/* ════════════════════════════════════════════════════════════════════════
   FableGear — record_room / context_menu
   What a right-click does in the Record Room: tracks, playlists/folders,
   the empty parts of the library, and drives. The menu itself (drawing,
   placement, keyboard) is static/shared/context_menu.js; this file only
   registers the Record Room's entries with it.
   Every write is an explicit click on a menu item, destructive ones sit
   last in their menu and ask for confirmation first.
   ──────────────────────────────────────────────────────────────────────── */

function _fgCtxDb() { return window._leDbSource || 'fablegear'; }
function _fgCtxIsFg() { return _fgCtxDb() === 'fablegear'; }
function _fgCtxQ() { return `db=${encodeURIComponent(_fgCtxDb())}`; }

function _fgCtxTreeNodes(type) {
  return [...document.querySelectorAll(`#le-playlist-tree .le-tree-item[data-type="${type}"]`)].map(b => ({
    id: b.dataset.id,
    label: b.querySelector('.le-tree-label')?.textContent || b.dataset.id,
  }));
}

async function _fgCtxFetch(url, opts, failMsg) {
  try {
    const res = await fetch(url, opts);
    const data = await res.json().catch(() => ({}));
    if (!res.ok) { _fgCtxToast(data.error || failMsg, 'error'); return null; }
    return data;
  } catch (_) {
    _fgCtxToast(failMsg, 'error');
    return null;
  }
}

/* ── Tracks ───────────────────────────────────────────────────────────── */

function _fgCtxTrackTargets(row) {
  const id = row.dataset.id;
  if (!_leSelectedTrackIds.has(id)) {
    _leSelectedTrackIds.clear();
    _leSelectedTrackIds.add(id);
    if (typeof _leSyncSelectionUi === 'function') _leSyncSelectionUi();
  }
  return [..._leSelectedTrackIds];
}

function _fgCtxTrackMenu(x, y, row) {
  const ids = _fgCtxTrackTargets(row);
  const n = ids.length;
  const plural = n === 1 ? 'track' : `${n} tracks`;
  const fg = _fgCtxIsFg();
  const fgOnly = fg ? '' : 'Only for the FableGear library';
  const inPlaylist = _leActiveNodeType === 'playlist' && !!_leActivePlaylistId;
  const first = _leAllTracks.find(t => String(t.id) === ids[0]);
  const ctx = {
    kind: n === 1 ? 'Track' : `${n} tracks`,
    name: n === 1 ? [first?.title, first?.artist].filter(Boolean).join(' — ') : 'Selected in this view',
    target: row,
  };
  const canDeck = n === 1 && typeof deckLoadTrack === 'function';
  const toDeck = (deck) => {
    if (typeof deckSetPanel === 'function') deckSetPanel(true);
    deckLoadTrack(ids[0], first || {}, deck, { play: false });
  };
  const items = [];

  items.push(
    { label: 'Load to Deck A', disabled: !canDeck, title: n !== 1 ? 'Pick a single track' : '', onClick: () => toDeck('a') },
    { label: 'Load to Deck B', disabled: !canDeck, title: n !== 1 ? 'Pick a single track' : '', onClick: () => toDeck('b') },
    { sep: true },
    { label: 'Add to playlist', submenu: true, keepOpen: true, onClick: () => fgContextPicker(x, y, ctx, 'playlists', _fgCtxTreeNodes('playlist'), async (c) => {
        const d = await _fgCtxFetch(`/api/library/playlists/${encodeURIComponent(c.id)}/tracks?${_fgCtxQ()}`, {
          method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ track_ids: ids }),
        }, 'Could not add tracks to playlist.');
        if (!d) return;
        if (d.added > 0) _fgCtxToast(`Added ${d.added} to “${c.label}”.`, 'success');
        else if (d.missing && d.missing.length) _fgCtxToast('Not in your Rekordbox library yet — import it there first.', 'info');
        else _fgCtxToast(`Already in “${c.label}”.`, 'info');
        if (typeof leLoadLibrary === 'function') leLoadLibrary();
      }, items) },
    { label: 'Remove from this playlist', disabled: !inPlaylist, title: inPlaylist ? '' : 'Open a playlist first',
      onClick: () => { if (typeof leRemoveSelectionFromActivePlaylist === 'function') leRemoveSelectionFromActivePlaylist(); } },
    { label: 'Send to Chop Shop queue', onClick: () => {
        const paths = _leAllTracks.filter(t => _leSelectedTrackIds.has(String(t.id)) && t.file_path).map(t => t.file_path);
        if (!paths.length) { _fgCtxToast('Selected tracks have no file on disk.', 'error'); return; }
        stagingAddPath(paths);
      } },
    { sep: true },
    { label: 'Analyse BPM & key', disabled: !fg, title: fg ? 'Iron reads the audio and saves to the library' : fgOnly, onClick: async () => {
        let done = 0;
        for (const id of ids) {
          const d = await _fgCtxFetch(`/api/library/tracks/${encodeURIComponent(id)}/analyze?${_fgCtxQ()}`, {
            method: 'POST', headers: { 'X-FableGear-Request': 'record-room' },
          }, 'Could not analyse track.');
          if (d) done++;
        }
        if (done) { _fgCtxToast(`Analysed ${done} track${done === 1 ? '' : 's'}.`, 'success'); _leTracksLoaded = false; await leLoadLibrary(); }
      } },
    { label: 'Write BPM & key to file tags', disabled: !fg, title: fg ? 'Anvil changes the audio file’s tags' : fgOnly, onClick: async () => {
        let done = 0;
        for (const id of ids) {
          const d = await _fgCtxFetch(`/api/library/tracks/${encodeURIComponent(id)}/tags?${_fgCtxQ()}`, {
            method: 'POST', headers: { 'X-FableGear-Request': 'record-room' },
          }, 'Could not write tags.');
          if (d) done++;
        }
        if (done) _fgCtxToast(`Wrote tags for ${done} track${done === 1 ? '' : 's'}.`, 'success');
      } },
    { sep: true },
    { label: 'Find duplicates', disabled: !fg || n !== 1, title: fg ? (n !== 1 ? 'Pick a single track' : '') : fgOnly,
      onClick: async () => {
        const d = await _fgCtxFetch(`/api/library/tracks/${encodeURIComponent(ids[0])}/duplicates?${_fgCtxQ()}`, {}, 'Could not search for duplicates.');
        if (!d) return;
        if (!d.duplicates.length) { _fgCtxToast('No duplicates found.', 'info'); return; }
        leSetTrackView([first, ...d.duplicates].filter(Boolean), `Duplicates of “${first?.title || 'track'}”`);
        _fgCtxToast(`${d.duplicates.length} possible duplicate${d.duplicates.length === 1 ? '' : 's'} found.`, 'info');
      } },
    { label: 'Create duplicate', disabled: !fg, title: fgOnly, onClick: async () => {
        let made = 0;
        for (const id of ids) {
          const d = await _fgCtxFetch(`/api/library/tracks/${encodeURIComponent(id)}/duplicate?${_fgCtxQ()}`, { method: 'POST' }, 'Could not duplicate track.');
          if (d) made++;
        }
        if (made) { _fgCtxToast(`Created ${made} duplicate${made === 1 ? '' : 's'}.`, 'success'); _leTracksLoaded = false; await leLoadLibrary(); }
      } },
    { sep: true },
    { label: 'Remove from library…', danger: true, disabled: !fg, title: fg ? 'The audio file stays on disk' : fgOnly, onClick: async () => {
        if (!confirm(`Remove ${plural} from the FableGear database?\n\nThe audio file${n === 1 ? '' : 's'} stay on disk.`)) return;
        let removed = 0;
        for (const id of ids) {
          const d = await _fgCtxFetch(`/api/library/tracks/${encodeURIComponent(id)}?${_fgCtxQ()}`, { method: 'DELETE' }, 'Could not remove track.');
          if (d) removed++;
        }
        if (removed) { _fgCtxToast(`Removed ${removed} from the database.`, 'success'); _leTracksLoaded = false; await leLoadLibrary(); }
      } },
  );
  fgShowContextMenu(x, y, items, ctx);
}

/* ── Playlists / folders ──────────────────────────────────────────────── */

async function _fgCtxReloadTree() {
  _leTracksLoaded = false;
  if (typeof leLoadLibrary === 'function') await leLoadLibrary();
}

function _fgCtxPlaylistMenu(x, y, btn) {
  const id = btn.dataset.id;
  const isFolder = btn.dataset.type === 'folder';
  const name = btn.querySelector('.le-tree-label')?.textContent || 'playlist';
  const fg = _fgCtxIsFg();
  const fgOnly = fg ? '' : 'Only for the FableGear library';
  const kind = isFolder ? 'folder' : 'playlist';
  const ctx = { kind: isFolder ? 'Folder' : 'Playlist', name, target: btn };
  const items = [];
  items.push(
    { label: isFolder ? 'Open folder' : 'Open playlist', onClick: () => btn.click() },
    { label: 'Rename…', onClick: () => {
        btn.click();
        if (typeof leRenameActivePlaylist === 'function') leRenameActivePlaylist();
      } },
    { label: `Duplicate ${kind}`, disabled: !fg, title: fgOnly, onClick: async () => {
        const d = await _fgCtxFetch(`/api/library/playlists/${encodeURIComponent(id)}/duplicate?${_fgCtxQ()}`, { method: 'POST' }, `Could not duplicate ${kind}.`);
        if (d) { _fgCtxToast(`Duplicated “${name}”.`, 'success'); await _fgCtxReloadTree(); }
      } },
    { label: 'Move into folder', submenu: true, disabled: !fg, title: fgOnly, keepOpen: true, onClick: () => {
        const folders = [{ id: '', label: 'Top level' }, ..._fgCtxTreeNodes('folder').filter(f => f.id !== id)];
        fgContextPicker(x, y, ctx, 'folders', folders, async (c) => {
          const d = await _fgCtxFetch(`/api/library/playlists/${encodeURIComponent(id)}/move?${_fgCtxQ()}`, {
            method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ parent_id: c.id || null }),
          }, `Could not move ${kind}.`);
          if (d) { _fgCtxToast(`Moved “${name}” to ${c.label}.`, 'success'); await _fgCtxReloadTree(); }
        }, items);
      } },
    { sep: true },
    { label: 'Export to USB…', disabled: isFolder, title: isFolder ? 'Pick a playlist, not a folder' : '', onClick: async () => {
        if (typeof leOpenExportModal !== 'function') return;
        await leOpenExportModal();
        document.querySelectorAll('.le-export-pl-cb').forEach(cb => { cb.checked = cb.value === id; });
        if (typeof _leExportUpdateSubmit === 'function') _leExportUpdateSubmit();
      } },
    { label: 'Export as Rekordbox XML', disabled: !fg, title: fgOnly, onClick: () => {
        const a = document.createElement('a');
        a.href = `/api/library/playlists/${encodeURIComponent(id)}/export.xml?${_fgCtxQ()}`;
        a.download = '';
        document.body.appendChild(a);
        a.click();
        a.remove();
      } },
    { sep: true },
    { label: `Delete ${kind}…`, danger: true, title: isFolder ? 'What is inside moves to the top level' : 'The tracks stay in the library', onClick: async () => {
        if (!confirm(`Delete ${kind} “${name}”?${isFolder ? '\n\nItems inside move to the top level.' : '\n\nThe tracks themselves are not deleted.'}`)) return;
        const d = await _fgCtxFetch(`/api/library/playlists/${encodeURIComponent(id)}?${_fgCtxQ()}`, { method: 'DELETE' }, `Could not delete ${kind}.`);
        if (d) { _fgCtxToast(`Deleted “${name}”.`, 'success'); await _fgCtxReloadTree(); }
      } },
  );
  fgShowContextMenu(x, y, items, ctx);
}

/* ── Empty parts of the library ───────────────────────────────────────── */

function _fgCtxLibraryItems() {
  return [
    { label: 'New playlist', onClick: () => leStartCreate('playlist') },
    { label: 'New folder', onClick: () => leStartCreate('folder') },
    { sep: true },
    { label: 'Reload library', onClick: () => leLoadLibrary() },
  ];
}

function _fgCtxTrackListItems() {
  const shown = (typeof _leRenderRows !== 'undefined' && _leRenderRows || []).length;
  const picked = _leSelectedTrackIds.size;
  return [
    { label: 'Select all shown', hint: shown ? String(shown) : '', disabled: !shown, title: shown ? '' : 'Nothing is listed', onClick: () => leToggleSelectAll(true) },
    { label: 'Clear selection', hint: picked ? String(picked) : '', disabled: !picked, title: picked ? '' : 'Nothing is selected', onClick: () => leToggleSelectAll(false) },
    { sep: true },
    { label: 'Clear filters', onClick: () => leClearFilters() },
    { label: 'Reload library', onClick: () => leLoadLibrary() },
  ];
}

/* ── External drives ──────────────────────────────────────────────────── */

const _FG_HIDDEN_DRIVES_KEY = 'fg_hidden_drives';

function fgHiddenDrives() {
  try { return new Set(JSON.parse(localStorage.getItem(_FG_HIDDEN_DRIVES_KEY) || '[]')); }
  catch (_) { return new Set(); }
}

/* Drop entries for drives that are no longer mounted, so a re-plugged drive reappears. */
function fgPruneHiddenDrives(currentPaths) {
  const keep = [...fgHiddenDrives()].filter(p => currentPaths.includes(p));
  try { localStorage.setItem(_FG_HIDDEN_DRIVES_KEY, JSON.stringify(keep)); } catch (_) { /* non-fatal */ }
  return new Set(keep);
}

function _fgCtxDriveMenu(x, y, card) {
  const path = card.dataset.path;
  const name = card.dataset.name || path;
  fgShowContextMenu(x, y, [
    { label: 'Open drive', onClick: () => card.click() },
    { sep: true },
    { label: 'Hide in FableGear', title: 'The drive stays mounted on the computer', onClick: () => {
        const hidden = fgHiddenDrives(); hidden.add(path);
        try { localStorage.setItem(_FG_HIDDEN_DRIVES_KEY, JSON.stringify([...hidden])); } catch (_) { /* non-fatal */ }
        _fgCtxToast(`“${name}” ejected from FableGear.`, 'success');
        if (typeof leFsBrowse === 'function') leFsBrowse(null);
      } },
    { label: 'Eject from computer…', danger: true, title: 'Safe to unplug afterwards', onClick: async () => {
        if (!confirm(`Eject “${name}” from the computer?\n\nMake sure nothing is still copying to it.`)) return;
        const d = await _fgCtxFetch('/api/drives/eject', {
          method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ path }),
        }, 'Could not eject drive.');
        if (d) { _fgCtxToast(`“${name}” ejected. It is safe to remove.`, 'success'); if (typeof leFsBrowse === 'function') leFsBrowse(null); }
      } },
  ], { kind: 'Drive', name, target: card });
}

/* ── Wiring ───────────────────────────────────────────────────────────── */

const _fgCtxAt = (e, el) => (e.clientX || e.clientY)
  ? [e.clientX, e.clientY]
  : [el.getBoundingClientRect().left + 12, el.getBoundingClientRect().bottom - 4];

/* These open their own menu: the second level (playlist / folder choice)
   needs the position and the first-level items to come back to. */
function _fgCtxOwn(open) {
  return (el, e) => {
    const [x, y] = _fgCtxAt(e, el);
    open(x, y, el);
    return true;
  };
}

fgRegisterContextMenu('.le-vol-card[data-path]', _fgCtxOwn(_fgCtxDriveMenu));
fgRegisterContextMenu('#le-playlist-tree .le-tree-item[data-id]', _fgCtxOwn(_fgCtxPlaylistMenu));
fgRegisterContextMenu('.le-track-row[data-id]', _fgCtxOwn(_fgCtxTrackMenu));
fgRegisterContextMenu('.le-fs-track-row[data-path]', (row) => ({
  kind: 'File',
  name: row.querySelector('.le-track-title, .le-col-title')?.textContent?.trim() || '',
  target: row,
  items: [
    { label: 'Send to Chop Shop queue', onClick: () => stagingAddPath(row.dataset.path) },
  ],
}));
fgRegisterContextMenu('#le-sidebar-db', () => ({ kind: 'Library', name: 'Playlists', items: _fgCtxLibraryItems() }), 55);
fgRegisterContextMenu('#le-track-list, .le-track-header', () => ({ kind: 'Library', name: 'Track list', items: _fgCtxTrackListItems() }), 55);
