// Tavern Card Studio — main UI controller.

import {
  blankCard, normalizeCard, normalizeEntry, normalizeBook, emptyBook, ensureBook, bookHasContent,
  getInitials, analyzeCard, FIELD_LABELS, splitKeywords, uniqueStrings, toStrList, TEXT_FIELDS
} from './card.js';
import { TEMPLATES, newCardFromTemplate } from './templates.js';
import {
  AI_PRESETS, AI_STYLES, loadConfig, saveConfig, configReady, configUsable, configStatusText,
  streamChat, fetchModels, buildFieldMessages, buildWholeCardMessages,
  parseTagsResult, parseGreetingsResult, parseLoreResult, parseGeneratedCard
} from './ai.js';

const PROJECT_KEY = 'tcs.project.v1';
const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

const state = {
  card: blankCard(),
  avatar: null,
  libraryId: null,
  exportFormat: 'v2',
  dirty: false,
  draftError: false,
  section: 'profile',
  aiConfig: loadConfig(),
  fieldAI: null,
  wholeAI: null,
  confirmResolve: null,
  aiKeyVisible: false,
  settingsTested: false,
  restored: false
};

let autosaveTimer = null;
let toastSeq = 0;

// --------------------------------------------------------------------------- //
// Small utilities
// --------------------------------------------------------------------------- //

const ICON_PATHS = {
  sparkles: '#i-sparkles', check: '#i-check', warn: '#i-alert', info: '#i-info', x: '#i-x',
  folder: '#i-folder', copy: '#i-copy', clock: '#i-clock', trash: '#i-trash', wand: '#i-wand',
  book: '#i-book', image: '#i-image', arrow: '#i-arrow', json: '#i-json', refresh: '#i-refresh'
};

function icon(name, cls = '') {
  return `<svg class="icon ${cls}" aria-hidden="true"><use href="${ICON_PATHS[name] || '#i-info'}"></use></svg>`;
}

