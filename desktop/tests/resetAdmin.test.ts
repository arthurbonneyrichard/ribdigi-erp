import test from 'node:test';
import assert from 'node:assert/strict';

// localEdition.ts imports electron; stand in for it so the reply parser can be tested on its own.
import Module from 'node:module';
const load = (Module as unknown as { _load: (r: string, ...a: unknown[]) => unknown })._load;
(Module as unknown as { _load: unknown })._load = function (request: string, ...rest: unknown[]) {
  if (request === 'electron') return { app: { getVersion: () => '0', getPath: () => '' }, clipboard: {}, dialog: {}, BrowserWindow: class {}, ipcMain: {} };
  return load.call(this, request, ...rest);
};

test('the tool reply is understood: ok with admins, a refusal message, and garbage', async () => {
  const { parseResetReply } = await import('../electron/main/localEdition');
  assert.deepEqual(parseResetReply('{"ok": true, "admins": [{"email":"a@b.c","name":"A","active":true}]}\n', ''), { ok: true, admins: [{ email: 'a@b.c', name: 'A', active: true }] });
  assert.deepEqual(parseResetReply('{"ok": true}\r\n', ''), { ok: true, admins: undefined });
  assert.deepEqual(parseResetReply('{"ok": false, "message": "Password must be at least 8 characters"}', ''), { ok: false, message: 'Password must be at least 8 characters' });
  const bad = parseResetReply('', 'Traceback...\nValueError: boom');
  assert.ok(!bad.ok && bad.message.includes('boom'));
  assert.ok(!parseResetReply('not json', '').ok);
});
