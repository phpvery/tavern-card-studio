// Client-side card data model, mirroring cardlib.py for instant UI feedback.

export const TEXT_FIELDS = [
  'name', 'description', 'personality', 'scenario', 'first_mes', 'mes_example',
  'creator_notes', 'system_prompt', 'post_history_instructions', 'creator', 'character_version'
];

export const V3_ONLY_KEYS = [
  'nickname', 'group_only_greetings', 'creator_notes_multilingual',
  'source', 'assets', 'creation_date', 'modification_date'
];

export const FIELD_LABELS = {
  name: '角色名称',
  description: '角色描述',
  personality: '性格',
  scenario: '场景',
  first_mes: '开场白',
  mes_example: '示例对话',
  creator_notes: '作者的话',
  system_prompt: '系统提示词',
  post_history_instructions: '历史后指令',
  creator: '作者署名',
  character_version: '角色版本',
  tags: '标签',
  alternate_greetings: '备用开场白',
  'extensions.depth_prompt.prompt': '深度提示词',
  lorebook: '世界书'
};

const toStr = (v) => (v == null ? '' : typeof v === 'string' ? v : (typeof v === 'number' || typeof v === 'boolean' ? String(v) : ''));
const toBool = (v, def = false) => {
  if (typeof v === 'boolean') return v;
  if (typeof v === 'number') return v !== 0;
  if (typeof v === 'string') {
    const low = v.trim().toLowerCase();
    if (['true', '1', 'yes', 'on'].includes(low)) return true;
    if (['false', '0', 'no', 'off', ''].includes(low)) return false;
  }
  return def;
};
const toInt = (v) => {
  if (v === null || v === undefined || v === '') return null;
  const n = Number(v);
  if (!Number.isFinite(n)) return null;
  return Math.trunc(n);
};

export function toStrList(value) {
  if (value == null) return [];
  if (Array.isArray(value)) {
    return value.map((x) => (x == null ? '' : String(x)).trim()).filter(Boolean);
  }
  if (typeof value === 'string') {
    return value.split(/[,，\n]/).map((s) => s.trim()).filter(Boolean);
  }
  return [];
}

export function trimList(value) {
  if (!Array.isArray(value)) return [];
  return value.map((x) => (x == null ? '' : String(x)).trim()).filter(Boolean);
}

export function splitKeywords(value) {
  if (Array.isArray(value)) return value.map((x) => String(x).trim()).filter(Boolean);
  return String(value || '').split(/[,，\n]/).map((s) => s.trim()).filter(Boolean);
}

export function defaultDepthPrompt() {
  return { prompt: '', depth: 4, role: 'system' };
}

export function defaultExtensions() {
  return { talkativeness: '0.5', fav: false, depth_prompt: defaultDepthPrompt() };
}

export function blankCard() {
  return {
    name: '',
    description: '',
    personality: '',
    scenario: '',
    first_mes: '',
    mes_example: '',
    creator_notes: '',
    system_prompt: '',
    post_history_instructions: '',
    alternate_greetings: [],
    character_book: null,
    tags: [],
    creator: '',
    character_version: '',
    extensions: defaultExtensions()
  };
}

export function normalizeExtensions(ext) {
  const out = (ext && typeof ext === 'object' && !Array.isArray(ext)) ? JSON.parse(JSON.stringify(ext)) : {};
  let talk = Number(out.talkativeness);
  if (!Number.isFinite(talk)) talk = 0.5;
  talk = Math.max(0, Math.min(1, talk));
  out.talkativeness = String(Math.round(talk * 100) / 100);
  out.fav = toBool(out.fav, false);
  const dp = (out.depth_prompt && typeof out.depth_prompt === 'object') ? out.depth_prompt : {};
  let depth = toInt(dp.depth);
  if (depth === null) depth = 4;
  depth = Math.max(0, Math.min(100, depth));
  const role = ['system', 'user', 'assistant'].includes(String(dp.role || '').toLowerCase()) ? String(dp.role).toLowerCase() : 'system';
  out.depth_prompt = { ...dp, prompt: toStr(dp.prompt), depth, role };
  return out;
}

export function emptyBook() {
  return {
    name: '',
    description: '',
    scan_depth: null,
    token_budget: null,
    recursive_scanning: false,
    extensions: {},
    entries: []
  };
}

export function normalizeEntry(entry, index = 0) {
  const e = (entry && typeof entry === 'object') ? { ...entry } : {};
  const keys = e.keys !== undefined && e.keys !== null ? e.keys : (e.key ?? []);
  const secondary = e.secondary_keys !== undefined && e.secondary_keys !== null ? e.secondary_keys : (e.keysecondary ?? []);
  const ext = (e.extensions && typeof e.extensions === 'object' && !Array.isArray(e.extensions)) ? e.extensions : {};
  let position = toStr(e.position) || 'before_char';
  if (!['before_char', 'after_char'].includes(position)) position = 'before_char';
  let order = toInt(e.insertion_order);
  if (order === null) order = toInt(e.order);
  if (order === null) order = 100;
  let id = toInt(e.id);
  if (id === null) id = index;
  let caseSensitive = e.case_sensitive;
  if (caseSensitive === undefined || caseSensitive === null) caseSensitive = ext.case_sensitive ?? false;
  const out = {
    ...e,
    id,
    keys: splitKeywords(keys),
    secondary_keys: splitKeywords(secondary),
    comment: toStr(e.comment ?? e.name ?? ''),
    content: toStr(e.content),
    constant: toBool(e.constant, false),
    selective: toBool(e.selective, true),
    insertion_order: order,
    enabled: toBool(e.enabled, true),
    position,
    case_sensitive: toBool(caseSensitive, false),
    extensions: ext
  };
  delete out.key;
  delete out.keysecondary;
  delete out.name;
  delete out.order;
  return out;
}