function escapeHtml(value) {
  return String(value ?? '').replace(/[&<>"']/g, (ch) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[ch]));
}

function escapeAttr(value) {
  return escapeHtml(value).replace(/\n/g, '&#10;').replace(/\r/g, '&#13;');
}

function getByPath(obj, path) {
  return path.split('.').reduce((acc, key) => (acc == null ? undefined : acc[key]), obj);
}

function setByPath(obj, path, value) {
  const parts = path.split('.');
  let cur = obj;
  for (let i = 0; i < parts.length - 1; i += 1) {
    const key = parts[i];
    if (!cur[key] || typeof cur[key] !== 'object') cur[key] = {};
    cur = cur[key];
  }
  cur[parts[parts.length - 1]] = value;
}

function clamp(num, min, max) {
  return Math.max(min, Math.min(max, num));
}

function sanitizeStem(name) {
  const text = String(name || '').trim()
    .replace(/[\\/:*?"<>|\x00-\x1f]+/g, '')
    .replace(/\s+/g, '_')
    .replace(/[^\w\u3400-\u9fff\-]+/g, '-')
    .replace(/^[-_.]+|[-_.]+$/g, '')
    .slice(0, 60);
  return text || 'character';
}

function formatBytes(bytes) {
  if (!Number.isFinite(bytes)) return '';
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(2)} MB`;
}

function formatTime(iso) {
  if (!iso) return '';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '';
  const now = new Date();
  const sameDay = d.toDateString() === now.toDateString();
  const pad = (n) => String(n).padStart(2, '0');
  if (sameDay) return `今天 ${pad(d.getHours())}:${pad(d.getMinutes())}`;
  const sameYear = d.getFullYear() === now.getFullYear();
  return sameYear ? `${d.getMonth() + 1}月${d.getDate()}日 ${pad(d.getHours())}:${pad(d.getMinutes())}` : `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}

function toast(message, type = 'info', timeout = 3600) {
  const stack = $('#toastStack');
  if (!stack) return;
  const el = document.createElement('div');
  el.className = `toast ${type}`;
  el.innerHTML = `${icon(type === 'success' ? 'check' : type === 'error' ? 'warn' : 'info')}<span>${escapeHtml(message)}</span>`;
  const liveToasts = stack.querySelectorAll('.toast:not(.leaving)');
  if (liveToasts.length >= 4) liveToasts[0].remove();
  stack.appendChild(el);
  const id = ++toastSeq;
  el.dataset.toastId = String(id);
  setTimeout(() => {
    el.classList.add('leaving');
    setTimeout(() => el.remove(), 240);
  }, timeout);
}

async function apiJson(url, options = {}) {
  let res;
  try {
    res = await fetch(url, options);
  } catch (err) {
    throw new Error('无法连接本地后端服务，请确认程序仍在运行');
  }
  let data = null;
  const text = await res.text();
  if (text) {
    try { data = JSON.parse(text); } catch (err) { /* non-JSON */ }
  }
  if (!res.ok || (data && data.ok === false)) {
    const message = (data && (data.error || data.detail || data.message)) || `请求失败（HTTP ${res.status}）`;
    throw new Error(typeof message === 'string' ? message : JSON.stringify(message));
  }
  return data || {};
}

function postJson(url, payload) {
  return apiJson(url, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload)
  });
}

// --------------------------------------------------------------------------- //
// Draft / save state
// --------------------------------------------------------------------------- //

function readDraft() {
  try {
    const raw = localStorage.getItem(PROJECT_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw);
    if (!parsed || typeof parsed !== 'object' || !parsed.card || typeof parsed.card !== 'object') return null;
    return parsed;
  } catch (err) {
    return null;
  }
}

function saveDraftNow() {
  const payload = {
    card: state.card,
    avatar: state.avatar,
    libraryId: state.libraryId,
    exportFormat: state.exportFormat,
    dirty: state.dirty,
    section: state.section,
    savedAt: Date.now()
  };
  try {
    localStorage.setItem(PROJECT_KEY, JSON.stringify(payload));
    state.draftError = false;
  } catch (err) {
    // Oversized avatars can exceed the ~5MB localStorage cap; keep the text draft.
    try {
      localStorage.setItem(PROJECT_KEY, JSON.stringify({ ...payload, avatar: null }));
      state.draftError = false;
    } catch (err2) {
      state.draftError = true;
    }
  }
  updateSaveState();
}

function scheduleDraftSave() {
  clearTimeout(autosaveTimer);
  autosaveTimer = setTimeout(() => { autosaveTimer = null; saveDraftNow(); }, 650);
}

function updateSaveState() {
  const el = $('#saveState');
  if (!el) return;
  el.classList.toggle('dirty', state.dirty && !state.draftError);
  el.classList.toggle('error', state.draftError);
  const span = $('span', el);
  if (span) {
    if (state.draftError) span.textContent = '草稿保存失败';
    else if (state.dirty) span.textContent = '草稿已自动保存';
    else if (state.libraryId) span.textContent = '已保存到作品库';
    else span.textContent = '新角色草稿';
  }
}

function touch() {
  state.dirty = true;
  clearTimeout(autosaveTimer);
  autosaveTimer = setTimeout(() => { autosaveTimer = null; saveDraftNow(); }, 650);
  updateSaveState();
  updateCounters();
  updatePreview();
  updateNavDots();
}

// --------------------------------------------------------------------------- //
// Form sync + rendering
// --------------------------------------------------------------------------- //

function populateStaticSelects() {
  const styleOptions = AI_STYLES.map(([value, label]) => `<option value="${value}">${escapeHtml(label)}</option>`).join('');
  $('#aiStyle').innerHTML = styleOptions;
  $('#aiWholeStyle').innerHTML = styleOptions;
  $('#aiStyle').value = 'auto';
  $('#aiWholeStyle').value = 'auto';
}

function syncFormFromState() {
  $$('[data-bind]').forEach((el) => {
    const path = el.dataset.bind;
    const value = getByPath(state.card, path);
    if (el.type === 'checkbox') {
      el.checked = Boolean(value);
    } else if (el.tagName === 'SELECT') {
      el.value = value == null ? '' : String(value);
      if (el.value !== String(value ?? '')) el.value = el.options[0]?.value || '';
    } else if (el.type === 'range') {
      el.value = value ?? 0.5;
    } else {
      el.value = value == null ? '' : String(value);
    }
  });
  const talk = Number(state.card.extensions?.talkativeness ?? 0.5);
  $('#talkRange').value = String(talk);
  $('#talkValue').textContent = talk.toFixed(2).replace(/0$/, '').replace(/\.$/, '.0');
  $('#favToggle').checked = Boolean(state.card.extensions?.fav);
  renderTags();
  renderGreetings();
  renderBookSettings();
  renderLore();
  renderExtJson();
  updateCounters();
}

function updateCounters() {
  $$('[data-count-for]').forEach((el) => {
    const value = getByPath(state.card, el.dataset.countFor);
    el.textContent = `${String(value || '').length} 字`;
  });
}

function updateCoverUI() {
  const initial = getInitials(state.card.name);
  const coverImg = $('#coverImg');
  const coverFallback = $('#coverFallback');
  const previewImg = $('#previewCoverImg');
  const previewFallback = $('#previewCoverFallback');
  $('#coverInitial').textContent = initial;
  $('#previewInitial').textContent = initial;
  if (state.avatar) {
    coverImg.src = state.avatar;
    coverImg.hidden = false;
    coverFallback.hidden = true;
    previewImg.src = state.avatar;
    previewImg.hidden = false;
    previewFallback.hidden = true;
  } else {
    coverImg.hidden = true;
    coverImg.removeAttribute('src');
    coverFallback.hidden = false;
    previewImg.hidden = true;
    previewImg.removeAttribute('src');
    previewFallback.hidden = false;
  }
}

function updatePreview() {
  const card = state.card;
  const analysis = analyzeCard(card);
  const name = (card.name || '').trim();
  const creator = (card.creator || '').trim();

  updateCoverUI();
  $('#docTitle').textContent = name || '未命名角色';
  $('#previewName').textContent = name || '未命名角色';
  $('#previewCreator').textContent = creator ? `BY ${creator.toUpperCase()}` : 'TAVERN CHARACTER';
  const version = (card.character_version || '').trim();
  $('#previewVersion').textContent = version ? `v${version.replace(/^v/i, '')}` : '';
  $('#previewVersion').hidden = !version;

  const tags = card.tags.slice(0, 7);
  const tagsHtml = tags.map((t) => `<span>${escapeHtml(t)}</span>`).join('');
  $('#previewTags').innerHTML = tagsHtml + (card.tags.length > 7 ? `<span class="more">+${card.tags.length - 7}</span>` : '');

  const desc = (card.description || '').trim();
  $('#previewDesc').textContent = desc || '还没有角色描述。可以从「人格设定」开始写，或让 AI 根据一句灵感生成整张卡。';

  const shortName = name.split(/[·\-—|｜]/)[0].trim() || name || '角色';
  $('#previewChatName').textContent = shortName;
  $('#previewChatAvatar').textContent = getInitials(name);
  const firstMes = (card.first_mes || '').trim();
  $('#previewFirstMes').textContent = firstMes || '开场白会显示在这里…';

  $('#statTokens').textContent = String(analysis.stats.tokens);
  $('#statChars').textContent = String(analysis.stats.chars);
  $('#statLore').textContent = String(analysis.stats.lore_entries);
  $('#statGreetings').textContent = String(analysis.stats.alternate_greetings);

  $('#scoreValue').textContent = `${analysis.score}%`;
  $('#scoreBar').style.width = `${analysis.score}%`;

  const checklist = analysis.checklist.slice(0, 4).map((item) => {
    const ic = item.level === 'ok' ? 'check' : item.level === 'warn' ? 'warn' : 'info';
    return `<div class="check-item ${item.level}">${icon(ic)}<span>${escapeHtml(item.text)}</span></div>`;
  }).join('');
  const more = analysis.extraSuggestions > 0 ? `<div class="check-more">还有 ${analysis.extraSuggestions} 条小建议，导出前可在导出面板查看</div>` : '';
  $('#checklist').innerHTML = checklist + more;

  const badge = $('#previewFormatBadge');
  if (badge) badge.textContent = state.exportFormat === 'v3' ? 'V3 新版' : 'V2 通用';
}

function updateNavDots() {
  const c = state.card;
  const bookEntries = (c.character_book && Array.isArray(c.character_book.entries)) ? c.character_book.entries : [];
  const map = {
    profile: Boolean((c.name || '').trim()),
    persona: Boolean((c.description || '').trim()),
    dialogue: Boolean((c.first_mes || '').trim()),
    directives: Boolean((c.system_prompt || '').trim() || (c.post_history_instructions || '').trim() || (c.extensions?.depth_prompt?.prompt || '').trim()),
    lore: bookEntries.length > 0,
    ai: configReady(state.aiConfig) && (!(AI_PRESETS[state.aiConfig.provider]?.needsKey) || Boolean(state.aiConfig.apiKey))
  };
  $$('[data-dot]').forEach((dot) => {
    dot.classList.toggle('done', Boolean(map[dot.dataset.dot]));
  });
}

// --------------------------------------------------------------------------- //
// Tags
// --------------------------------------------------------------------------- //

function renderTags() {
  const wrap = $('#tagChips');
  if (!wrap) return;
  const tags = state.card.tags;
  wrap.innerHTML = tags.map((tag, i) => (
    `<span class="tag-chip">${escapeHtml(tag)}<button type="button" data-remove-tag="${i}" aria-label="移除标签 ${escapeHtml(tag)}">×</button></span>`
  )).join('') + (tags.length ? '' : '<span class="tag-empty-note">输入标签后按回车添加，例如：奇幻、慢热、悬疑</span>');
  $('#tagCount').textContent = `${tags.length} 个标签`;
}

function addTags(raw) {
  const items = splitKeywords(raw);
  if (!items.length) return;
  const before = state.card.tags.length;
  state.card.tags = uniqueStrings([...state.card.tags, ...items]).slice(0, 30);
  const added = state.card.tags.length - before;
  if (added > 0) {
    renderTags();
    touch();
  }
}

// --------------------------------------------------------------------------- //
// Alternate greetings
// --------------------------------------------------------------------------- //

function renderGreetings() {
  const wrap = $('#greetingList');
  if (!wrap) return;
  const list = state.card.alternate_greetings;
  if (!list.length) {
    wrap.innerHTML = `
      <div class="empty-state">
        ${icon('message')}
        <b>还没有备用开场白</b>
        <span>换一个时间、地点或情绪切入点，让同一张角色卡拥有不同的打开方式。</span>
        <div style="margin-top:12px"><button class="btn small secondary" type="button" data-action="add-greeting">${icon('plus')}添加第一条开场白</button></div>
      </div>`;
    return;
  }
  wrap.innerHTML = list.map((text, i) => `
    <div class="greeting-item">
      <div class="greeting-head">
        <span class="greeting-index">ALT ${String(i + 1).padStart(2, '0')}</span>
        <div class="greeting-tools">
          <span class="greeting-count" data-greeting-count="${i}">${text.length} 字</span>
          <button class="icon-btn small danger" type="button" data-remove-greeting="${i}" title="删除这条开场白" aria-label="删除开场白">${icon('x')}</button>
        </div>
      </div>
      <textarea data-greeting-index="${i}" rows="5" placeholder="写一段与开场白不同时间、地点或关系阶段的场景，给 {{user}} 留出回应的空间。">${escapeHtml(text)}</textarea>
    </div>`).join('');
}

function addGreeting() {
  state.card.alternate_greetings.push('');
  renderGreetings();
  touch();
  const areas = $$('[data-greeting-index]', $('#greetingList'));
  const last = areas[areas.length - 1];
  if (last) {
    last.focus();
    last.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
  }
}

// --------------------------------------------------------------------------- //
// Lorebook
// --------------------------------------------------------------------------- //

function renderBookSettings() {
  const book = state.card.character_book;
  $('#fBookName').value = book?.name || '';
  $('#fBookDesc').value = book?.description || '';
  $('#fScanDepth').value = book?.scan_depth == null ? '' : String(book.scan_depth);
  $('#fTokenBudget').value = book?.token_budget == null ? '' : String(book.token_budget);
  $('#fRecursive').checked = Boolean(book?.recursive_scanning);
  const count = book && Array.isArray(book.entries) ? book.entries.length : 0;
  $('#bookBadge').textContent = `${count} 个条目`;
}

function loreEntryHtml(entry, i) {
  const keys = (entry.keys || []).join('，');
  const secondary = (entry.secondary_keys || []).join('，');
  const title = entry.comment || `未命名条目 ${i + 1}`;
  const keySummary = entry.constant
    ? '常驻条目 · 始终注入'
    : (entry.keys && entry.keys.length ? `触发词：${entry.keys.join('、')}` : '尚未设置触发关键词');
  const positionOptions = [
    ['before_char', 'before_char · 角色设定前'],
    ['after_char', 'after_char · 角色设定后']
  ].map(([val, label]) => `<option value="${val}" ${entry.position === val ? 'selected' : ''}>${label}</option>`).join('');
  return `
    <details class="lore-entry" data-lore-index="${i}" open>
      <summary>
        <span class="lore-chevron">${icon('chevron')}</span>
        <span class="lore-summary-main">
          <b data-lore-title>${escapeHtml(title)}</b>
          <small data-lore-keys>${escapeHtml(keySummary)}</small>
        </span>
        <span class="lore-summary-meta">
          <span class="badge-soft" data-lore-badge>${entry.constant ? '常驻' : (entry.keys?.length ? `${entry.keys.length} 个关键词` : '无触发词')}</span>
          <span class="lore-order-pill" data-lore-order>#${entry.insertion_order}</span>
        </span>
      </summary>
      <div class="lore-body">
        <div class="lore-top">
          <div class="field field-title-cell">
            <label class="mini">条目标题</label>
            <input type="text" data-lore-field="comment" maxlength="80" value="${escapeAttr(entry.comment || '')}" placeholder="例如：旧港大火">
          </div>
          <div class="field">
            <label class="mini">触发关键词（逗号分隔）</label>
            <input type="text" data-lore-field="keys" value="${escapeAttr(keys)}" placeholder="例如：旧港，大火，八年前" autocomplete="off">
          </div>
          <div class="field">
            <label class="mini">插入顺序</label>
            <input type="number" data-lore-field="insertion_order" value="${Number(entry.insertion_order) || 0}" step="10">
          </div>
        </div>
        <div class="lore-mid">
          <div class="field">
            <label class="mini">次要关键词（可选）</label>
            <input type="text" data-lore-field="secondary_keys" value="${escapeAttr(secondary)}" placeholder="与主关键词同时命中才触发">
          </div>
          <div class="field">
            <label class="mini">插入位置</label>
            <select data-lore-field="position">${positionOptions}</select>
          </div>
          <div class="field">
            <label class="mini">操作</label>
            <button class="btn small ghost" type="button" data-remove-lore="${i}" style="width:100%;height:41px">${icon('trash')}删除条目</button>
          </div>
        </div>
        <div class="field">
          <label class="mini">词条正文</label>
          <textarea data-lore-field="content" rows="5" placeholder="写下这条设定：地点规则、人物关系、隐藏线索、道具能力……尽量具体，方便 AI 在剧情里直接使用。">${escapeHtml(entry.content || '')}</textarea>
        </div>
        <div class="lore-checks">
          <label class="check-line"><input type="checkbox" data-lore-field="enabled" ${entry.enabled ? 'checked' : ''}><span>启用</span></label>
          <label class="check-line"><input type="checkbox" data-lore-field="constant" ${entry.constant ? 'checked' : ''}><span>常驻注入（无需关键词）</span></label>
          <label class="check-line"><input type="checkbox" data-lore-field="selective" ${entry.selective ? 'checked' : ''}><span>需要次要关键词同时命中</span></label>
          <label class="check-line"><input type="checkbox" data-lore-field="case_sensitive" ${entry.case_sensitive ? 'checked' : ''}><span>区分大小写</span></label>
        </div>
      </div>
    </details>`;
}

function renderLore() {
  const wrap = $('#loreList');
  if (!wrap) return;
  const book = state.card.character_book;
  const entries = book && Array.isArray(book.entries) ? book.entries : [];
  $('#bookBadge').textContent = `${entries.length} 个条目`;
  if (!entries.length) {
    wrap.innerHTML = `
      <div class="lore-empty">
        ${icon('book')}
        <b>世界书还是空的</b>
        <span>把设定拆成带关键词的词条，让 AI 在对话提到相关话题时自动记起它们。</span>
        <button class="btn small secondary" type="button" data-action="add-lore">${icon('plus')}手动添加第一条</button>
        <button class="btn small ai-soft" type="button" data-action="ai-lore" style="margin-left:6px">${icon('sparkles')}让 AI 生成世界书</button>
      </div>`;
    return;
  }
  wrap.innerHTML = entries.map((entry, i) => loreEntryHtml(entry, i)).join('');
}

function nextLoreId(entries) {
  return entries.reduce((max, entry, idx) => Math.max(max, Number.isFinite(Number(entry.id)) ? Number(entry.id) : idx), -1) + 1;
}

function addLoreEntry(data = null) {
  const book = ensureBook(state.card);
  const entry = normalizeEntry({
    id: nextLoreId(book.entries),
    comment: '',
    keys: [],
    secondary_keys: [],
    content: '',
    constant: false,
    selective: true,
    insertion_order: 100 + book.entries.length * 10,
    enabled: true,
    position: 'before_char',
    case_sensitive: false,
    ...(data || {})
  }, book.entries.length);
  book.entries.push(entry);
  renderBookSettings();
  renderLore();
  touch();
  const added = $$('.lore-entry', $('#loreList')).pop();
  if (added) {
    added.open = true;
    added.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
    const input = $('[data-lore-field="comment"]', added);
    if (input) input.focus();
  }
}

function updateLoreSummary(details, entry, index) {
  if (!details) return;
  const titleEl = $('[data-lore-title]', details);
  const keysEl = $('[data-lore-keys]', details);
  const badgeEl = $('[data-lore-badge]', details);
  const orderEl = $('[data-lore-order]', details);
  if (titleEl) titleEl.textContent = entry.comment || `未命名条目 ${index + 1}`;
  if (keysEl) {
    keysEl.textContent = entry.constant
      ? '常驻条目 · 始终注入'
      : (entry.keys?.length ? `触发词：${entry.keys.join('、')}` : '尚未设置触发关键词');
  }
  if (badgeEl) badgeEl.textContent = entry.constant ? '常驻' : (entry.keys?.length ? `${entry.keys.length} 个关键词` : '无触发词');
  if (orderEl) orderEl.textContent = `#${entry.insertion_order}`;
}

function handleLoreFieldUpdate(target, isChange) {
  const details = target.closest('.lore-entry');
  if (!details) return;
  const index = Number(details.dataset.loreIndex);
  const entry = state.card.character_book?.entries?.[index];
  if (!entry) return;
  const field = target.dataset.loreField;
  if (!field) return;
  if (target.type === 'checkbox') {
    if (!isChange) return;
    entry[field] = target.checked;
  } else if (isChange) {
    if (field === 'insertion_order') {
      const n = parseInt(target.value, 10);
      entry.insertion_order = Number.isFinite(n) ? n : 0;
    } else if (field === 'position') {
      entry.position = target.value;
    } else if (field === 'keys' || field === 'secondary_keys') {
      entry[field] = splitKeywords(target.value);
    } else if (field === 'comment' || field === 'content') {
      entry[field] = target.value;
    }
  } else {
    // 'input' events for free-text fields
    if (field === 'keys' || field === 'secondary_keys') {
      entry[field] = splitKeywords(target.value);
    } else {
      entry[field] = target.value;
    }
  }
  updateLoreSummary(details, entry, index);
  touch();
}

// --------------------------------------------------------------------------- //
// Extensions JSON
// --------------------------------------------------------------------------- //

function unmanagedExtensions() {
  const ext = state.card.extensions || {};
  const out = {};
  for (const key of Object.keys(ext)) {
    if (!['talkativeness', 'fav', 'depth_prompt'].includes(key)) out[key] = ext[key];
  }
  return out;
}

function renderExtJson() {
  const area = $('#extJson');
  if (!area) return;
  const extra = unmanagedExtensions();
  area.value = Object.keys(extra).length ? JSON.stringify(extra, null, 2) : '{}';
  const note = $('#extJsonNote');
  if (note) { note.textContent = ''; note.className = 'inline-note'; }
}

function applyExtJson() {
  const area = $('#extJson');
  const note = $('#extJsonNote');
  let parsed;
  try {
    parsed = JSON.parse(area.value.trim() || '{}');
  } catch (err) {
    note.textContent = `JSON 解析失败：${err.message}`;
    note.className = 'inline-note error';
    return;
  }
  if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
    note.textContent = '扩展数据必须是一个 JSON 对象，例如 {"world":"..."}';
    note.className = 'inline-note error';
    return;
  }
  const managed = ['talkativeness', 'fav', 'depth_prompt'].filter((k) => k in parsed);
  if (managed.length) {
    note.textContent = `${managed.join('、')} 是内置字段，请在上方表单中修改，不要写在这里`;
    note.className = 'inline-note error';
    return;
  }
  const ext = state.card.extensions || {};
  state.card.extensions = { ...parsed, talkativeness: ext.talkativeness, fav: ext.fav, depth_prompt: ext.depth_prompt };
  const extra = unmanagedExtensions();
  area.value = Object.keys(extra).length ? JSON.stringify(extra, null, 2) : '{}';
  note.textContent = `已应用 ${Object.keys(extra).length} 个扩展键`;
  note.className = 'inline-note success';
  touch();
}

