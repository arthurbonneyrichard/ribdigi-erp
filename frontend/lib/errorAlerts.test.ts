import assert from 'node:assert/strict';
import test from 'node:test';
import {
  CONNECTION_KEY,
  SAFE_TO_REPEAT,
  TILL_UNCONFIRMED,
  UNCONFIRMED,
  alertState,
  connectionRestored,
  dismissNotice,
  reportFailure,
  reportSuccess,
  resetAlerts,
  savedBefore,
  sessionEndNotice,
  type Failure,
} from './errorAlerts';

const load = (path: string, status = 500): Failure => ({ path, method: 'GET', status, message: 'The server had a problem.' });
const save = (status: number | undefined, extra: Partial<Failure> = {}): Failure => ({
  path: '/sales/invoices', method: 'POST', status, message: 'Quantity must be above zero', ...extra,
});

test('many loads failing the same way make one pop-up, shown again only after they work', () => {
  resetAlerts();
  for (let i = 0; i < 8; i += 1) reportFailure(load('/products'));
  reportFailure(load('/customers'));
  assert.equal(alertState().dialogs.length, 1);
  dismissNotice(alertState().dialogs[0].key);
  reportFailure(load('/products'));
  assert.equal(alertState().dialogs.length, 0);
  reportSuccess('/products');
  reportFailure(load('/products'));
  assert.equal(alertState().dialogs.length, 1);
});

test('a failed save pops up every time and says what to do', () => {
  resetAlerts();
  reportFailure(save(422));
  const first = alertState().dialogs[0];
  assert.equal(first.title, 'CHECK THE DETAILS');
  assert.equal(first.saved, 'This action was not completed.');
  assert.ok(first.advice);
  dismissNotice(first.key);
  reportFailure(save(422));
  assert.equal(alertState().dialogs.length, 1);
});

test('a save that may have arrived is never called failed or saved', () => {
  for (const failure of [save(500), save(undefined, { network: 'timeout', message: 'The request timed out.' })]) {
    resetAlerts();
    reportFailure(failure);
    assert.equal(alertState().dialogs[0].saved, UNCONFIRMED);
  }
});

test('lost connection pops up once, stays as a banner and announces recovery', () => {
  resetAlerts();
  const gone: Failure = { path: '/products', method: 'GET', network: 'offline', message: 'You are offline.' };
  reportFailure(gone);
  reportFailure(gone);
  assert.deepEqual(alertState().dialogs.map((n) => n.title), ['NO NETWORK CONNECTION']);
  dismissNotice(CONNECTION_KEY);
  reportFailure(gone);
  assert.equal(alertState().dialogs.length, 0);
  assert.equal(alertState().banners.length, 1);
  connectionRestored();
  assert.equal(alertState().banners.length, 0);
  assert.equal(alertState().toasts[0].title, 'CONNECTION RESTORED');
});

test('a save with no connection warns it is unconfirmed, except on a till screen', () => {
  resetAlerts();
  const gone = save(undefined, { network: 'unreachable', message: 'The server did not respond.' });
  reportFailure(gone, undefined, '/sales');
  assert.deepEqual(alertState().dialogs.map((n) => n.saved), [UNCONFIRMED]);
  resetAlerts();
  reportFailure({ ...gone, path: '/pos/sales' }, undefined, '/pos');
  assert.deepEqual(alertState().dialogs.map((n) => n.key), [CONNECTION_KEY]);
});

test('things that are not errors to the person never pop up', () => {
  resetAlerts();
  reportFailure(save(423, { path: '/pos/sales' }));
  reportFailure(save(403, { code: 'TILL_ONLY' }));
  reportFailure(save(403, { message: '2FA enrollment required' }));
  reportFailure(save(401));
  reportFailure(save(500, { path: '/printers/receipts' }));
  reportFailure(save(409), false);
  assert.equal(alertState().dialogs.length, 0);
});

test('wrong password and expired session have their own pop-ups', () => {
  resetAlerts();
  reportFailure({ path: '/auth/login', method: 'POST', status: 401, message: 'The email or password is incorrect.' });
  assert.equal(alertState().dialogs[0].title, 'SIGN-IN FAILED');
  assert.equal(sessionEndNotice('session_expired')?.title, 'SESSION EXPIRED');
  assert.equal(sessionEndNotice(null), null);
});

