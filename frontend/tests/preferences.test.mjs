import assert from 'node:assert/strict';
import { test } from 'node:test';
import { readFileSync, readdirSync } from 'node:fs';
import ts from 'typescript';
import { translate } from '../src/i18n.ts';
import { zhCN } from '../src/locales/zh-CN.ts';
import { preferredLanguage, readPreferences, getPreferences, setPreferences, subscribePreferences, LANGUAGE_KEY, THEME_KEY } from '../src/preferences.ts';
import { jobStatus } from '../src/job-status.ts';
import { encodingPauseState } from '../src/encoding-pause.ts';

test('browser language matching uses supported languages and a predictable fallback', () => {
  assert.equal(preferredLanguage(['fr-FR', 'zh-Hans-CN']), 'zh-CN');
  assert.equal(preferredLanguage(['en-GB', 'zh-CN']), 'en');
  assert.equal(preferredLanguage(['zh-CN', 'en-US']), 'zh-CN');
  assert.equal(preferredLanguage(['de-DE']), 'en');
});

test('blocked storage and invalid saved preferences have safe defaults', t => {
  const descriptor = Object.getOwnPropertyDescriptor(globalThis, 'localStorage');
  t.after(() => descriptor ? Object.defineProperty(globalThis, 'localStorage', descriptor) : delete globalThis.localStorage);
  Object.defineProperty(globalThis, 'localStorage', { configurable: true, get() { throw new Error('blocked'); } });
  assert.equal(readPreferences().theme, 'system');
  assert.ok(['en', 'zh-CN'].includes(readPreferences().language));
  Object.defineProperty(globalThis, 'localStorage', { configurable: true, value: { getItem: () => 'invalid' } });
  assert.equal(readPreferences().theme, 'system');
});

test('catalog translations preserve placeholder identity and interpolate values as plain text', () => {
  for (const [key, value] of Object.entries(zhCN)) {
    const placeholders = value => [...value.matchAll(/\{([a-zA-Z][\w]*)\}/g)].map(match => match[1]).sort();
    assert.deepEqual(placeholders(value), placeholders(key), key);
    assert.ok(value.trim(), key);
  }
  assert.equal(translate('Move {value1} up', { value1: '轨道 <1>' }, 'zh-CN'), '上移 轨道 <1>');
  assert.equal(translate('Move {value1} up', { value1: 'Track 1' }, 'en'), 'Move Track 1 up');
  assert.equal(translate('Unrecognized server text', {}, 'zh-CN'), 'Unrecognized server text');
  assert.equal(translate('Source {value1}', {}, 'en'), 'Source {value1}');
});

test('every explicit frontend UI message has a Simplified Chinese translation', () => {
  const root = new URL('../src/', import.meta.url);
  const missing = [];
  for (const name of readdirSync(root).filter(name => /\.tsx?$/.test(name))) {
    const source = ts.createSourceFile(name, readFileSync(new URL(name, root), 'utf8'), ts.ScriptTarget.Latest, true);
    function visit(node) {
      if (ts.isCallExpression(node) && ['t', 'tr'].includes(node.expression.getText(source)) && node.arguments[0] && ts.isStringLiteral(node.arguments[0])) {
        const key = node.arguments[0].text;
        if (!Object.hasOwn(zhCN, key)) missing.push(`${name}: ${key}`);
      }
      ts.forEachChild(node, visit);
    }
    visit(source);
  }
  assert.deepEqual(missing, []);
});

test('preferences persist independently of job data and status localization preserves execution semantics', t => {
  const original = { ...getPreferences() };
  const descriptor = Object.getOwnPropertyDescriptor(globalThis, 'localStorage');
  const values = new Map();
  Object.defineProperty(globalThis, 'localStorage', { configurable: true, value: { getItem: key => values.get(key) ?? null, setItem: (key, value) => values.set(key, value) } });
  let notifications = 0;
  const unsubscribe = subscribePreferences(() => notifications++);
  t.after(() => { unsubscribe(); setPreferences(original); descriptor ? Object.defineProperty(globalThis, 'localStorage', descriptor) : delete globalThis.localStorage; });
  const job = { state: 'ENCODING', tasks: [{ type: 'encode', status: 'QUEUED', created_at: '2026-11-30T00:00:00Z' }] };
  const originalJob = JSON.stringify(job);
  setPreferences({ language: 'en', theme: 'light' });
  const english = jobStatus(job);
  setPreferences({ language: 'zh-CN', theme: 'dark' });
  const chinese = jobStatus(job);
  assert.equal(english.label, 'Encoding queued');
  assert.equal(chinese.label, '编码已排队');
  assert.equal(chinese.tone, english.tone);
  assert.equal(values.get(LANGUAGE_KEY), 'zh-CN');
  assert.equal(values.get(THEME_KEY), 'dark');
  assert.equal(JSON.stringify(job), originalJob);
  const waitingTask = { id: 'waiting', type: 'encode', status: 'RUNNING', can_pause: true, pause_requested: true, paused_at: '2026-11-30T00:00:00Z', resume_requested_at: '2026-11-30T00:00:01Z', created_at: '2026-11-30T00:00:00Z' };
  const snapshot = JSON.stringify(waitingTask);
  assert.equal(jobStatus({ ...job, tasks: [waitingTask] }).label, '编码等待名额');
  assert.equal(jobStatus({ ...job, tasks: [waitingTask] }).tone, 'queued');
  const pause = encodingPauseState(waitingTask);
  assert.equal(translate(pause.status, {}, 'zh-CN'), '等待编码名额');
  assert.equal(translate(pause.label, {}, 'zh-CN'), '保持暂停');
  assert.equal(pause.action, 'pause');
  assert.equal(JSON.stringify(waitingTask), snapshot);
  assert.ok(notifications >= 1);
  const current = notifications;
  setPreferences({ language: 'zh-CN', theme: 'dark' });
  assert.equal(notifications, current);
});