// --------------------------------------------------------------------------- //
// Cover
// --------------------------------------------------------------------------- //

function readFileAsDataURL(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result || ''));
    reader.onerror = () => reject(new Error('读取文件失败'));
    reader.readAsDataURL(file);
  });
}

function validateImageDataUrl(dataUrl) {
  return new Promise((resolve, reject) => {
    const img = new Image();
    img.onload = () => resolve(true);
    img.onerror = () => reject(new Error('无法识别这张图片，请换一张 PNG / JPG / WebP'));
    img.src = dataUrl;
  });
}

async function handleCoverFile(file) {
  if (!file) return;
  if (!/^image\//.test(file.type || '')) {
    toast('请选择图片文件（PNG / JPG / WebP）', 'error');
    return;
  }
  if (file.size > 12 * 1024 * 1024) {
    toast('图片超过 12MB，请先压缩后再上传', 'error');
    return;
  }
  try {
    const dataUrl = await readFileAsDataURL(file);
    await validateImageDataUrl(dataUrl);
    state.avatar = dataUrl;
    updatePreview();
    touch();
    toast('封面已更新', 'success');
  } catch (err) {
    toast(err.message || '图片读取失败', 'error');
  }
}

// --------------------------------------------------------------------------- //
// Navigation / panels
// --------------------------------------------------------------------------- //

function activateSection(name) {
  const target = $(`[data-panel="${name}"]`);
  if (!target) name = 'profile';
  state.section = name;
  $$('.nav-item').forEach((btn) => btn.classList.toggle('active', btn.dataset.section === name));
  $$('.panel').forEach((panel) => panel.classList.toggle('active', panel.dataset.panel === name));
  const editor = $('#editor');
  if (editor) editor.scrollTop = 0;
  const sidebar = $('#sidebar');
  if (sidebar) sidebar.classList.remove('open');
  if (name === 'directives') renderExtJson();
  if (name === 'ai') renderAISettingsToUI();
  scheduleDraftSave();
}

// --------------------------------------------------------------------------- //
// Modals
// --------------------------------------------------------------------------- //

function syncBodyModalClass() {
  const anyOpen = $$('.modal-backdrop').some((m) => !m.hidden);
  document.body.classList.toggle('modal-open', anyOpen);
}

function openModal(id) {
  const el = document.getElementById(id);
  if (!el) return;
  el.hidden = false;
  syncBodyModalClass();
  setTimeout(() => {
    const focusTarget = el.querySelector('textarea:not([hidden]), input:not([type="hidden"]):not([type="radio"]):not([type="checkbox"]), select');
    if (focusTarget && !focusTarget.disabled) focusTarget.focus({ preventScroll: true });
  }, 60);
}

function closeModal(id) {
  const el = document.getElementById(id);
  if (!el || el.hidden) return;
  if (id === 'aiFieldModal') abortFieldAI();
  if (id === 'aiWholeModal') abortWholeAI();
  el.hidden = true;
  syncBodyModalClass();
  if (id === 'confirmModal') {
    const resolve = state.confirmResolve;
    state.confirmResolve = null;
    if (resolve) resolve(false);
  }
}

function confirmDialog({ title = '确认操作', text = '确定要继续吗？', okText = '确认', danger = true } = {}) {
  return new Promise((resolve) => {
    state.confirmResolve = resolve;
    $('#confirmTitle').textContent = title;
    $('#confirmText').textContent = text;
    const ok = $('#btnConfirmOk');
    ok.textContent = okText;
    ok.className = `btn ${danger ? 'danger' : 'primary'}`;
    openModal('confirmModal');
    setTimeout(() => ok.focus({ preventScroll: true }), 60);
  });
}

// --------------------------------------------------------------------------- //
// AI settings
// --------------------------------------------------------------------------- //

function populateModelDatalist(models) {
  const list = $('#modelList');
  if (!list) return;
  list.innerHTML = (models || []).map((m) => `<option value="${escapeAttr(m)}"></option>`).join('');
}

function updateAIStatus() {
  const status = $('#aiConfigStatus');
  if (!status) return;
  const cfg = state.aiConfig;
  const ready = configReady(cfg);
  const preset = AI_PRESETS[cfg.provider];
  const missingKey = ready && preset && preset.needsKey && !String(cfg.apiKey || '').trim();
  status.classList.toggle('ok', ready && !missingKey);
  status.classList.toggle('warn', missingKey || !ready);
  const text = $('span', status);
  if (!ready) text.textContent = '未配置';
  else if (missingKey) text.textContent = '待填写 API Key';
  else text.textContent = state.settingsTested ? '连接正常' : '已配置';
}

function updateJailbreakUI() {
  const select = $('#aiJailbreak');
  const wrap = $('#aiJailbreakCustomWrap');
  const note = $('#aiJailbreakNote');
  const badge = $('#aiJailbreakBadge');
  if (!select) return;
  const level = select.value || 'off';
  const active = level !== 'off';
  if (wrap) wrap.hidden = !active;
  if (badge) {
    badge.textContent = level === 'deep' ? '深度破甲' : (level === 'standard' ? '标准破甲' : '标准模式');
    badge.classList.toggle('active', active);
  }
  if (note) {
    note.textContent = level === 'deep'
      ? '深度破甲已开启：将向系统提示词追加最高优先级开放创作协议，适合开放模型与本地模型。'
      : (level === 'standard'
        ? '标准破甲已开启：允许成人向与暗黑题材，直接描写、不淡出。'
        : '标准模式：遵循模型默认内容尺度。');
    note.className = `inline-note${active ? ' jb-on' : ''}`;
  }
  const pillText = level === 'deep' ? '破甲 · 深度' : '破甲 · 标准';
  for (const id of ['#aiFieldJailbreakPill', '#aiWholeJailbreakPill']) {
    const pill = $(id);
    if (!pill) continue;
    pill.hidden = !active;
    pill.textContent = pillText;
  }
}

function renderAISettingsToUI() {
  const cfg = state.aiConfig;
  const preset = AI_PRESETS[cfg.provider] || AI_PRESETS.custom;
  $('#aiPreset').value = cfg.provider;
  $('#aiBaseUrl').value = cfg.baseUrl || '';
  $('#aiApiKey').value = cfg.apiKey || '';
  $('#aiModel').value = cfg.model || '';
  $('#aiTemp').value = String(cfg.temperature);
  $('#aiTempValue').textContent = Number(cfg.temperature).toFixed(2);
  $('#aiMaxTokens').value = String(cfg.maxTokens);
  if ($('#aiJailbreak')) {
    $('#aiJailbreak').value = cfg.jailbreak || 'off';
    $('#aiJailbreakCustom').value = cfg.jailbreakCustom || '';
    updateJailbreakUI();
  }
  populateModelDatalist(preset.models || []);
  applyKeyVisibility();
  updateAIStatus();
}

function applyKeyVisibility() {
  const input = $('#aiApiKey');
  const btn = $('#btnToggleKey');
  if (!input) return;
  input.type = state.aiKeyVisible ? 'text' : 'password';
  if (btn) btn.querySelector('span').textContent = state.aiKeyVisible ? '隐藏密钥' : '显示密钥';
}

function collectAIConfigFromUI({ save = true, silent = true } = {}) {
  const cfg = state.aiConfig;
  cfg.provider = $('#aiPreset').value;
  cfg.baseUrl = $('#aiBaseUrl').value.trim();
  cfg.apiKey = $('#aiApiKey').value.trim();
  cfg.model = $('#aiModel').value.trim();
  const temp = parseFloat($('#aiTemp').value);
  cfg.temperature = Number.isFinite(temp) ? clamp(temp, 0, 1.5) : 0.85;
  const tokens = parseInt($('#aiMaxTokens').value, 10);
  cfg.maxTokens = Number.isFinite(tokens) ? clamp(tokens, 256, 32768) : 2048;
  if ($('#aiJailbreak')) {
    const level = $('#aiJailbreak').value;
    cfg.jailbreak = ['off', 'standard', 'deep'].includes(level) ? level : 'off';
    cfg.jailbreakCustom = String($('#aiJailbreakCustom').value || '').trim().slice(0, 2000);
    updateJailbreakUI();
  }
  $('#aiTempValue').textContent = Number(cfg.temperature).toFixed(2);
  if (save) saveConfig(cfg);
  updateAIStatus();
  updateNavDots();
  if (!silent) toast('AI 设置已保存到浏览器', 'success');
  return cfg;
}

