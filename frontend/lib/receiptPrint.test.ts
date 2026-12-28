import assert from 'node:assert/strict';
import test from 'node:test';
import { offlineReceiptText, receiptPhase } from './receiptPrint';

const job = (status: string, extra = {}) => ({ id: status, status, printer_name: 'Till', ...extra });

test('success is shown only when every direct printer reports printed', () => {
  assert.equal(receiptPhase([job('queued')], 0).phase, 'printing');
  assert.equal(receiptPhase([job('claimed')], 0).phase, 'printing');
  assert.equal(receiptPhase([job('printed'), job('queued')], 0).phase, 'printing');
  assert.equal(receiptPhase([job('printed'), job('failed')], 0).phase, 'failed');
  assert.equal(receiptPhase([job('printed')], 0).phase, 'printed');
});

test('no printer, dialog-only printer, sleeping agent and a silent printer are unavailable', () => {
  assert.equal(receiptPhase([], 0).phase, 'unavailable');
  assert.equal(receiptPhase([job('browser_pending')], 0).phase, 'unavailable');
  const asleep = job('queued', { agent_online: false });
  assert.equal(receiptPhase([asleep], 1_000).phase, 'printing');
  assert.equal(receiptPhase([asleep], 5_000).phase, 'unavailable');
  assert.equal(receiptPhase([job('claimed')], 30_000).phase, 'unavailable');
});

test('offline slip says it is not final and fits the roll', () => {
  const text = offlineReceiptText({
    company_name: 'Demo Mart',
    reference: 'OFF-1',
    currency: 'GHS',
    items: [{ name: 'A very long product name that will not fit', quantity: 2, line_total: 1234.5 }],
    total: 1234.5,
    payments: [{ payment_method: 'mobile_money', amount: 1234.5 }],
    cash_tendered: null,
  });
  assert.ok(text.includes('Not the final receipt.'));
  assert.ok(text.includes('1234.50'));
  assert.ok(text.split('\n').every((line) => line.length <= 32), text);
});

import { sendToTillAgent } from './receiptPrint';
import { dispatchDrawerKick, POS_DRAWER_KICK_EVENT } from './posDrawerBridge';

function withDesktop<T>(bridge: Record<string, unknown>, run: (events: Array<{ kick: string }>) => Promise<T>): Promise<T> {
  const g = globalThis as unknown as { window?: unknown };
  const before = g.window;
  const events: Array<{ kick: string }> = [];
  g.window = {
    ribdigiDesktop: { isDesktop: true, version: '0.1.0', ...bridge },
    dispatchEvent: (e: { detail: { kick_base64: string } }) => {
      events.push({ kick: e.detail.kick_base64 });
      return true;
    },
  };
  const CE = (globalThis as unknown as { CustomEvent?: unknown }).CustomEvent;
  if (!CE) (globalThis as unknown as { CustomEvent: unknown }).CustomEvent = class { type: string; detail: unknown; constructor(t: string, i?: { detail?: unknown }) { this.type = t; this.detail = i?.detail; } };
  return run(events).finally(() => {
    g.window = before;
    if (before === undefined) delete g.window;
  });
}

test('inside the desktop app an offline receipt prints through the app, not the localhost till agent', async () => {
  const calls: unknown[][] = [];
  let fetched = false;
  const realFetch = globalThis.fetch;
  globalThis.fetch = (async () => { fetched = true; throw new Error('no network'); }) as typeof fetch;
  try {
    await withDesktop(
      {
        printLocal: async (...a: unknown[]) => { calls.push(a); return { ok: true }; },
        drawerKick: async () => ({ ok: true }),
        hardwareStatus: async () => ({ ok: true, printerChosen: true, paired: false }),
      },
      async () => {
        await sendToTillAgent('OFF-1', 'Receipt text', false);
      },
    );
    assert.deepEqual(calls, [['OFF-1', 'Receipt text', false]]);
    assert.equal(fetched, false, 'no request to 127.0.0.1:8765');
    await assert.rejects(
      withDesktop(
        { printLocal: async () => ({ ok: false, message: 'The printer is out of paper' }), drawerKick: async () => ({ ok: true }), hardwareStatus: async () => ({ ok: true, printerChosen: true, paired: false }) },
        async () => sendToTillAgent('OFF-2', 'x', false),
      ),
      /out of paper/,
    );
  } finally {
    globalThis.fetch = realFetch;
  }
});

test('inside the desktop app the drawer pulse is asked of the app; the page never sends the bytes', async () => {
  let kicks = 0;
  await withDesktop(
    {
      printLocal: async () => ({ ok: true }),
      drawerKick: async (...args: unknown[]) => { assert.equal(args.length, 0, 'no bytes or target from the page'); kicks += 1; return { ok: true }; },
      hardwareStatus: async () => ({ ok: true, printerChosen: true, paired: false }),
    },
    async (events) => {
      dispatchDrawerKick({ mode: 'browser_bridge', kick_base64: 'G3AAGfo=', bridge: true });
      dispatchDrawerKick({ mode: 'network', kick_base64: 'G3AAGfo=' }); // the server already pulsed a network drawer
      await new Promise((r) => setTimeout(r, 20));
      assert.equal(kicks, 1);
      assert.equal(events.length, 1);
    },
  );
  void POS_DRAWER_KICK_EVENT;
});