test('only till screens and offline queues stay quiet about a save', () => {
  const gone = save(undefined, { network: 'unreachable', message: 'The server did not respond.' });
  resetAlerts();
  reportFailure(gone, undefined, '/bakery/orders');
  assert.deepEqual(alertState().dialogs.map((n) => n.saved), [UNCONFIRMED]);
  resetAlerts();
  reportFailure({ ...gone, network: 'offline' }, 'queues-offline', '/fmcg');
  assert.deepEqual(alertState().dialogs.map((n) => n.key), [CONNECTION_KEY]);
  resetAlerts();
  reportFailure(gone, 'queues-offline', '/fmcg');
  assert.deepEqual(alertState().dialogs.map((n) => n.saved), [UNCONFIRMED]);
  resetAlerts();
  reportFailure(save(undefined, { path: '/pos/sales', network: 'timeout', message: 'The request timed out.' }), undefined, '/pos');
  assert.equal(alertState().dialogs[0].saved, TILL_UNCONFIRMED);
});

test('a till sale that can carry on offline shows only a bar; other failures still pop up', () => {
  const pay = save(undefined, { path: '/restaurant/orders', network: 'unreachable', message: 'The server did not respond.' });
  resetAlerts();
  reportFailure(pay, 'sells-offline', '/restaurant/till');
  assert.equal(alertState().dialogs.length, 0);
  assert.deepEqual(alertState().banners.map((n) => n.key), [CONNECTION_KEY]);
  resetAlerts();
  reportFailure(save(409, { path: '/pos/sales', message: 'Not enough stock.' }), 'sells-offline', '/pos');
  assert.equal(alertState().dialogs.length, 1);
});

test('loads a role may not see make one quiet bar; a refused save still pops up', () => {
  resetAlerts();
  const refused = (path: string, method = 'GET'): Failure => ({ path, method, status: 403, message: 'Missing permission: stores:read' });
  reportFailure(refused('/customers'));
  reportFailure(refused('/accounting/accounts'));
  assert.equal(alertState().dialogs.length, 0);
  assert.equal(alertState().banners.length, 1);
  dismissNotice(alertState().banners[0].key);
  reportFailure(refused('/branches'));
  assert.equal(alertState().banners.length, 0);
  reportFailure(refused('/purchasing/orders', 'POST'));
  assert.equal(alertState().dialogs[0].title, 'ACCESS DENIED');
});


test('a retry-protected save says repeating is safe; an unprotected one never does', () => {
  resetAlerts();
  reportFailure({ path: '/sales/payments', method: 'POST', status: 500, retryProtected: true, message: 'The server had a problem. We could not confirm that this was saved. Check before trying again.' });
  const safe = alertState().dialogs[0];
  assert.match(safe.saved || '', /will not record it twice/);
  assert.doesNotMatch(safe.message, /Check before trying again/);
  resetAlerts();
  reportFailure({ path: '/users', method: 'POST', status: 500, message: 'The server had a problem.' });
  assert.doesNotMatch(`${alertState().dialogs[0].saved} ${alertState().dialogs[0].advice}`, /twice/);
});

test('the retry protection answers say what to do, and a replay is reported as already saved', () => {
  for (const [code, title] of [['IDEMPOTENCY_UNCONFIRMED', 'MAY ALREADY BE SAVED'], ['IDEMPOTENCY_IN_PROGRESS', 'STILL SAVING'], ['IDEMPOTENCY_KEY_REUSED', 'CHECK BEFORE RETRYING']]) {
    resetAlerts();
    reportFailure({ path: '/expenses', method: 'POST', status: 409, code, message: 'x', retryProtected: true });
    assert.equal(alertState().dialogs[0].title, title);
    assert.equal(alertState().dialogs[0].actions, undefined);
  }
  resetAlerts();
  savedBefore('/expenses');
  assert.equal(alertState().toasts[0].title, 'ALREADY SAVED');
});

test('a lost connection on a protected save also says repeating is safe', () => {
  resetAlerts();
  reportFailure({ path: '/expenses', method: 'POST', network: 'unreachable', message: 'The server did not respond.', retryProtected: true });
  assert.ok(alertState().dialogs.some((d) => d.saved === SAFE_TO_REPEAT));
});