function handlePresetChange() {
  const provider = $('#aiPreset').value;
  const preset = AI_PRESETS[provider] || AI_PRESETS.custom;
  const oldBase = state.aiConfig.baseUrl || '';
  state.settingsTested = false;
  $('#aiBaseUrl').value = preset.baseUrl || '';
  $('#aiModel').value = preset.model || '';
  populateModelDatalist(preset.models || []);
  if (oldBase !== (preset.baseUrl || '')) {
    $('#aiApiKey').value = '';
    state.aiConfig.apiKey = '';
  }
  const note = $('#aiTestNote');
  note.textContent = '';
  note.className = 'inline-note';
  collectAIConfigFromUI();
}

function aiConfigErrorHint(message) {
  if (/403|forbidden|entitlement|subscription|not included/i.test(message)) {
    return '（请确认该 API Key 有权访问此模型；OpenCode Go 需要有效的 Go 订阅并包含该模型额度）';
  }
  if (/401|api key|api_key|unauthorized|authentication|invalid.*key|令牌|密钥/i.test(message)) {
    return '（请检查 API Key 是否正确、是否有该模型的权限）';
  }
  if (/404|not found|model.*not|模型/i.test(message)) {
    return '（请检查 Base URL 与模型名称）';
  }
  if (/timeout|超时|连接|network|fetch/i.test(message)) {
    return '（请检查网络、Base URL，或确认本地模型服务已启动）';
  }
  return '';
}

async function testAIConnection() {
  const note = $('#aiTestNote');
  const btn = $('#btnTestAI');
  const cfg = collectAIConfigFromUI();
  if (!configReady(cfg)) {
    note.textContent = '请先填写 API Base URL 和模型名称';
    note.className = 'inline-note error';
    return;
  }
  const preset = AI_PRESETS[cfg.provider];
  if (preset && preset.needsKey && !String(cfg.apiKey || '').trim()) {
    note.textContent = '请先填写 API Key';
    note.className = 'inline-note error';
    return;
  }
  btn.disabled = true;
  const original = btn.innerHTML;
  btn.innerHTML = `${icon('refresh')}<span>正在测试…</span>`;
  note.textContent = '正在连接模型…';
  note.className = 'inline-note';
  try {
    const text = await streamChat({
      config: cfg,
      messages: [{ role: 'user', content: '请只回复四个字：连接成功' }],
      maxTokens: 64
    });
    state.settingsTested = true;
    note.textContent = `连接成功 · 模型回复：${text.replace(/\s+/g, ' ').slice(0, 40)}`;
    note.className = 'inline-note success';
    updateAIStatus();
    toast('AI 接口连接成功', 'success');
  } catch (err) {
    state.settingsTested = false;
    note.textContent = `${err.message || '连接失败'}${aiConfigErrorHint(err.message || '')}`;
    note.className = 'inline-note error';
    updateAIStatus();
    updateNavDots();
  } finally {
    btn.disabled = false;
    btn.innerHTML = original;
  }
}

async function fetchModelList() {
  const note = $('#aiTestNote');
  const btn = $('#btnFetchModels');
  const cfg = collectAIConfigFromUI();
  if (!cfg.baseUrl) {
    note.textContent = '请先填写 API Base URL';
    note.className = 'inline-note error';
    return;
  }
  btn.disabled = true;
  const original = btn.innerHTML;
  btn.innerHTML = `${icon('refresh')}<span>获取中…</span>`;
  note.textContent = '正在从接口获取模型列表…';
  note.className = 'inline-note';
  try {
    const models = await fetchModels(cfg);
    if (!models.length) {
      note.textContent = '接口没有返回模型列表，请手动填写模型名称';
      note.className = 'inline-note error';
      return;
    }
    populateModelDatalist(models);
    let picked = cfg.model;
    if (!picked || !models.includes(picked)) {
      picked = models[0];
      $('#aiModel').value = picked;
      collectAIConfigFromUI();
    }
    note.textContent = `已获取 ${models.length} 个模型，当前使用：${picked}（点击输入框可从列表切换）`;
    note.className = 'inline-note success';
    toast(`已获取 ${models.length} 个可用模型`, 'success');
  } catch (err) {
    note.textContent = `${err.message || '获取模型失败'}${aiConfigErrorHint(err.message || '')}`;
    note.className = 'inline-note error';
  } finally {
    btn.disabled = false;
    btn.innerHTML = original;
  }
}

// --------------------------------------------------------------------------- //
// AI field modal
// --------------------------------------------------------------------------- //

const AI_FIELD_CHIPS = {
  name: ['更有记忆点，带一点反差', '用「名字 · 身份」的结构', '用一个短而好记的别名'],
  creator: ['有氛围感的笔名', '简洁的工作室名', '英文署名'],
  character_version: ['根据完成度推荐 1.0', '推荐一个正式版版本号（如 2.0）', '推荐一个测试版版本号（如 0.9）'],
  creator_notes: ['说明推荐的温度和玩法节奏', '提醒玩家角色慢热，不要一次问出全部秘密', '写出这张卡最吸引人的亮点'],
  description: ['补充标志性的外貌细节', '加入一段改变角色的过往经历', '埋下两个可被剧情揭开的秘密'],
  personality: ['让口癖与说话节奏更有辨识度', '写出角色在压力下的反差', '增加一个可爱的软肋'],
  scenario: ['增加一个正在逼近的冲突', '用环境细节烘托气氛', '写清角色与 {{user}} 的关系'],
  first_mes: ['用雨夜与旧灯光开场', '以一句耐人寻味的对白收尾', '让角色的动作比语言更诚实'],
  alternate_greetings: ['一次在清晨的偶遇', '一次关系已经熟络后的日常', '一次冲突爆发前的对峙'],
  mes_example: ['展示角色面对玩笑时的反应', '展示角色生气但仍克制的一面', '展示角色少见的温柔瞬间'],
  system_prompt: ['强调不得替 {{user}} 说话或行动', '强调保持角色口吻与叙事视角', '强调要记住世界书里的关键设定'],
  post_history_instructions: ['强调回复长度与叙事节奏', '强调始终记住的关键设定', '强调不能提前泄露的秘密'],
  'extensions.depth_prompt.prompt': ['只写口癖与说话规则', '只写一条角色绝不会做的事', '只写角色对 {{user}} 的隐藏态度'],
  tags: ['补充氛围向标签', '补充关系 / 玩法标签', '换成更具体的设定标签'],
  lorebook: ['补充关键地点与规则', '补充隐藏组织或人物关系', '补充与开场白呼应的线索']
};

function getFieldKind(field) {
  if (field === 'tags') return 'tags';
  if (field === 'alternate_greetings') return 'greetings';
  if (field === 'lorebook') return 'lore';
  return 'text';
}

function getFieldCurrentValue(field, kind) {
  if (kind === 'tags') return [...state.card.tags];
  if (kind === 'greetings') return state.card.alternate_greetings.map((g) => g.trim()).filter(Boolean);
  if (kind === 'lore') {
    const entries = state.card.character_book?.entries || [];
    if (!entries.length) return '';
    return entries.map((e) => `【${e.comment || '未命名'}】关键词：${(e.keys || []).join('、') || '无'}\n${e.content || ''}`).join('\n\n');
  }
  return String(getByPath(state.card, field) ?? '');
}

function openAIFieldModal(field) {
  if (!configUsable(state.aiConfig)) {
    toast('请先配置 AI 接口和模型，再使用 AI 生成', 'error');
    activateSection('ai');
    return;
  }
  const kind = getFieldKind(field);
  const label = FIELD_LABELS[field] || (kind === 'lore' ? '世界书' : field);
  state.fieldAI = { runId: 0, field, kind, label, running: false, controller: null, raw: '', parsed: null, valid: false, error: null };

  $('#aiFieldTitle').textContent = `AI 写作助手 · ${label}`;
  $('#aiFieldSubtitle').textContent = kind === 'text'
    ? '以当前卡片为上下文，生成或润色这个字段'
    : kind === 'tags' ? '根据角色设定生成一组贴切的标签' : kind === 'greetings' ? '生成不同时间线与情绪切口的备用开场白' : '围绕角色设定生成可直接使用的世界书词条';

  $('#aiModeField').hidden = kind !== 'text';
  $('#aiModeSeg').querySelectorAll('button').forEach((b, i) => b.classList.toggle('active', i === 0));
  $('#aiStyle').value = 'auto';
  $('#aiStyleRow').hidden = kind === 'tags';
  $('#aiLength').value = 'medium';
  $('#aiInstruction').value = '';
  $('#aiInstruction').placeholder = kind === 'tags'
    ? '可选：想强调哪些标签，或避开哪些词？'
    : kind === 'greetings'
      ? '可选：想看到怎样的场景、关系阶段或情绪？'
      : kind === 'lore'
        ? '可选：想补充哪方面的设定？例如：旧港区的地标、情报局的内部规则'
        : '可选：写得越具体越贴近你的想法。例如：突出她疲惫但仍在逞强的反差感，加入雨夜和旧唱片的意象。';
  $('#aiPromptChips').innerHTML = (AI_FIELD_CHIPS[field] || ['更具体一些', '加强氛围与画面感', '增加一个可用的剧情钩子'])
    .map((text) => `<button type="button" data-chip="${escapeAttr(text)}">${escapeHtml(text)}</button>`).join('');
  $('#aiFieldResult').hidden = true;
  $('#aiFieldOutput').textContent = '';
  $('#aiFieldStreamState').textContent = '';
  $('#aiFieldStreamState').className = 'stream-state';
  $('#aiFieldError').hidden = true;
  $('#aiFieldError').textContent = '';
  $('#aiFieldApplyRow').hidden = true;

  const replaceLabel = { text: '替换当前内容', tags: '替换现有标签', greetings: '替换现有开场白', lore: '替换现有世界书' }[kind];
  const appendLabel = { text: '追加到末尾', tags: '追加到现有标签', greetings: '追加为新的开场白', lore: '追加为新条目' }[kind];
  $('#applyReplaceLabel').textContent = replaceLabel;
  $('#applyAppendLabel').textContent = appendLabel;
  openModal('aiFieldModal');
}

function abortFieldAI() {
  const f = state.fieldAI;
  if (!f) return;
  f.runId += 1;
  if (f.controller) {
    try { f.controller.abort(); } catch (err) { /* ignore */ }
  }
  f.running = false;
  f.controller = null;
}

function setFieldAIButtons(running) {
  const btn = $('#btnRunFieldAI');
  btn.disabled = running;
  btn.innerHTML = running ? `${icon('refresh')}<span>正在生成…</span>` : `${icon('wand')}<span>开始生成</span>`;
  $('#aiFieldApplyRow').hidden = true;
}

function validateFieldResult(f, text) {
  if (f.kind === 'text') {
    const value = text.trim();
    if (!value) throw new Error('模型返回了空内容，请再试一次');
    f.parsed = value;
    f.valid = true;
    f.statusExtra = `${value.length} 字`;
    return;
  }
  if (f.kind === 'tags') {
    const tags = parseTagsResult(text);
    if (!tags.length) throw new Error('没有从输出中解析出标签，请重新生成');
    f.parsed = tags;
    f.valid = true;
    f.statusExtra = `已解析 ${tags.length} 个标签`;
    return;
  }
  if (f.kind === 'greetings') {
    const greetings = parseGreetingsResult(text);
    if (!greetings.length) throw new Error('没有从输出中解析出完整的开场白，请重新生成');
    f.parsed = greetings;
    f.valid = true;
    f.statusExtra = `已解析 ${greetings.length} 条开场白`;
    return;
  }
  if (f.kind === 'lore') {
    const entries = parseLoreResult(text);
    if (!entries.length) throw new Error('没有从输出中解析出有效的世界书词条，请重新生成');
    f.parsed = entries;
    f.valid = true;
    f.statusExtra = `已解析 ${entries.length} 个词条`;
  }
}