export function normalizeBook(book) {
  if (Array.isArray(book)) book = { entries: book };
  if (!book || typeof book !== 'object') return null;
  const out = { ...book };
  let entries = out.entries;
  if (entries && !Array.isArray(entries) && typeof entries === 'object') entries = Object.values(entries);
  if (!Array.isArray(entries)) entries = [];
  out.entries = entries.filter((e) => e && typeof e === 'object').map((e, i) => normalizeEntry(e, i));
  out.name = toStr(out.name);
  out.description = toStr(out.description);
  out.scan_depth = toInt(out.scan_depth);
  out.token_budget = toInt(out.token_budget);
  out.recursive_scanning = toBool(out.recursive_scanning, false);
  out.extensions = (out.extensions && typeof out.extensions === 'object' && !Array.isArray(out.extensions)) ? out.extensions : {};
  return out;
}

export function normalizeCard(raw) {
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return blankCard();
  let src;
  if (raw.data && typeof raw.data === 'object' && !Array.isArray(raw.data) && ('spec' in raw || !('name' in raw))) {
    src = raw.data;
  } else {
    src = raw;
  }
  const out = JSON.parse(JSON.stringify(src));
  for (const f of TEXT_FIELDS) out[f] = toStr(src[f]);
  out.tags = toStrList(src.tags);
  out.alternate_greetings = toStrList(src.alternate_greetings);
  out.character_book = normalizeBook(src.character_book);
  out.extensions = normalizeExtensions(src.extensions);
  if ('nickname' in out) out.nickname = toStr(out.nickname);
  if ('group_only_greetings' in out) out.group_only_greetings = toStrList(out.group_only_greetings);
  if ('creator_notes_multilingual' in out && (!out.creator_notes_multilingual || typeof out.creator_notes_multilingual !== 'object' || Array.isArray(out.creator_notes_multilingual))) out.creator_notes_multilingual = {};
  if ('source' in out && !Array.isArray(out.source)) out.source = [];
  if ('assets' in out && !Array.isArray(out.assets)) out.assets = [];
  for (const ts of ['creation_date', 'modification_date']) {
    if (ts in out) out[ts] = toInt(out[ts]);
  }
  return out;
}

export function bookHasContent(book) {
  if (!book || typeof book !== 'object') return false;
  if (Array.isArray(book.entries) && book.entries.length > 0) return true;
  return Boolean(toStr(book.name).trim() || toStr(book.description).trim());
}

export function ensureBook(card) {
  if (!card.character_book || typeof card.character_book !== 'object') card.character_book = emptyBook();
  if (!Array.isArray(card.character_book.entries)) card.character_book.entries = [];
  return card.character_book;
}

export function getInitials(name) {
  const clean = String(name || '').replace(/\s+/g, ' ').trim();
  if (!clean) return 'T';
  const cjk = clean.match(/[\u3400-\u9fff]/);
  if (cjk) return cjk[0];
  const parts = clean.split(/[\s_\-·.]+/).filter(Boolean);
  if (parts.length >= 2) return (parts[0][0] + parts[1][0]).toUpperCase();
  return clean.slice(0, 1).toUpperCase();
}

export function countChars(text) {
  return (text || '').length;
}

