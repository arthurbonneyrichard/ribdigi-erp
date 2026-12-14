import assert from 'node:assert/strict';
import test from 'node:test';
import { isHandledElsewhere, reportFailure, resetAlerts, setFailureRecorder, type FailureEvent } from './errorAlerts';
import { QUEUE_LIMIT, REPEAT_QUIET_MS, createReporter, type Report } from './errorReports';

function setup(status: () => Promise<number> = async () => 200) {
  const data = new Map<string, string>();
  const sent: Report[][] = [];
  let tenant = 't1';
  let clock = 1000;
  const reporter = createReporter({
    store: () => ({ getItem: (k) => data.get(k) ?? null, setItem: (k, v) => void data.set(k, v) }),
    tenant: () => tenant,
    send: async (reports) => {
      sent.push(reports);
      return status();
    },
    now: () => clock,
  });
  return { reporter, sent, as: (t: string) => (tenant = t), tick: (ms: number) => (clock += ms) };
}

const event = (extra: Partial<FailureEvent> = {}): FailureEvent => ({
  kind: 'request', severity: 'error', title: 'SERVER PROBLEM', message: 'x', path: '/sales?q=secret', ...extra,
});

test('a report waits on the device until the server takes it, without the query string', async () => {
  let up = false;
  const s = setup(async () => {
    if (!up) throw new Error('offline');
    return 200;
  });
  s.reporter.add(event());
  await s.reporter.flush();
  assert.equal(s.reporter.pending(), 1);
  up = true;
  await s.reporter.flush();
  assert.equal(s.reporter.pending(), 0);
  assert.equal(s.sent[1][0].path, '/sales');
});

test('server trouble keeps the report; a refusal it will never accept drops it', async () => {
  const codes = [503, 429, 422];
  const s = setup(async () => codes.shift() as number);
  s.reporter.add(event());
  await s.reporter.flush();
  await s.reporter.flush();
  assert.equal(s.reporter.pending(), 1);
  await s.reporter.flush();
  assert.equal(s.reporter.pending(), 0);
});

test('one company never sends another company\'s reports, and nobody signed in records nothing', async () => {
  const s = setup();
  s.reporter.add(event());
  s.as('t2');
  await s.reporter.flush();
  assert.equal(s.sent.length, 0);
  s.as('');
  assert.equal(s.reporter.add(event({ title: 'OTHER' })), false);
  assert.equal(s.reporter.pending(), 1);
});

test('an immediate repeat is dropped and the queue has a ceiling', () => {
  const s = setup();
  assert.equal(s.reporter.add(event()), true);
  assert.equal(s.reporter.add(event()), false);
  s.tick(REPEAT_QUIET_MS + 1);
  assert.equal(s.reporter.add(event()), true);
  for (let i = 0; i < QUEUE_LIMIT + 10; i += 1) s.reporter.add(event({ title: `T${i}` }));
  assert.equal(s.reporter.pending(), QUEUE_LIMIT);
});

test('shown failures are recorded; sign-in, role-hidden loads and the report itself are not', () => {
  const got: FailureEvent[] = [];
  resetAlerts();
  setFailureRecorder((e) => got.push(e));
  reportFailure({ path: '/auth/login', method: 'POST', status: 401, message: 'no' });
  reportFailure({ path: '/stores', method: 'GET', status: 403, message: 'Missing permission: stores:read' });
  reportFailure({ path: '/error-reports', method: 'POST', status: 500, message: 'no' });
  assert.equal(got.length, 0);
  reportFailure({ path: '/sales/payments', method: 'POST', status: 500, message: 'The server had a problem.', reference: 'abc123' });
  assert.deepEqual([got[0].kind, got[0].status_code, got[0].reference], ['request', 500, 'abc123']);
  reportFailure({ path: '/sales', method: 'GET', network: 'unreachable', message: 'gone' });
  assert.equal(got[1].kind, 'network');
  assert.equal(isHandledElsewhere({ path: '/error-reports', method: 'GET', status: 500, message: 'x' }), false);
});
