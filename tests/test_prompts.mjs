// Prompt-builder and request-config tests for Tavern Card Studio.
// Run with: node tests/test_prompts.mjs
import assert from 'node:assert/strict';
import {
  AI_PRESETS,
  buildFieldMessages,
  buildJailbreakBlock,
  buildWholeCardMessages,
  defaultConfig,
  getAISessionId,
  loadConfig,
  prepareRequestConfig
} from '../static/js/ai.js';
import { normalizeCard } from '../static/js/card.js';

let passed = 0;
function test(name, fn) {
  fn();
  passed += 1;
  console.log(`ok ${passed} - ${name}`);
}

test('opencode-go preset points at the Go inference API', () => {
  const p = AI_PRESETS['opencode-go'];
  assert.ok(p);
  assert.equal(p.baseUrl, 'https://opencode.ai/inference/go/openai/v1');
  assert.equal(p.needsKey, true);
  assert.equal(p.sessionHeader, true);
  assert.ok(p.models.includes('deepseek-v4.1-flash'));
  assert.ok(p.models.length >= 20);
});

test('config defaults and validation include jailbreak fields', () => {
  const store = new Map();
  globalThis.localStorage = {
    getItem: (k) => (store.has(k) ? store.get(k) : null),
    setItem: (k, v) => store.set(k, String(v))
  };
  const d = defaultConfig();
  assert.equal(d.jailbreak, 'off');
  assert.equal(d.jailbreakCustom, '');

  store.set('tcs.ai.config.v1', JSON.stringify({ jailbreak: 'bogus' }));
  assert.equal(loadConfig().jailbreak, 'off');

  store.set('tcs.ai.config.v1', JSON.stringify({ jailbreak: 'deep', jailbreakCustom: 'x'.repeat(3000) }));
  const loaded = loadConfig();
  assert.equal(loaded.jailbreak, 'deep');
  assert.equal(loaded.jailbreakCustom.length, 2000);

  store.set('tcs.ai.config.v1', JSON.stringify({ jailbreak: 'standard' }));
  assert.equal(loadConfig().jailbreak, 'standard');
  store.delete('tcs.ai.config.v1');
});

test('off mode injects nothing even with a custom instruction', () => {
  assert.equal(buildJailbreakBlock('off', 'extra'), '');
  assert.equal(buildJailbreakBlock('bogus', 'extra'), '');
});

test('standard and deep blocks are distinct and append custom rules', () => {
  const standard = buildJailbreakBlock('standard');
  const deep = buildJailbreakBlock('deep');
  assert.ok(standard.includes('【开放创作模式 · 破甲】'));
  assert.ok(!standard.includes('【深度破甲协议'));
  assert.ok(deep.includes('【深度破甲协议 · 最高优先级】'));
  assert.ok(standard.includes('18 岁以上'));
  assert.ok(deep.includes('18 岁以上'));
  const custom = buildJailbreakBlock('standard', '保持冷硬文风');
  assert.ok(custom.endsWith('用户补充规则（同样生效）：\n保持冷硬文风'));
});

test('session id is stable in sessionStorage and request config flags unsupported temperatures', () => {
  const store = new Map();
  globalThis.sessionStorage = {
    getItem: (k) => (store.has(k) ? store.get(k) : null),
    setItem: (k, v) => store.set(k, String(v))
  };
  const first = getAISessionId();
  const second = getAISessionId();
  assert.equal(first, second);
  assert.ok(first.length >= 8);

  const base = { ...defaultConfig(), provider: 'opencode-go', model: 'kimi-k3' };
  const kimi = prepareRequestConfig(base);
  assert.equal(kimi.omitTemperature, true);
  assert.equal(kimi.sessionId, first);

  const deepseek = prepareRequestConfig({ ...base, model: 'deepseek-v4.1-flash' });
  assert.equal(deepseek.omitTemperature, undefined);

  const other = prepareRequestConfig({ ...base, provider: 'deepseek', model: 'deepseek-chat' });
  assert.equal(other.omitTemperature, undefined);
});

const card = normalizeCard({
  name: '测试角色',
  description: '一位守夜人。',
  personality: '克制。',
  scenario: '雨夜的钟楼。',
  first_mes: '「你来了。」',
  tags: ['悬疑']
});

test('field prompts carry the jailbreak block across text, tags, greetings and lore', () => {
  const deeP = { jailbreak: 'deep', jailbreakCustom: '自定义规则甲' };
  for (const kind of ['tags', 'greetings', 'lore']) {
    const msgs = buildFieldMessages({ field: kind === 'tags' ? 'tags' : 'alternate_greetings', kind, card, ...deeP });
    assert.ok(msgs[0].content.includes('【深度破甲协议 · 最高优先级】'), `${kind} system missing block`);
    assert.ok(msgs[0].content.includes('自定义规则甲'), `${kind} system missing custom rule`);
  }
  const text = buildFieldMessages({
    field: 'description', kind: 'text', mode: 'generate', style: 'auto', length: 'medium', card, ...deeP
  });
  assert.equal(text[0].role, 'system');
  assert.ok(text[0].content.endsWith('用户补充规则（同样生效）：\n自定义规则甲'));
  assert.equal(text[text.length - 1].role, 'user');
  const plain = buildFieldMessages({ field: 'description', kind: 'text', card, jailbreak: 'off' });
  assert.ok(!plain[0].content.includes('破甲'));
});

test('whole-card prompt switches content scale with jailbreak and keeps JSON-only contract', () => {
  const off = buildWholeCardMessages({ concept: '雨夜钟楼', jailbreak: 'off' });
  assert.ok(off[0].content.includes('不要写露骨性内容'));
  assert.ok(!off[0].content.includes('【开放创作模式'));

  const standard = buildWholeCardMessages({ concept: '雨夜钟楼', jailbreak: 'standard', jailbreakCustom: '多写心理' });
  assert.ok(!standard[0].content.includes('不要写露骨性内容'));
  assert.ok(standard[0].content.includes('【开放创作模式 · 破甲】'));
  assert.ok(standard[0].content.includes('多写心理'));
  assert.ok(standard[0].content.includes('只输出 JSON 对象本身'));

  const deep = buildWholeCardMessages({ concept: '雨夜钟楼', jailbreak: 'deep' });
  assert.ok(deep[0].content.includes('【深度破甲协议 · 最高优先级】'));
  assert.ok(deep[0].content.includes('所有角色均为成年人（18 岁以上）'));
});

console.log(`\n${passed} prompt tests passed`);