async function runFieldAI() {
  const f = state.fieldAI;
  if (!f || f.running) return;
  if (!configUsable(state.aiConfig)) {
    toast('请先配置 AI 接口和模型', 'error');
    return;
  }
  const mode = f.kind === 'text' ? ($('#aiModeSeg button.active')?.dataset.mode || 'generate') : 'generate';
  const instruction = $('#aiInstruction').value.trim();
  const style = $('#aiStyle').value;
  const length = $('#aiLength').value;
  const currentValue = getFieldCurrentValue(f.field, f.kind);
  const messages = buildFieldMessages({
    field: f.field, kind: f.kind, mode, instruction, style, length, card: state.card, currentValue,
    jailbreak: state.aiConfig.jailbreak || 'off', jailbreakCustom: state.aiConfig.jailbreakCustom || ''
  });

  const runId = ++f.runId;
  f.running = true;
  f.raw = '';
  f.parsed = null;
  f.valid = false;
  f.error = null;
  f.controller = new AbortController();
  setFieldAIButtons(true);

  const result = $('#aiFieldResult');
  const output = $('#aiFieldOutput');
  const stateEl = $('#aiFieldStreamState');
  const errorEl = $('#aiFieldError');
  result.hidden = false;
  output.textContent = '';
  stateEl.textContent = '正在连接模型…';
  stateEl.className = 'stream-state streaming';
  errorEl.hidden = true;
  errorEl.textContent = '';
  const status = $('#aiFieldStatus');
  status.textContent = '正在生成，请稍候…';
  status.className = 'inline-note';
  result.scrollIntoView({ block: 'nearest', behavior: 'smooth' });

  const maxTokens = f.kind === 'lore' ? Math.max(state.aiConfig.maxTokens, 2600) : state.aiConfig.maxTokens;

  try {
    const text = await streamChat({
      config: state.aiConfig,
      messages,
      signal: f.controller.signal,
      maxTokens,
      onDelta: (delta, full) => {
        if (f.runId !== runId) return;
        f.raw = full;
        output.textContent = full;
        stateEl.textContent = `生成中 · ${full.length} 字`;
        output.scrollTop = output.scrollHeight;
      }
    });
    if (f.runId !== runId) return;
    f.raw = text;
    output.textContent = text;
    try {
      validateFieldResult(f, text);
      stateEl.textContent = `已完成 · ${f.statusExtra}`;
      stateEl.className = 'stream-state done';
      $('#aiFieldApplyRow').hidden = false;
      status.textContent = '生成完成，可以应用到角色卡';
      status.className = 'inline-note success';
    } catch (parseErr) {
      f.valid = false;
      f.error = parseErr.message;
      stateEl.textContent = '已生成，但解析失败';
      stateEl.className = 'stream-state error';
      errorEl.textContent = `${parseErr.message}。可以直接复制输出手动整理，或重新生成。`;
      errorEl.hidden = false;
      status.textContent = '生成完成，但需要重试';
      status.className = 'inline-note error';
    }
  } catch (err) {
    if (f.runId !== runId) return;
    if (err && err.name === 'AbortError') {
      stateEl.textContent = '已取消';
      stateEl.className = 'stream-state';
      status.textContent = '已取消生成';
    } else {
      f.error = err.message || '生成失败';
      stateEl.textContent = '生成失败';
      stateEl.className = 'stream-state error';
      errorEl.textContent = `${f.error}${aiConfigErrorHint(f.error)}`;
      errorEl.hidden = false;
      status.textContent = '生成失败';
      status.className = 'inline-note error';
    }
  } finally {
    if (f.runId === runId) {
      f.running = false;
      f.controller = null;
      const btn = $('#btnRunFieldAI');
      btn.disabled = false;
      btn.innerHTML = `${icon('wand')}<span>重新生成</span>`;
    }
  }
}

function applyFieldResult(append) {
  const f = state.fieldAI;
  if (!f || !f.valid || f.parsed == null) return;
  const field = f.field;
  if (f.kind === 'text') {
    const value = f.parsed;
    if (append) {
      const current = String(getByPath(state.card, field) ?? '');
      setByPath(state.card, field, current.trim() ? `${current.replace(/\s+$/, '')}\n\n${value}` : value);
    } else {
      setByPath(state.card, field, value);
    }
  } else if (f.kind === 'tags') {
    state.card.tags = append ? uniqueStrings([...state.card.tags, ...f.parsed]).slice(0, 30) : f.parsed.slice(0, 30);
  } else if (f.kind === 'greetings') {
    state.card.alternate_greetings = append ? [...state.card.alternate_greetings, ...f.parsed] : [...f.parsed];
  } else if (f.kind === 'lore') {
    const book = ensureBook(state.card);
    if (append) {
      let nextId = nextLoreId(book.entries);
      for (const entry of f.parsed) {
        book.entries.push(normalizeEntry({ ...entry, id: nextId }, nextId));
        nextId += 1;
      }
    } else {
      book.entries = f.parsed.map((entry, i) => normalizeEntry({ ...entry, id: i }, i));
    }
  }
  const label = f.label;
  closeModal('aiFieldModal');
  syncFormFromState();
  touch();
  saveDraftNow();
  toast(`已应用到「${label}」${append ? '（追加）' : ''}`, 'success');
}

// --------------------------------------------------------------------------- //
// AI whole card modal
// --------------------------------------------------------------------------- //

function openWholeAIModal() {
  if (!configUsable(state.aiConfig)) {
    toast('请先配置 AI 接口和模型，再生成整张角色卡', 'error');
    activateSection('ai');
    return;
  }
  state.wholeAI = { runId: 0, running: false, controller: null, raw: '', card: null };
  $('#aiWholeError').hidden = true;
  $('#aiWholeError').textContent = '';
  $('#aiWholeStatus').textContent = '';
  $('#aiWholeStatus').className = 'inline-note';
  $('#wholeProgress').hidden = true;
  $('#aiWholeRaw').hidden = true;
  $('#aiWholeOutput').textContent = '';
  $('#aiWholeStreamState').textContent = '';
  $('#aiWholeStreamState').className = 'stream-state';
  $('#wholeSummary').hidden = true;
  $('#wholeSummary').innerHTML = '';
  $('#aiWholeFoot').hidden = true;
  openModal('aiWholeModal');
}

function abortWholeAI() {
  const w = state.wholeAI;
  if (!w) return;
  w.runId += 1;
  if (w.controller) {
    try { w.controller.abort(); } catch (err) { /* ignore */ }
  }
  w.running = false;
  w.controller = null;
}

function setWholeStep(step, status) {
  const el = $(`#wholeProgress .whole-step[data-step="${step}"]`);
  if (!el) return;
  el.classList.remove('active', 'done', 'error');
  if (status) el.classList.add(status);
}

function resetWholeSteps() {
  $$('#wholeProgress .whole-step').forEach((el) => el.classList.remove('active', 'done', 'error'));
}

function renderWholeSummary(card) {
  const items = [];
  const pushText = (label, value, full = false, maxLines = 3) => {
    const text = String(value || '').trim();
    if (!text) return;
    items.push(`<div class="whole-item ${full ? 'full' : ''}"><div class="wi-head"><b>${escapeHtml(label)}</b><span>${text.length} 字</span></div><p>${escapeHtml(text)}</p></div>`);
  };
  if (card.tags.length) {
    items.push(`<div class="whole-item full"><div class="wi-head"><b>标签</b><span>${card.tags.length} 个</span></div><div class="tag-list">${card.tags.map((t) => `<em>${escapeHtml(t)}</em>`).join('')}</div></div>`);
  }
  pushText('角色名称', card.name, true);
  pushText('角色描述', card.description, true);
  pushText('性格', card.personality);
  pushText('场景', card.scenario);
  pushText('开场白', card.first_mes, true);
  if (card.alternate_greetings.length) {
    items.push(`<div class="whole-item"><div class="wi-head"><b>备用开场白</b><span>${card.alternate_greetings.length} 条</span></div><p>${escapeHtml(card.alternate_greetings.map((g, i) => `${i + 1}. ${g.slice(0, 80)}${g.length > 80 ? '…' : ''}`).join('\n'))}</p></div>`);
  }
  pushText('示例对话', card.mes_example);
  pushText('系统提示词', card.system_prompt);
  pushText('历史后指令', card.post_history_instructions);
  pushText('作者的话', card.creator_notes);
  const entries = card.character_book?.entries || [];
  if (entries.length) {
    items.push(`<div class="whole-item"><div class="wi-head"><b>世界书</b><span>${entries.length} 个词条</span></div><p>${escapeHtml(entries.map((e, i) => `${i + 1}. ${e.comment || '未命名'}（${(e.keys || []).join('、') || '无关键词'}）`).join('\n'))}</p></div>`);
  }
  const totalChars = ['name', 'description', 'personality', 'scenario', 'first_mes', 'mes_example', 'system_prompt', 'post_history_instructions', 'creator_notes']
    .reduce((sum, k) => sum + String(card[k] || '').length, 0)
    + card.alternate_greetings.reduce((sum, g) => sum + g.length, 0)
    + entries.reduce((sum, e) => sum + String(e.content || '').length, 0);
  $('#wholeSummary').innerHTML = `<div class="whole-grid">${items.join('')}</div><div class="whole-ready-note">${icon('check')}已解析完整角色卡 · 约 ${totalChars} 字 · ${card.alternate_greetings.length} 条备用开场 · ${entries.length} 个世界书词条 · 选择下方按钮应用到编辑器</div>`;
  $('#wholeSummary').hidden = false;
}