export function estimateTokens(text) {
  if (!text) return 0;
  const cjkMatch = text.match(/[\u3400-\u4dbf\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]/g);
  const cjk = cjkMatch ? cjkMatch.length : 0;
  const rest = text.replace(/[\u3400-\u4dbf\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]/g, ' ');
  const words = rest.match(/[A-Za-z0-9_']+/g);
  const latinWords = words ? words.length : 0;
  const other = rest.replace(/[A-Za-z0-9_']+/g, ' ').replace(/\s+/g, '').length;
  return Math.round(cjk * 0.92 + latinWords * 1.28 + other * 0.55);
}

export function analyzeCard(input) {
  const card = normalizeCard(input);
  const errors = [];
  const warnings = [];
  const suggestions = [];
  const name = (card.name || '').trim();

  if (!name) errors.push('缺少角色名称');
  if (name.length > 80) warnings.push('角色名称超过 80 个字符，部分前端可能截断显示');
  if (!card.description.trim()) warnings.push('角色描述为空，AI 很难稳定扮演这个角色');
  if (!card.first_mes.trim()) warnings.push('开场白为空，载入酒馆后不会自动发出第一条消息');
  if (!card.personality.trim()) suggestions.push('补充「性格」能让模型的对白更稳定');
  if (!card.scenario.trim()) suggestions.push('补充「场景」可以固定故事发生的时间与地点');
  if (!card.mes_example.trim()) suggestions.push('添加对话示例可以校准角色的说话风格');
  if (!card.tags.length) suggestions.push('添加标签，方便在酒馆里检索这张卡');
  if (!card.creator_notes.trim()) suggestions.push('写一段作者的话，告诉使用者如何游玩这张卡');
  if (!card.creator.trim()) suggestions.push('填写作者署名');

  const book = card.character_book;
  const entries = (book && Array.isArray(book.entries)) ? book.entries : [];
  entries.forEach((entry, idx) => {
    if (!entry.enabled) return;
    if (!entry.keys.length && !entry.constant) warnings.push(`世界书第 ${idx + 1} 条未设置触发关键词，也不是常驻条目`);
    if (!String(entry.content || '').trim()) warnings.push(`世界书第 ${idx + 1} 条内容为空`);
  });
  if (entries.some((e) => !e.comment)) suggestions.push('给世界书条目起个标题，修改时更好找');
  card.alternate_greetings.forEach((g, idx) => {
    if (!g.trim()) warnings.push(`备用开场白第 ${idx + 1} 条为空`);
  });

  const corpusParts = [
    card.description, card.personality, card.scenario, card.first_mes, card.mes_example,
    card.system_prompt, card.post_history_instructions,
    (card.extensions.depth_prompt && card.extensions.depth_prompt.prompt) || '',
    ...card.alternate_greetings,
    ...entries.map((e) => e.content || '')
  ];
  const corpus = corpusParts.join('\n');
  const activeEntries = entries.filter((e) => e.enabled).length;
  const stats = {
    chars: countChars(corpus),
    tokens: estimateTokens(corpus),
    alternate_greetings: card.alternate_greetings.filter((g) => g.trim()).length,
    lore_entries: entries.length,
    lore_active: activeEntries,
    tags: card.tags.length
  };

  const checks = [
    Boolean(name),
    Boolean(card.description.trim()),
    Boolean(card.personality.trim()),
    Boolean(card.scenario.trim()),
    Boolean(card.first_mes.trim()),
    Boolean(card.mes_example.trim()),
    card.tags.length > 0,
    Boolean(card.creator_notes.trim()),
    Boolean(card.creator.trim()),
    Boolean(card.system_prompt.trim() || card.post_history_instructions.trim())
  ];
  let score = Math.round((100 * checks.filter(Boolean).length) / checks.length);
  if (!name) score = Math.min(score, 40);
  else if (!card.description.trim() || !card.first_mes.trim()) score = Math.min(score, 72);

  const checklist = [];
  warnings.slice(0, 2).forEach((w) => checklist.push({ level: 'warn', text: w }));
  suggestions.slice(0, 2).forEach((s) => checklist.push({ level: 'info', text: s }));
  const okItems = [];
  if (name) okItems.push('角色名称已填写');
  if (card.description.trim() && card.first_mes.trim()) okItems.push('描述与开场白就绪');
  if (entries.length) okItems.push(`世界书已配置 ${entries.length} 个条目`);
  if (card.alternate_greetings.length) okItems.push(`包含 ${card.alternate_greetings.length} 条备用开场`);
  okItems.slice(0, Math.max(0, 4 - checklist.length)).forEach((t) => checklist.push({ level: 'ok', text: t }));
  if (!checklist.length) checklist.push({ level: 'ok', text: '字段完整，可以导出角色卡' });

  return {
    ok: errors.length === 0, errors, warnings, suggestions, score, stats, checklist,
    extraSuggestions: Math.max(0, warnings.length + suggestions.length - checklist.filter((c) => c.level !== 'ok').length)
  };
}

export function stripJsonFence(text) {
  let t = String(text || '').trim();
  const fence = t.match(/```(?:json)?\s*([\s\S]*?)```/i);
  if (fence) t = fence[1].trim();
  return t;
}

export function parseJsonLoose(text) {
  const source = stripJsonFence(text);
  const attempts = [source];
  const objStart = source.indexOf('{');
  const objEnd = source.lastIndexOf('}');
  if (objStart >= 0 && objEnd > objStart) attempts.push(source.slice(objStart, objEnd + 1));
  const arrStart = source.indexOf('[');
  const arrEnd = source.lastIndexOf(']');
  if (arrStart >= 0 && arrEnd > arrStart) attempts.push(source.slice(arrStart, arrEnd + 1));
  // Common model-formatting slip: trailing commas before a closing bracket.
  attempts.push(...attempts.slice().map((s) => s.replace(/,\s*([}\]])/g, '$1')));
  for (const attempt of attempts) {
    try {
      return JSON.parse(attempt);
    } catch (err) {
      // try the next candidate
    }
  }
  throw new Error('返回内容不是合法的 JSON');
}

export function uniqueStrings(items) {
  const seen = new Set();
  const out = [];
  for (const item of items) {
    const s = String(item || '').trim();
    if (s && !seen.has(s)) { seen.add(s); out.push(s); }
  }
  return out;
}
