import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { join } from 'node:path';

const root = process.env.NEW_API_PATCHED_SOURCE;
assert.ok(root, 'NEW_API_PATCHED_SOURCE must point to the patched source');
const read = (name) => readFileSync(join(root, 'web/src', name), 'utf8');

test('unified boundary handles 401 without clearing the user or rewriting the original URL', () => {
  const source = read('helpers/utils.jsx');
  const handler = source.slice(source.indexOf('export const MAIN_SESSION_RECHECK_EVENT'), source.indexOf('export function showWarning'));
  const window = Object.assign(new EventTarget(), { location: { href: '/console/channel?page=2#main' } });
  const removals = [];
  const { MAIN_SESSION_RECHECK_EVENT, showError, requestMainSessionRecheck } = new Function('window', 'localStorage', 'console',
    handler.replaceAll('export ', '') + '\nreturn { MAIN_SESSION_RECHECK_EVENT, showError, requestMainSessionRecheck };'
  )(window, { removeItem: (key) => removals.push(key) }, { error() {} });
  const expired = { message: 'expired', name: 'AxiosError', response: { status: 401 } };
  let checks = 0;
  const listener = (event) => { checks++; event.preventDefault(); };
  window.addEventListener(MAIN_SESSION_RECHECK_EVENT, listener);
  showError(expired);
  assert.equal(checks, 1);
  assert.deepEqual(removals, []);
  assert.equal(window.location.href, '/console/channel?page=2#main');
  assert.equal(requestMainSessionRecheck({ ...expired, config: { skipErrorHandler: true } }), false);
  assert.equal(requestMainSessionRecheck({ ...expired, response: { status: 503 } }), false);
  window.removeEventListener(MAIN_SESSION_RECHECK_EVENT, listener);
  showError(expired);
  assert.deepEqual(removals, ['user']);
  assert.equal(window.location.href, '/login?expired=true');
});

test('the rebuilt request instance and current private page are connected to session recheck', () => {
  const api = read('helpers/api.js');
  const rebuilt = api.slice(api.indexOf('export function updateAPI'), api.indexOf('API.interceptors.response.use(\n'));
  assert.match(rebuilt, /requestMainSessionRecheck\(error\)/);
  const boundary = read('components/auth/MainUnifiedBoundary.jsx');
  assert.match(boundary, /if \(!privatePageRef\.current\) return;\s+event\.preventDefault\(\);\s+refresh\(\)/);
  assert.match(boundary, /removeEventListener\(MAIN_SESSION_RECHECK_EVENT, recheckAfterUnauthorized\)/);
  assert.match(boundary, /\`\$\{location\.pathname\}\$\{location\.search\}\$\{location\.hash\}\`/);
});