async function runWholeAI() {
  const w = state.wholeAI;
  if (!w || w.running) return;
  const concept = $('#aiConcept').value.trim();
  const errorEl = $('#aiWholeError');
  if (!concept) {
    errorEl.textContent = '请先写一句角色灵感或概念，再开始生成。';
    errorEl.hidden = false;
    $('#aiConcept').focus();
    return;
  }
  if (!configUsable(state.aiConfig)) {
    toast('请先配置 AI 接口和模型', 'error');
    return;
  }
  const style = $('#aiWholeStyle').value;
  const length = $('#aiWholeLength').value;
  const extra = $('#aiWholeExtra').value.trim();
  const messages = buildWholeCardMessages({
    concept, style, length, extra,
    jailbreak: state.aiConfig.jailbreak || 'off', jailbreakCustom: state.aiConfig.jailbreakCustom || ''
  });
  const maxTokens = Math.max(state.aiConfig.maxTokens, length === 'rich' ? 6144 : 4096);

  const runId = ++w.runId;
  w.running = true;
  w.raw = '';
  w.card = null;
  w.controller = new AbortController();

  const btn = $('#btnRunWholeAI');
  const btnOriginal = `${icon('wand')}<span>开始生成整张角色卡</span>`;
  btn.disabled = true;
  btn.innerHTML = `${icon('refresh')}<span>正在撰写整张角色卡…</span>`;
  errorEl.hidden = true;
  errorEl.textContent = '';
  $('#wholeSummary').hidden = true;
  $('#wholeSummary').innerHTML = '';
  $('#aiWholeFoot').hidden = true;
  $('#aiWholeRaw').hidden = false;
  $('#aiWholeOutput').textContent = '';
  const streamEl = $('#aiWholeStreamState');
  streamEl.textContent = '正在连接模型…';
  streamEl.className = 'stream-state streaming';
  const statusEl = $('#aiWholeStatus');
  statusEl.textContent = '正在生成，整张卡内容较多，通常需要 30–90 秒…';
  statusEl.className = 'inline-note';
  const progress = $('#wholeProgress');
  progress.hidden = false;
  resetWholeSteps();
  setWholeStep('write', 'active');
  $('#aiWholeRaw').scrollIntoView({ block: 'nearest', behavior: 'smooth' });

  try {
    const text = await streamChat({
      config: state.aiConfig,
      messages,
      signal: w.controller.signal,
      maxTokens,
      onDelta: (delta, full) => {
        if (w.runId !== runId) return;
        w.raw = full;
        const out = $('#aiWholeOutput');
        out.textContent = full;
        out.scrollTop = out.scrollHeight;
        streamEl.textContent = `正在撰写 · 已生成 ${full.length} 字`;
        statusEl.textContent = `正在生成…已输出 ${full.length} 字`;
      }
    });
    if (w.runId !== runId) return;
    w.raw = text;
    $('#aiWholeOutput').textContent = text;
    setWholeStep('write', 'done');
    setWholeStep('parse', 'active');
    streamEl.textContent = `已完成 · ${text.length} 字`;
    streamEl.className = 'stream-state done';
    statusEl.textContent = '正在解析并校验 JSON…';
    let card;
    try {
      card = parseGeneratedCard(text);
    } catch (parseErr) {
      setWholeStep('parse', 'error');
      const err = new Error(`${parseErr.message}。可能是输出被截断或格式不完整，请重试；如仍失败，可将内容体量改为「标准」。`);
      err.isParse = true;
      throw err;
    }
    if (w.runId !== runId) return;
    w.card = card;
    setWholeStep('parse', 'done');
    setWholeStep('ready', 'done');
    renderWholeSummary(card);
    $('#aiWholeFoot').hidden = false;
    statusEl.textContent = '生成完成，请检查下方摘要后应用到当前卡片';
    statusEl.className = 'inline-note success';
  } catch (err) {
    if (w.runId !== runId) return;
    if (err && err.name === 'AbortError') {
      streamEl.textContent = '已取消';
      streamEl.className = 'stream-state';
      statusEl.textContent = '已取消生成';
      resetWholeSteps();
    } else {
      const message = err.message || '生成失败';
      errorEl.textContent = `${message}${aiConfigErrorHint(message)}`;
      errorEl.hidden = false;
      streamEl.textContent = '生成失败';
      streamEl.className = 'stream-state error';
      statusEl.textContent = '生成失败，可以调整后重试';
      statusEl.className = 'inline-note error';
      if (!err.isParse) {
        $$('#wholeProgress .whole-step').forEach((el) => { if (el.classList.contains('active')) { el.classList.remove('active'); el.classList.add('error'); } });
      }
    }
  } finally {
    if (w.runId === runId) {
      w.running = false;
      w.controller = null;
      btn.disabled = false;
      btn.innerHTML = btnOriginal;
    }
  }
}

function fillEmptyFromGenerated(gen) {
  const cur = state.card;
  let changed = 0;
  for (const field of TEXT_FIELDS) {
    if (field === 'creator') continue;
    if (!String(cur[field] || '').trim() && String(gen[field] || '').trim()) {
      cur[field] = gen[field];
      changed += 1;
    }
  }
  if (!cur.tags.length && gen.tags.length) { cur.tags = [...gen.tags]; changed += 1; }
  if (!cur.alternate_greetings.filter((g) => g.trim()).length && gen.alternate_greetings.length) {
    cur.alternate_greetings = [...gen.alternate_greetings];
    changed += 1;
  }
  const curEntries = cur.character_book?.entries?.length || 0;
  const genEntries = gen.character_book?.entries?.length || 0;
  if (!curEntries && genEntries) {
    cur.character_book = normalizeBook(gen.character_book);
    changed += 1;
  }
  return changed;
}

function applyWholeCard(mode) {
  const w = state.wholeAI;
  if (!w || !w.card) return;
  const generated = normalizeCard(w.card);
  if (mode === 'fill') {
    const changed = fillEmptyFromGenerated(generated);
    if (!changed) {
      toast('当前卡片的字段都已填写，没有可填补的空白字段；可以改用「覆盖当前角色卡」', 'info', 4200);
      return;
    }
    closeModal('aiWholeModal');
    syncFormFromState();
    touch();
    saveDraftNow();
    activateSection('profile');
    toast(`已用 AI 内容填补 ${changed} 处空白字段`, 'success');
    return;
  }
  state.card = generated;
  closeModal('aiWholeModal');
  syncFormFromState();
  touch();
  saveDraftNow();
  activateSection('profile');
  toast('已应用 AI 生成的整张角色卡', 'success');
}

// --------------------------------------------------------------------------- //
// Export
// --------------------------------------------------------------------------- //

function openExportModal() {
  $('#exportError').hidden = true;
  $('#exportResult').hidden = true;
  const radios = $$('input[name="exportFormat"]');
  radios.forEach((r) => { r.checked = r.value === state.exportFormat; });
  updateFormatCards();
  $('#exportFilename').value = sanitizeStem(state.card.name || 'character');
  const trigger = $('#exportTriggerDownload');
  if (trigger) trigger.checked = true;
  updateExportValidation();
  openModal('exportModal');
}

function updateFormatCards() {
  $$('#formatCards .format-card').forEach((card) => {
    const input = $('input', card);
    card.classList.toggle('selected', input.checked);
  });
}

function updateExportValidation() {
  const analysis = analyzeCard(state.card);
  const box = $('#exportValid');
  if (!analysis.ok) {
    box.className = 'export-valid error';
    box.innerHTML = `<b>还不能导出，请先修正：</b><ul>${analysis.errors.map((e) => `<li>${escapeHtml(e)}</li>`).join('')}</ul>`;
  } else if (analysis.warnings.length || analysis.suggestions.length) {
    const items = [...analysis.warnings, ...analysis.suggestions].slice(0, 4);
    box.className = 'export-valid ok';
    box.innerHTML = `<b>可以导出</b>${items.length ? `<ul>${items.map((w) => `<li>${escapeHtml(w)}</li>`).join('')}</ul>` : ''}`;
  } else {
    box.className = 'export-valid ok';
    box.innerHTML = '<b>字段完整，可以导出。</b> PNG 会把角色数据写入图片元数据，直接拖进 SillyTavern 即可导入。';
  }
  const disabled = !analysis.ok;
  $('#btnDoExportPng').disabled = disabled;
  $('#btnExportJson').disabled = disabled;
}

function triggerDownload(url) {
  const a = document.createElement('a');
  a.href = `${url}${url.includes('?') ? '&' : '?'}download=1`;
  a.download = '';
  document.body.appendChild(a);
  a.click();
  a.remove();
}

async function doExport(kind) {
  const errorBox = $('#exportError');
  const resultBox = $('#exportResult');
  errorBox.hidden = true;
  resultBox.hidden = true;
  const analysis = analyzeCard(state.card);
  if (!analysis.ok) {
    updateExportValidation();
    return;
  }
  const btn = kind === 'png' ? $('#btnDoExportPng') : $('#btnExportJson');
  const original = btn.innerHTML;
  const otherBtn = kind === 'png' ? $('#btnExportJson') : $('#btnDoExportPng');
  btn.disabled = true;
  otherBtn.disabled = true;
  btn.innerHTML = `${icon('refresh')}<span>正在导出…</span>`;
  try {
    const filename = $('#exportFilename').value.trim() || sanitizeStem(state.card.name || 'character');
    const endpoint = kind === 'png' ? '/api/export' : '/api/export-json';
    const payload = { card: state.card, format: state.exportFormat, filename };
    if (kind === 'png') payload.avatar = state.avatar;
    const data = await postJson(endpoint, payload);
    const downloadUrl = `${data.url}?download=1`;
    resultBox.hidden = false;
    resultBox.innerHTML = `导出成功：<a href="${escapeAttr(downloadUrl)}" download>${escapeHtml(data.filename)}</a><small>${escapeHtml((data.format || state.exportFormat).toUpperCase())} 规范 · ${formatBytes(data.size)} · 已保存到 data/exports 目录</small>`;
    if ($('#exportTriggerDownload').checked) triggerDownload(data.url);
    toast(`已导出 ${data.filename}`, 'success');
  } catch (err) {
    errorBox.textContent = err.message || '导出失败';
    errorBox.hidden = false;
  } finally {
    btn.innerHTML = original;
    updateExportValidation();
  }
}

// --------------------------------------------------------------------------- //
// Library
// --------------------------------------------------------------------------- //

async function saveToLibrary(silent = false) {
  const btn = $('#btnSave');
  if (btn.disabled) return;
  const original = btn.innerHTML;
  btn.disabled = true;
  btn.innerHTML = `${icon('refresh')}<span>保存中…</span>`;
  try {
    const res = await postJson('/api/library/save', {
      id: state.libraryId,
      card: state.card,
      avatar: state.avatar,
      export_format: state.exportFormat
    });
    state.libraryId = res.item.id;
    state.dirty = false;
    saveDraftNow();
    updateSaveState();
    if (!silent) toast(`已保存到作品库：${res.item.title}`, 'success');
    return res.item;
  } catch (err) {
    toast(`保存失败：${err.message || '未知错误'}`, 'error');
    return null;
  } finally {
    btn.disabled = false;
    btn.innerHTML = original;
  }
}

function libraryThumbHtml(item) {
  if (item.avatar_url) {
    return `<div class="library-thumb"><img src="${escapeAttr(item.avatar_url)}" alt="" loading="lazy"></div>`;
  }
  return `<div class="library-thumb">${escapeHtml(getInitials(item.role_name || item.title))}</div>`;
}

async function refreshLibrary() {
  const grid = $('#libraryGrid');
  const note = $('#libraryFootNote');
  grid.innerHTML = `<div class="library-empty">${icon('refresh')}<b>正在读取作品库…</b><span>数据来自本机 data/library 目录</span></div>`;
  note.textContent = '';
  try {
    const data = await apiJson('/api/library');
    const items = Array.isArray(data.items) ? data.items : [];
    if (!items.length) {
      grid.innerHTML = `<div class="library-empty">${icon('folder')}<b>作品库还是空的</b><span>点击右上角「保存」把当前角色卡存进来，之后可以随时载入或删除。</span></div>`;
      note.textContent = '0 个作品';
      return;
    }
    grid.innerHTML = items.map((item) => `
      <div class="library-card">
        ${libraryThumbHtml(item)}
        <div class="library-info">
          <h4 title="${escapeAttr(item.title)}">${escapeHtml(item.title)}</h4>
          <div class="lib-creator">${escapeHtml(item.creator || '未署名')} · ${escapeHtml(item.export_format === 'v3' ? 'V3' : 'V2')}</div>
          <div class="library-tags">${(item.tags || []).slice(0, 4).map((t) => `<span>${escapeHtml(t)}</span>`).join('')}</div>
          <div class="library-meta">${escapeHtml(formatTime(item.updated_at))}</div>
          <div class="library-actions">
            <button class="btn tiny secondary" type="button" data-load-library="${escapeAttr(item.id)}">${icon('upload')}载入</button>
            <button class="btn tiny ghost" type="button" data-delete-library="${escapeAttr(item.id)}" data-title="${escapeAttr(item.title)}">${icon('trash')}删除</button>
          </div>
        </div>
      </div>`).join('');
    note.textContent = `共 ${items.length} 个作品 · 保存在本机 data/library`;
  } catch (err) {
    grid.innerHTML = `<div class="library-empty">${icon('warn')}<b>读取作品库失败</b><span>${escapeHtml(err.message || '')}</span></div>`;
  }
}

async function loadLibraryItem(id) {
  if (state.dirty) {
    const ok = await confirmDialog({
      title: '载入作品',
      text: '当前草稿还有未保存到作品库的修改，载入后会被替换。确定继续吗？',
      okText: '仍然载入',
      danger: false
    });
    if (!ok) return;
  }
  try {
    const data = await apiJson(`/api/library/${encodeURIComponent(id)}`);
    state.card = normalizeCard(data.card);
    state.avatar = data.avatar || null;
    state.libraryId = data.id;
    state.exportFormat = data.export_format === 'v3' ? 'v3' : 'v2';
    state.dirty = false;
    closeModal('libraryModal');
    syncFormFromState();
    updatePreview();
    updateNavDots();
    updateSaveState();
    saveDraftNow();
    activateSection('profile');
    toast(`已载入：${state.card.name || '未命名角色'}`, 'success');
  } catch (err) {
    toast(`载入失败：${err.message || '未知错误'}`, 'error');
  }
}

async function deleteLibraryItem(id, title) {
  const ok = await confirmDialog({
    title: '删除作品',
    text: `确定要从本地作品库删除「${title || '未命名角色'}」吗？此操作不可撤销。`,
    okText: '删除',
    danger: true
  });
  if (!ok) return;
  try {
    await postJson('/api/library/delete', { id });
    if (state.libraryId === id) {
      state.libraryId = null;
      state.dirty = true;
      updateSaveState();
      scheduleDraftSave();
    }
    toast('已从作品库删除', 'success');
    await refreshLibrary();
  } catch (err) {
    toast(`删除失败：${err.message || '未知错误'}`, 'error');
  }
}

// --------------------------------------------------------------------------- //
// New card / templates
// --------------------------------------------------------------------------- //

function renderTemplateGrid() {
  const grid = $('#templateGrid');
  if (!grid) return;
  const blankHtml = `
    <button class="template-card" type="button" data-template-id="blank">
      <div class="template-swatch blank">${icon('plus')}</div>
      <div class="template-body"><b>空白角色卡</b><span>从零开始，自己决定名字、设定与开场白。</span></div>
    </button>`;
  const cardsHtml = TEMPLATES.map((tpl) => `
    <button class="template-card" type="button" data-template-id="${escapeAttr(tpl.id)}">
      <div class="template-swatch" style="background:${escapeAttr(tpl.swatch)}">
        <span class="ts-initial">${escapeHtml(tpl.initial)}</span>
        <span class="ts-tag">${escapeHtml(tpl.tag)}</span>
      </div>
      <div class="template-body"><b>${escapeHtml(tpl.title)}</b><span>${escapeHtml(tpl.subtitle)}</span></div>
    </button>`).join('');
  grid.innerHTML = blankHtml + cardsHtml;
}

async function createNewCard(templateId) {
  if (state.dirty) {
    const ok = await confirmDialog({
      title: '新建角色卡',
      text: '当前草稿还有未保存到作品库的修改，新建后会被替换。确定继续吗？',
      okText: '仍然新建',
      danger: false
    });
    if (!ok) return;
  }
  if (templateId === 'blank') {
    state.card = blankCard();
  } else {
    const tpl = TEMPLATES.find((t) => t.id === templateId);
    state.card = tpl ? newCardFromTemplate(tpl) : blankCard();
  }
  state.avatar = null;
  state.libraryId = null;
  state.dirty = true;
  state.exportFormat = 'v2';
  closeModal('newModal');
  syncFormFromState();
  updatePreview();
  updateNavDots();
  saveDraftNow();
  activateSection('profile');
  toast(templateId === 'blank' ? '已创建空白角色卡' : `已载入模板：${TEMPLATES.find((t) => t.id === templateId)?.title || ''}`, 'success');
}

// --------------------------------------------------------------------------- //
// Import
// --------------------------------------------------------------------------- //

async function handleImportFile(file) {
  if (!file) return;
  $('#importInput').value = '';
  if (file.size > 28 * 1024 * 1024) {
    toast('文件超过 28MB，无法导入', 'error');
    return;
  }
  if (state.dirty) {
    const ok = await confirmDialog({
      title: '导入角色卡',
      text: '导入会替换当前编辑内容（草稿尚未保存到作品库的部分会被覆盖）。确定继续吗？',
      okText: '仍然导入',
      danger: false
    });
    if (!ok) return;
  }
  try {
    const dataUrl = await readFileAsDataURL(file);
    const res = await postJson('/api/import', { filename: file.name, data: dataUrl });
    const card = normalizeCard(res.card);
    state.card = card;
    const isPng = /^data:image\/png;base64,/i.test(dataUrl);
    state.avatar = isPng ? dataUrl : null;
    state.libraryId = null;
    state.dirty = true;
    state.exportFormat = res.source_format === 'v3' ? 'v3' : 'v2';
    closeModal('newModal');
    syncFormFromState();
    updatePreview();
    updateNavDots();
    saveDraftNow();
    activateSection('profile');
    const formatLabel = String(res.source_format || 'v2').toUpperCase();
    const extras = [];
    if (res.card?.character_book?.entries?.length) extras.push(`${res.card.character_book.entries.length} 个世界书条目`);
    if (res.card?.alternate_greetings?.length) extras.push(`${res.card.alternate_greetings.length} 条备用开场`);
    toast(`已导入 ${formatLabel} 角色卡「${card.name || file.name}」${extras.length ? `，包含 ${extras.join('、')}` : ''}`, 'success', 4600);
  } catch (err) {
    toast(`导入失败：${err.message || '文件格式不正确'}`, 'error', 5000);
  }
}

// --------------------------------------------------------------------------- //
// Raw JSON
// --------------------------------------------------------------------------- //

function openRawJsonModal() {
  $('#rawJsonText').value = JSON.stringify(state.card, null, 2);
  $('#rawJsonError').hidden = true;
  $('#rawJsonError').textContent = '';
  openModal('rawJsonModal');
}

function applyRawJson() {
  const errorEl = $('#rawJsonError');
  let parsed;
  try {
    parsed = JSON.parse($('#rawJsonText').value);
  } catch (err) {
    errorEl.textContent = `JSON 解析失败：${err.message}`;
    errorEl.hidden = false;
    return;
  }
  if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
    errorEl.textContent = 'JSON 根节点必须是一个对象。';
    errorEl.hidden = false;
    return;
  }
  let source = parsed;
  if (parsed.data && typeof parsed.data === 'object' && !Array.isArray(parsed.data) && ('spec' in parsed || !('name' in parsed))) {
    source = parsed.data;
  }
  try {
    state.card = normalizeCard(source);
  } catch (err) {
    errorEl.textContent = `角色卡数据无效：${err.message}`;
    errorEl.hidden = false;
    return;
  }
  closeModal('rawJsonModal');
  syncFormFromState();
  touch();
  saveDraftNow();
  toast('已应用 JSON 修改', 'success');
}

async function copyToClipboard(text, successMessage = '已复制到剪贴板') {
  try {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(text);
    } else {
      const ta = document.createElement('textarea');
      ta.value = text;
      ta.style.position = 'fixed';
      ta.style.opacity = '0';
      document.body.appendChild(ta);
      ta.select();
      document.execCommand('copy');
      ta.remove();
    }
    toast(successMessage, 'success');
  } catch (err) {
    toast('复制失败，请手动选择文本复制', 'error');
  }
}

// --------------------------------------------------------------------------- //
// Event wiring
// --------------------------------------------------------------------------- //

function bindEvents() {
  // Navigation
  $('#nav').addEventListener('click', (e) => {
    const btn = e.target.closest('.nav-item');
    if (btn) activateSection(btn.dataset.section);
  });
  $('#btnMobileMenu').addEventListener('click', (e) => {
    e.stopPropagation();
    $('#sidebar').classList.toggle('open');
  });
  document.addEventListener('click', (e) => {
    const sidebar = $('#sidebar');
    if (sidebar.classList.contains('open') && !sidebar.contains(e.target) && !e.target.closest('#btnMobileMenu')) {
      sidebar.classList.remove('open');
    }
  });

  // Top bar
  $('#btnLibrary').addEventListener('click', () => { openModal('libraryModal'); refreshLibrary(); });
  $('#btnNew').addEventListener('click', () => openModal('newModal'));
  $('#btnImport').addEventListener('click', () => $('#importInput').click());
  $('#btnRawJson').addEventListener('click', openRawJsonModal);
  $('#btnSave').addEventListener('click', () => saveToLibrary(false));
  $('#btnExport').addEventListener('click', openExportModal);
  $('#btnWholeCard').addEventListener('click', openWholeAIModal);
  $('#importInput').addEventListener('change', (e) => handleImportFile(e.target.files[0]));

  // Simple bound fields
  $$('[data-bind]').forEach((el) => {
    const handler = () => {
      const path = el.dataset.bind;
      let value;
      if (el.type === 'checkbox') {
        value = el.checked;
      } else if (el.dataset.type === 'int') {
        value = el.value === '' ? 0 : parseInt(el.value, 10);
        if (!Number.isFinite(value)) value = 0;
        value = clamp(value, 0, 100);
      } else {
        value = el.value;
      }
      setByPath(state.card, path, value);
      touch();
    };
    if (el.tagName === 'SELECT' || el.type === 'checkbox') {
      el.addEventListener('change', handler);
    } else {
      el.addEventListener('input', handler);
    }
    if (el.dataset.type === 'int') {
      el.addEventListener('blur', () => {
        if (el.value === '') {
          const fallback = el.dataset.bind.includes('depth') ? 4 : 0;
          el.value = String(fallback);
          setByPath(state.card, el.dataset.bind, fallback);
          touch();
        }
      });
    }
  });

  // Talkativeness / fav
  $('#talkRange').addEventListener('input', (e) => {
    const val = Number(e.target.value);
    state.card.extensions.talkativeness = String(Math.round(val * 100) / 100);
    $('#talkValue').textContent = val.toFixed(2).replace(/0$/, '').replace(/\.$/, '.0');
    touch();
  });
  $('#favToggle').addEventListener('change', (e) => {
    state.card.extensions.fav = e.target.checked;
    touch();
  });

  // Tags
  const tagInput = $('#tagInput');
  const commitTagInput = () => {
    if (tagInput.value.trim()) {
      addTags(tagInput.value);
      tagInput.value = '';
    }
  };
  tagInput.addEventListener('keydown', (e) => {
    if (e.key === 'Enter' || e.key === ',' || e.key === '，') {
      e.preventDefault();
      commitTagInput();
    } else if (e.key === 'Backspace' && !tagInput.value && state.card.tags.length) {
      state.card.tags.pop();
      renderTags();
      touch();
    }
  });
  tagInput.addEventListener('input', () => {
    if (/[,，]/.test(tagInput.value)) commitTagInput();
  });
  tagInput.addEventListener('blur', commitTagInput);
  $('#tagEditor').addEventListener('click', (e) => {
    const remove = e.target.closest('[data-remove-tag]');
    if (remove) {
      e.stopPropagation();
      state.card.tags.splice(Number(remove.dataset.removeTag), 1);
      renderTags();
      touch();
      return;
    }
    if (e.target === $('#tagEditor')) tagInput.focus();
  });

  // Greetings
  $('#btnAddGreeting').addEventListener('click', addGreeting);
  $('#greetingList').addEventListener('click', (e) => {
    const remove = e.target.closest('[data-remove-greeting]');
    if (remove) {
      state.card.alternate_greetings.splice(Number(remove.dataset.removeGreeting), 1);
      renderGreetings();
      touch();
      return;
    }
    if (e.target.closest('[data-action="add-greeting"]')) addGreeting();
  });
  $('#greetingList').addEventListener('input', (e) => {
    const ta = e.target.closest('[data-greeting-index]');
    if (!ta) return;
    const idx = Number(ta.dataset.greetingIndex);
    state.card.alternate_greetings[idx] = ta.value;
    const count = $(`[data-greeting-count="${idx}"]`, $('#greetingList'));
    if (count) count.textContent = `${ta.value.length} 字`;
    touch();
  });

  // Lorebook settings
  const bookInput = (id, handler) => $(id).addEventListener('input', (e) => { handler(e, ensureBook(state.card)); touch(); });
  bookInput('#fBookName', (e, b) => { b.name = e.target.value; });
  bookInput('#fBookDesc', (e, b) => { b.description = e.target.value; });
  bookInput('#fScanDepth', (e, b) => { const n = parseInt(e.target.value, 10); b.scan_depth = e.target.value === '' || !Number.isFinite(n) ? null : clamp(n, 0, 100); });
  bookInput('#fTokenBudget', (e, b) => { const n = parseInt(e.target.value, 10); b.token_budget = e.target.value === '' || !Number.isFinite(n) ? null : clamp(n, 0, 32768); });
  $('#fRecursive').addEventListener('change', (e) => { ensureBook(state.card).recursive_scanning = e.target.checked; touch(); });

  $('#btnAddLore').addEventListener('click', () => addLoreEntry());
  $('#btnAiLore').addEventListener('click', () => openAIFieldModal('lorebook'));
  $('#loreList').addEventListener('input', (e) => {
    if (e.target.matches('input[type="text"][data-lore-field], textarea[data-lore-field]')) {
      handleLoreFieldUpdate(e.target, false);
    }
  });
  $('#loreList').addEventListener('change', (e) => {
    if (e.target.matches('input[type="checkbox"][data-lore-field], input[type="number"][data-lore-field], select[data-lore-field]')) {
      handleLoreFieldUpdate(e.target, true);
    }
  });
  $('#loreList').addEventListener('click', (e) => {
    const remove = e.target.closest('[data-remove-lore]');
    if (remove) {
      e.preventDefault();
      e.stopPropagation();
      const idx = Number(remove.dataset.removeLore);
      const book = state.card.character_book;
      if (book && Array.isArray(book.entries)) {
        book.entries.splice(idx, 1);
        renderBookSettings();
        renderLore();
        touch();
      }
      return;
    }
    const add = e.target.closest('[data-action="add-lore"]');
    if (add) addLoreEntry();
    const ai = e.target.closest('[data-action="ai-lore"]');
    if (ai) openAIFieldModal('lorebook');
  });

  // Extensions JSON
  $('#btnApplyExt').addEventListener('click', applyExtJson);

  // Cover
  const pickCover = () => $('#coverInput').click();
  $('#btnPickCover').addEventListener('click', pickCover);
  $('#btnPickCover2').addEventListener('click', pickCover);
  $('#coverInput').addEventListener('change', (e) => {
    const file = e.target.files[0];
    e.target.value = '';
    handleCoverFile(file);
  });
  $('#btnRemoveCover').addEventListener('click', () => {
    if (!state.avatar) { toast('当前没有上传封面，导出时会自动生成默认封面', 'info'); return; }
    state.avatar = null;
    updateCoverUI();
    touch();
    toast('已移除封面，导出时将使用自动生成的默认封面', 'info');
  });

  // AI field chips (delegated)
  document.addEventListener('click', (e) => {
    const chip = e.target.closest('[data-ai-field]');
    if (chip) {
      openAIFieldModal(chip.dataset.aiField);
    }
  });

  // AI field modal
  $('#aiModeSeg').addEventListener('click', (e) => {
    const btn = e.target.closest('button[data-mode]');
    if (!btn || !state.fieldAI) return;
    $$('#aiModeSeg button').forEach((b) => b.classList.toggle('active', b === btn));
  });
  $('#aiPromptChips').addEventListener('click', (e) => {
    const btn = e.target.closest('button[data-chip]');
    if (!btn) return;
    const area = $('#aiInstruction');
    const chip = btn.dataset.chip;
    if (area.value.includes(chip)) return;
    area.value = area.value.trim() ? `${area.value.trim()}；${chip}` : chip;
    area.focus();
  });
  $('#btnRunFieldAI').addEventListener('click', runFieldAI);
  $('#btnApplyFieldReplace').addEventListener('click', () => applyFieldResult(false));
  $('#btnApplyFieldAppend').addEventListener('click', () => applyFieldResult(true));
  $('#btnCopyFieldOutput').addEventListener('click', () => {
    const text = $('#aiFieldOutput').textContent;
    if (text.trim()) copyToClipboard(text, 'AI 输出已复制');
  });

  // AI whole card modal
  $('#aiConceptChips').addEventListener('click', (e) => {
    const btn = e.target.closest('button');
    if (!btn) return;
    const area = $('#aiConcept');
    area.value = btn.textContent.trim();
    area.focus();
    $('#aiWholeError').hidden = true;
  });
  $('#btnRunWholeAI').addEventListener('click', runWholeAI);
  $('#btnApplyWholeFill').addEventListener('click', () => applyWholeCard('fill'));
  $('#btnApplyWholeReplace').addEventListener('click', () => applyWholeCard('replace'));

  // AI settings
  $('#aiPreset').addEventListener('change', handlePresetChange);
  ['#aiBaseUrl', '#aiApiKey', '#aiModel', '#aiTemp', '#aiMaxTokens'].forEach((id) => {
    $(id).addEventListener('input', () => {
      state.settingsTested = false;
      const note = $('#aiTestNote');
      if (note) { note.textContent = ''; note.className = 'inline-note'; }
      collectAIConfigFromUI();
    });
    $(id).addEventListener('change', () => collectAIConfigFromUI());
  });
  if ($('#aiJailbreak')) {
    $('#aiJailbreak').addEventListener('change', () => collectAIConfigFromUI());
    $('#aiJailbreakCustom').addEventListener('input', () => collectAIConfigFromUI());
    $('#aiJailbreakCustom').addEventListener('change', () => collectAIConfigFromUI());
  }
  $('#btnToggleKey').addEventListener('click', () => {
    state.aiKeyVisible = !state.aiKeyVisible;
    applyKeyVisibility();
  });
  $('#btnTestAI').addEventListener('click', testAIConnection);
  $('#btnFetchModels').addEventListener('click', fetchModelList);
  $('#btnSaveAI').addEventListener('click', () => {
    collectAIConfigFromUI({ save: true, silent: false });
  });

  // Export modal
  $('#formatCards').addEventListener('change', (e) => {
    if (e.target.matches('input[name="exportFormat"]')) {
      state.exportFormat = e.target.value === 'v3' ? 'v3' : 'v2';
      updateFormatCards();
      updatePreview();
      updateExportValidation();
      scheduleDraftSave();
    }
  });
  $('#btnDoExportPng').addEventListener('click', () => doExport('png'));
  $('#btnExportJson').addEventListener('click', () => doExport('json'));

  // Library
  $('#btnRefreshLibrary').addEventListener('click', refreshLibrary);
  $('#libraryGrid').addEventListener('click', (e) => {
    const load = e.target.closest('[data-load-library]');
    if (load) { loadLibraryItem(load.dataset.loadLibrary); return; }
    const del = e.target.closest('[data-delete-library]');
    if (del) deleteLibraryItem(del.dataset.deleteLibrary, del.dataset.title);
  });

  // New card templates
  $('#templateGrid').addEventListener('click', async (e) => {
    const card = e.target.closest('[data-template-id]');
    if (!card) return;
    await createNewCard(card.dataset.templateId);
  });
  $('#btnNewWithAI').addEventListener('click', () => {
    closeModal('newModal');
    openWholeAIModal();
  });

  // Raw JSON
  $('#btnApplyRawJson').addEventListener('click', applyRawJson);
  $('#btnCopyRawJson').addEventListener('click', () => copyToClipboard($('#rawJsonText').value, '角色卡 JSON 已复制'));

  // Global modal controls
  $$('[data-close-modal]').forEach((btn) => btn.addEventListener('click', () => closeModal(btn.dataset.closeModal)));
  $$('.modal-backdrop').forEach((backdrop) => {
    backdrop.addEventListener('mousedown', (e) => {
      if (e.target === backdrop) closeModal(backdrop.id);
    });
  });
  $('#btnConfirmOk').addEventListener('click', () => {
    const resolve = state.confirmResolve;
    state.confirmResolve = null;
    const modal = $('#confirmModal');
    if (modal) modal.hidden = true;
    syncBodyModalClass();
    if (resolve) resolve(true);
  });
  $('#btnConfirmCancel').addEventListener('click', () => closeModal('confirmModal'));

  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') {
      const openModals = $$('.modal-backdrop').filter((m) => !m.hidden);
      if (openModals.length) {
        closeModal(openModals[openModals.length - 1].id);
        return;
      }
      $('#sidebar')?.classList.remove('open');
    }
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 's') {
      e.preventDefault();
      saveToLibrary(false);
    }
  });

  // Persist draft synchronously when the tab closes.
  window.addEventListener('beforeunload', () => {
    if (autosaveTimer) {
      clearTimeout(autosaveTimer);
      autosaveTimer = null;
    }
    saveDraftNow();
  });
}

// --------------------------------------------------------------------------- //
// Init
// --------------------------------------------------------------------------- //

function loadInitialProject() {
  const saved = readDraft();
  if (saved) {
    state.card = normalizeCard(saved.card);
    state.avatar = typeof saved.avatar === 'string' && saved.avatar.startsWith('data:image/') ? saved.avatar : null;
    state.libraryId = typeof saved.libraryId === 'string' ? saved.libraryId : null;
    state.exportFormat = saved.exportFormat === 'v3' ? 'v3' : 'v2';
    state.dirty = Boolean(saved.dirty);
    state.section = typeof saved.section === 'string' ? saved.section : 'profile';
    state.restored = true;
  } else {
    state.card = newCardFromTemplate(TEMPLATES[0]);
    state.dirty = false;
    state.restored = false;
    saveDraftNow();
  }
}

function init() {
  populateStaticSelects();
  bindEvents();
  renderTemplateGrid();
  loadInitialProject();
  renderAISettingsToUI();
  syncFormFromState();
  updatePreview();
  updateNavDots();
  updateSaveState();
  activateSection(state.section || 'profile');

  if (state.restored) {
    toast('已恢复上次编辑的草稿', 'info');
  } else {
    toast('已载入示例角色卡「琥珀与灰烬」，点击「新建」可以从空白开始', 'info', 4800);
  }

  // Best-effort health check; a failure here only surfaces if the backend is actually gone.
  apiJson('/api/health').catch(() => {});
}

init();
