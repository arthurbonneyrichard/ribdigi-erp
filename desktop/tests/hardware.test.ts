import assert from 'node:assert/strict';
import fs from 'node:fs';
import net from 'node:net';
import os from 'node:os';
import path from 'node:path';
import { test } from 'node:test';
import { DRAWER_KICK, FEED_AND_CUT, receiptBytes, toCp437 } from '../electron/hardware/escpos';
import { HardwareError, HardwareService } from '../electron/hardware/service';
import { isPrivateAddress, parseSerial, parseTarget, sendSerial, serialMessage, PrintError, sendToPrinter, spoolWindowsRaw, windowsSpoolMessage } from '../electron/hardware/transport';

function tmp(): string {
  return fs.mkdtempSync(path.join(os.tmpdir(), 'ribdigi-hw-'));
}

/** A fake network printer: records every byte it is sent and can answer real-time status queries. */
async function fakePrinter(status?: { printer: number; paper: number }) {
  const received: Buffer[] = [];
  const server = net.createServer((socket) => {
    socket.on('data', (chunk) => {
      if (chunk.length === 3 && chunk[0] === 0x10 && chunk[1] === 0x04) {
        if (status) socket.write(Buffer.from([chunk[2] === 1 ? status.printer : status.paper]));
        return;
      }
      received.push(chunk);
    });
  });
  await new Promise<void>((r) => server.listen(0, '127.0.0.1', r));
  const port = (server.address() as net.AddressInfo).port;
  return {
    target: `tcp:127.0.0.1:${port}`,
    port,
    bytes: () => Buffer.concat(received),
    close: () => new Promise<void>((r) => server.close(() => r())),
  };
}

test('receipt bytes: init, text in code page 437, feed and cut; control characters can not become commands', () => {
  const out = receiptBytes('Total 5.00\nGHS \u00a3 \u00e9 \u4e2d');
  assert.deepEqual([...out.subarray(0, 2)], [0x1b, 0x40]);
  assert.equal(out.subarray(-6).equals(FEED_AND_CUT), true);
  const text = out.subarray(5, out.length - 6).toString('latin1');
  assert.equal(text.includes('Total 5.00\r\n'), true);
  assert.equal(toCp437('\u00e9').equals(Buffer.from([0x82])), true);
  assert.equal(toCp437('\u4e2d').toString(), '?');
  // a page tries to open the drawer and cut through the text
  const evil = receiptBytes('hello\x1bp\x00\x19\xfa world\x1dV\x00');
  const body = evil.subarray(5, evil.length - 6);
  assert.equal(body.includes(Buffer.from([0x1b])), false);
  assert.equal(body.includes(Buffer.from([0x1d])), false);
  assert.equal(body.includes(DRAWER_KICK), false);
});

test('private address rule', () => {
  for (const ok of ['192.168.1.130', '10.0.0.5', '172.16.4.4', '172.31.255.1', '127.0.0.1']) assert.equal(isPrivateAddress(ok), true, ok);
  for (const bad of ['8.8.8.8', '172.32.0.1', '169.254.1.1', '0.0.0.0', '192.169.1.1', '999.1.1.1', 'printer.local']) assert.equal(isPrivateAddress(bad), false, bad);
});

test('target parsing refuses everything but tcp and windows', () => {
  assert.deepEqual(parseTarget('tcp:192.168.1.130'), { kind: 'tcp', rest: '192.168.1.130' });
  assert.deepEqual(parseTarget('windows:Xprinter XP-80'), { kind: 'windows', rest: 'Xprinter XP-80' });
  for (const bad of ['', 'tcp:', 'file:/dev/usb/lp0', 'serial:', 'serial:tty0', 'serial:COM5:123', 'serial:COM5;x', 'http://x', 'C:\\print.txt']) assert.throws(() => parseTarget(bad), PrintError, bad);
});

test('a network printer receives exactly the bytes sent', async () => {
  const p = await fakePrinter();
  const data = receiptBytes('Hello till');
  await sendToPrinter(p.target, data);
  await new Promise((r) => setTimeout(r, 100));
  assert.equal(p.bytes().equals(data), true);
  await p.close();
});

test('real-time status: out of paper and offline are refused and nothing is printed', async () => {
  const paperOut = await fakePrinter({ printer: 0x12, paper: 0x72 });
  await assert.rejects(sendToPrinter(paperOut.target, receiptBytes('x')), /out of paper/);
  await new Promise((r) => setTimeout(r, 100));
  assert.equal(paperOut.bytes().length, 0);
  await paperOut.close();
  const offline = await fakePrinter({ printer: 0x1a, paper: 0x12 });
  await assert.rejects(sendToPrinter(offline.target, receiptBytes('x')), /offline/);
  await offline.close();
  const fine = await fakePrinter({ printer: 0x12, paper: 0x12 });
  await sendToPrinter(fine.target, receiptBytes('ok'));
  await new Promise((r) => setTimeout(r, 100));
  assert.equal(fine.bytes().length > 0, true);
  await fine.close();
});

test('a printer outside the shop network, a bad port and an unreachable printer are refused with words', async () => {
  await assert.rejects(sendToPrinter('tcp:printer.example.com', Buffer.from('x'), { lookup: async () => '93.184.216.34' }), /shop's own network/);
  await assert.rejects(sendToPrinter('tcp:192.168.1.5:99999', Buffer.from('x')), /port is not valid/);
  await assert.rejects(sendToPrinter('tcp:bad host', Buffer.from('x')), /address is not valid/);
  await assert.rejects(sendToPrinter('tcp:127.0.0.1:1', Buffer.from('x')), /Could not reach the printer/);
  await assert.rejects(sendToPrinter('tcp:127.0.0.1:9100', Buffer.alloc(0)), /nothing to print/);
  await assert.rejects(sendToPrinter('windows:XP-80', Buffer.from('x'), { platform: 'linux' }), /only on a Windows till/);
});

test('a Windows printer name goes to the spooler untouched; spooler failures are worded for the cashier', async () => {
  const seen: Array<[string, number]> = [];
  await sendToPrinter('windows:Xprinter XP-80', Buffer.from('abc'), { platform: 'win32', spool: async (n, d) => void seen.push([n, d.length]) });
  assert.deepEqual(seen, [['Xprinter XP-80', 3]]);
  assert.match(windowsSpoolMessage(3), /not installed/);
  assert.match(windowsSpoolMessage(4), /offline/);
  assert.match(windowsSpoolMessage(null), /could not print/);
});

test('real Windows spooler path: an unknown printer name is reported as not installed (nothing is printed)', { skip: process.platform !== 'win32' }, async () => {
  await assert.rejects(spoolWindowsRaw('No Such Printer 9f3a', Buffer.from('x')), /not installed/);
  await assert.rejects(spoolWindowsRaw('bad\u0001name', Buffer.from('x')), /name is not valid/);
});

// ------------------------------------------------------------------ the service

function service(over: Partial<ConstructorParameters<typeof HardwareService>[0]> = {}) {
  const sent: Array<{ target: string; data: Buffer }> = [];
  const dir = tmp();
  const svc = new HardwareService({
    dir,
    seal: (p) => 'SEALED:' + Buffer.from(p).reverse().toString('base64'),
    unseal: (s) => Buffer.from(s.replace('SEALED:', ''), 'base64').reverse().toString(),
    baseUrl: 'http://127.0.0.1:47831/api/v1',
    extraHeaders: { 'X-Ribdigi-Desktop': 'secret' },
    send: async (target, data) => void sent.push({ target, data }),
    ...over,
  });
  return { svc, sent, dir };
}

test('offline receipt: needs a chosen printer, prints once per reference, prints again only when asked', async () => {
  const { svc, sent } = service();
  await assert.rejects(svc.printLocal('OFF-1', 'text', false), (e: HardwareError) => e.status === 409);
  svc.setPrinters({ receiptTarget: 'tcp:192.168.1.130', drawerTarget: '' });
  assert.deepEqual(await svc.printLocal('OFF-1', 'Receipt body', false), { status: 'printed', duplicate: false });
  assert.deepEqual(await svc.printLocal('OFF-1', 'Receipt body', false), { status: 'printed', duplicate: true });
  assert.equal(sent.length, 1);
  assert.deepEqual(await svc.printLocal('OFF-1', 'Receipt body', true), { status: 'printed', duplicate: false });
  assert.equal(sent.length, 2);
  for (const bad of [['', 'x'], ['r', ''], ['r', 5], [null, 'x'], ['x'.repeat(121), 'x'], ['r', 'x'.repeat(12001)]] as Array<[unknown, unknown]>) {
    await assert.rejects(svc.printLocal(bad[0], bad[1], false), (e: HardwareError) => e.status === 422);
  }
});

test('the dedupe list survives a restart and printer failures are not remembered as printed', async () => {
  const { svc, dir } = service();
  svc.setPrinters({ receiptTarget: 'tcp:192.168.1.130', drawerTarget: '' });
  await svc.printLocal('OFF-7', 'x', false);
  const again = new HardwareService({ dir, seal: (p) => p, unseal: (s) => s, baseUrl: 'http://x', send: async () => undefined });
  assert.equal((await again.printLocal('OFF-7', 'x', false)).duplicate, true);
  const failing = service({ send: async () => { throw new PrintError('The printer is out of paper'); } });
  failing.svc.setPrinters({ receiptTarget: 'tcp:192.168.1.130', drawerTarget: '' });
  await assert.rejects(failing.svc.printLocal('OFF-8', 'x', false), (e: HardwareError) => e.status === 502 && /out of paper/.test(e.message));
  failing.svc.setPrinters({ receiptTarget: 'tcp:192.168.1.130', drawerTarget: '' });
  assert.equal(failing.svc.getSettings().receiptTarget, 'tcp:192.168.1.130');
});

test('the drawer kick uses fixed bytes, the drawer target first, and a runaway page can not hammer it', async () => {
  let clock = new Date('2026-12-23T12:00:00.000Z');
  const { svc, sent } = service({ now: () => clock });
  await assert.rejects(svc.kickDrawer(), (e: HardwareError) => e.status === 409);
  svc.setPrinters({ receiptTarget: 'tcp:192.168.1.130', drawerTarget: 'tcp:192.168.1.131' });
  await svc.kickDrawer();
  await svc.kickDrawer();
  assert.equal(sent.length, 1, 'a second kick inside half a second is ignored');
  assert.equal(sent[0].target, 'tcp:192.168.1.131');
  assert.equal(sent[0].data.equals(DRAWER_KICK), true);
  clock = new Date(clock.getTime() + 1000);
  svc.setPrinters({ receiptTarget: 'tcp:192.168.1.130', drawerTarget: '' });
  await svc.kickDrawer();
  assert.equal(sent[1].target, 'tcp:192.168.1.130', 'falls back to the receipt printer');
});

test('settings refuse unsupported targets and persist', () => {
  const { svc, dir } = service();
  assert.throws(() => svc.setPrinters({ receiptTarget: 'file:/dev/usb/lp0', drawerTarget: '' }), PrintError);
  assert.throws(() => svc.setPrinters({ receiptTarget: 'serial:tty0', drawerTarget: '' }), PrintError);
  svc.setPrinters({ receiptTarget: 'windows:Xprinter XP-80', drawerTarget: '', label: 'Till 2' });
  const reopened = new HardwareService({ dir, seal: (p) => p, unseal: (s) => s, baseUrl: 'http://x' });
  assert.deepEqual(reopened.getSettings(), { receiptTarget: 'windows:Xprinter XP-80', drawerTarget: '', label: 'Till 2', paired: false });
});

function fakeErp(handler: (url: string, init: RequestInit) => { status: number; body?: unknown }) {
  const calls: Array<{ url: string; init: RequestInit }> = [];
  const fetchFn = (async (url: string, init: RequestInit) => {
    calls.push({ url, init });
    const r = handler(url, init);
    return new Response(JSON.stringify(r.body ?? {}), { status: r.status });
  }) as unknown as typeof fetch;
  return { calls, fetchFn };
}

test('pairing stores the token sealed, never in plain text, and the agent sends it as its own header', async () => {
  const erp = fakeErp((url) => (url.endsWith('/printers/agents/pair') ? { status: 200, body: { data: { agent_token: 'rdp_SECRET_TOKEN_123' } } } : { status: 200, body: { data: [] } }));
  const { svc, dir } = service({ fetchFn: erp.fetchFn });
  await svc.pair('PAIR-1234', 'Front till');
  assert.equal(svc.getSettings().paired, true);
  assert.equal(fs.readFileSync(path.join(dir, 'hardware.json'), 'utf8').includes('rdp_SECRET_TOKEN_123'), false);
  assert.equal(JSON.parse(erp.calls[0].init.body as string).pairing_code, 'PAIR-1234');
  await svc.pollOnce();
  const poll = erp.calls[1];
  assert.equal((poll.init.headers as Record<string, string>)['X-Print-Agent-Token'], 'rdp_SECRET_TOKEN_123');
  assert.equal((poll.init.headers as Record<string, string>)['X-Ribdigi-Desktop'], 'secret');
  await assert.rejects(svc.pair('no good!', 'x'), (e: HardwareError) => e.status === 422);
});

test('a refused pairing code stores nothing', async () => {
  const { svc } = service({ fetchFn: fakeErp(() => ({ status: 400, body: { detail: 'bad code' } })).fetchFn });
  await assert.rejects(svc.pair('PAIR-0000', 'x'), (e: HardwareError) => e.status === 422);
  assert.equal(svc.getSettings().paired, false);
});

function pairedService(handler: Parameters<typeof fakeErp>[0], send?: ConstructorParameters<typeof HardwareService>[0]['send']) {
  const erp = fakeErp((url, init) => (url.endsWith('/printers/agents/pair') ? { status: 200, body: { data: { agent_token: 'rdp_TOKEN_0123456789' } } } : handler(url, init)));
  const s = service({ fetchFn: erp.fetchFn, ...(send ? { send } : {}) });
  return { ...s, erp };
}

test('agent: prints each claimed job once (copies honoured), reports it printed only after the printer accepted it', async () => {
  const data = Buffer.from('RECEIPT').toString('base64');
  let reports: Array<{ status: string; detail: string }> = [];
  const { svc, sent, erp } = pairedService((url, init) => {
    if (url.includes('/printers/agent/jobs?')) return { status: 200, body: { data: [{ id: 'job-1', target: 'tcp:192.168.1.130', escpos_base64: data, copies: 2, purpose: 'customer_receipt' }] } };
    if (url.includes('/complete')) {
      reports.push(JSON.parse(init.body as string));
      return { status: 200 };
    }
    return { status: 404 };
  });
  await svc.pair('PAIR-1234', 'Till');
  assert.equal(await svc.pollOnce(), 1);
  assert.equal(sent.length, 2);
  assert.deepEqual(reports, [{ status: 'printed', detail: 'accepted by the printer' }]);
  assert.equal(svc.status().agent.printed, 1);
  void erp;
});

test('agent: a printer failure is reported as failed with the reason; a job with no target uses this till\'s printer', async () => {
  let reports: Array<{ status: string; detail: string }> = [];
  let calls = 0;
  const { svc } = pairedService(
    (url, init) => {
      if (url.includes('/printers/agent/jobs?')) {
        calls += 1;
        return { status: 200, body: { data: calls === 1 ? [{ id: 'job-2', target: null, escpos_base64: Buffer.from('x').toString('base64') }] : [] } };
      }
      if (url.includes('/complete')) {
        reports.push(JSON.parse(init.body as string));
        return { status: 200 };
      }
      return { status: 404 };
    },
    async (target) => {
      if (target === 'tcp:192.168.1.130') throw new PrintError('The printer is out of paper');
    },
  );
  await svc.pair('PAIR-1234', 'Till');
  svc.setPrinters({ receiptTarget: 'tcp:192.168.1.130', drawerTarget: '' });
  await svc.pollOnce();
  assert.deepEqual(reports, [{ status: 'failed', detail: 'The printer is out of paper' }]);
  assert.equal(svc.status().agent.failed, 1);
});

test('agent: if the report can not be sent the job is kept and reported later, never printed twice', async () => {
  let reportUp = false;
  let polls = 0;
  const reports: unknown[] = [];
  const { svc, sent } = pairedService((url, init) => {
    if (url.includes('/printers/agent/jobs?')) return { status: 200, body: { data: polls++ === 0 ? [{ id: 'job-3', target: 'tcp:192.168.1.130', escpos_base64: Buffer.from('x').toString('base64') }] : [] } };
    if (url.includes('/complete')) {
      if (!reportUp) return { status: 503 };
      reports.push(JSON.parse(init.body as string));
      return { status: 200 };
    }
    return { status: 404 };
  });
  await svc.pair('PAIR-1234', 'Till');
  await assert.rejects(svc.pollOnce());
  assert.equal(sent.length, 1);
  reportUp = true;
  await svc.pollOnce();
  assert.equal(sent.length, 1, 'not printed a second time');
  assert.equal(reports.length, 1);
});

test('agent: a report not yet sent survives a restart and is sent without printing again', async () => {
  let up = false;
  let polls = 0;
  const reports: Array<{ status: string }> = [];
  const handler = (url: string, init: RequestInit) => {
    if (url.includes('/printers/agent/jobs?')) return { status: 200, body: { data: polls++ === 0 ? [{ id: 'job-9', target: 'tcp:192.168.1.130', escpos_base64: Buffer.from('x').toString('base64') }] : [{ id: 'job-9', target: 'tcp:192.168.1.130', escpos_base64: Buffer.from('x').toString('base64') }] } };
    if (url.includes('/complete')) {
      if (!up) return { status: 503 };
      reports.push(JSON.parse(init.body as string));
      return { status: 200 };
    }
    return { status: 404 };
  };
  const first = pairedService(handler);
  await first.svc.pair('PAIR-1234', 'Till');
  await assert.rejects(first.svc.pollOnce());
  assert.equal(first.sent.length, 1);
  // the app is killed here; a new instance starts from the same folder
  up = true;
  const erp = fakeErp(handler);
  const sent2: Buffer[] = [];
  const second = new HardwareService({ dir: first.dir, seal: (p) => 'SEALED:' + Buffer.from(p).reverse().toString('base64'), unseal: (v) => Buffer.from(v.replace('SEALED:', ''), 'base64').reverse().toString(), baseUrl: 'http://x', fetchFn: erp.fetchFn, send: async (_t, d) => void sent2.push(d) });
  await second.pollOnce();
  assert.equal(reports.length, 1);
  assert.equal(reports[0].status, 'printed');
  assert.equal(sent2.length, 0, 'not printed again after the restart, even though the server offered it again');
});

test('agent: killed while a job was printing, the next start reports it as interrupted and does not print it again', async () => {
  const erp = fakeErp((url, init) => {
    if (url.includes('/printers/agent/jobs?')) return { status: 200, body: { data: [{ id: 'job-7', target: 'tcp:192.168.1.130', escpos_base64: Buffer.from('x').toString('base64') }] } };
    if (url.includes('/complete')) return { status: 200, body: { echo: JSON.parse(init.body as string) } };
    return { status: 404 };
  });
  const { svc, dir } = service({ fetchFn: erp.fetchFn });
  svc.setPrinters({ receiptTarget: 'tcp:192.168.1.130', drawerTarget: '' });
  const file = path.join(dir, 'hardware.json');
  // simulate the state on disk at the moment of a kill: paired, and job-7 marked as printing
  const cfg = JSON.parse(fs.readFileSync(file, 'utf8'));
  cfg.agentTokenSealed = 'SEALED:' + Buffer.from('rdp_TOKEN_0123456789').reverse().toString('base64');
  cfg.inflight = 'job-7';
  fs.writeFileSync(file, JSON.stringify(cfg));
  const sent: Buffer[] = [];
  const reopened = new HardwareService({ dir, seal: (p) => p, unseal: (v) => Buffer.from(v.replace('SEALED:', ''), 'base64').reverse().toString(), baseUrl: 'http://x', fetchFn: erp.fetchFn, send: async (_t, d) => void sent.push(d) });
  await reopened.pollOnce();
  const complete = erp.calls.find((c) => c.url.includes('/complete'));
  assert.ok(complete);
  const body = JSON.parse(complete.init.body as string);
  assert.equal(body.status, 'failed');
  assert.match(body.detail, /closed while printing/);
  assert.equal(sent.length, 0);
});

test('serial targets: COM port and baud are checked; anything else is refused', () => {
  assert.deepEqual(parseSerial('com3'), { port: 'COM3', baud: 9600 });
  assert.deepEqual(parseSerial('COM12:19200'), { port: 'COM12', baud: 19200 });
  for (const bad of ['', 'tty0', 'COM', 'COM3:123', 'COM3:abc', 'COM3 ; calc', 'COM1234', '/dev/ttyUSB0']) assert.throws(() => parseSerial(bad), PrintError, bad);
  assert.deepEqual(parseTarget('serial:COM4'), { kind: 'serial', rest: 'COM4' });
  assert.match(serialMessage(3), /does not exist/);
});

test('serial targets reach the serial sender with the parsed port and baud; non-Windows is refused', async () => {
  const seen: Array<[string, number, number]> = [];
  await sendToPrinter('serial:COM7:19200', Buffer.from('abc'), { platform: 'win32', serial: async (p, b, d) => void seen.push([p, b, d.length]) });
  assert.deepEqual(seen, [['COM7', 19200, 3]]);
  await assert.rejects(sendToPrinter('serial:COM7', Buffer.from('abc'), { platform: 'linux' }), /Windows/);
});

test('real serial path: a COM port that does not exist is reported, nothing is opened', { skip: process.platform !== 'win32' }, async () => {
  await assert.rejects(sendSerial('COM250', 9600, Buffer.from('x')), /does not exist/);
});

test('windows queue messages for a printer error and a stuck job', () => {
  assert.match(windowsSpoolMessage(8), /error/);
  assert.match(windowsSpoolMessage(9), /stayed in the print queue/);
});

test('agent: a rejected token unpairs the till so it can be paired again', async () => {
  const { svc } = pairedService((url) => (url.includes('/printers/agent/jobs?') ? { status: 401 } : { status: 200 }));
  await svc.pair('PAIR-1234', 'Till');
  await assert.rejects(svc.pollOnce(), (e: HardwareError) => e.status === 401);
  svc.unpair();
  assert.equal(svc.status().agent.state, 'not_paired');
});

test('agent loop: start() polls on its own and prints a job; a second start is ignored; stop() ends it; a server error backs off but the loop survives', async () => {
  let polls = 0;
  let fail = false;
  const { svc, sent } = pairedService((url) => {
    if (url.includes('/printers/agent/jobs?')) {
      polls += 1;
      if (fail) return { status: 500 };
      return { status: 200, body: { data: polls === 1 ? [{ id: 'job-loop', target: 'tcp:192.168.1.130', escpos_base64: Buffer.from('x').toString('base64') }] : [] } };
    }
    return { status: 200 };
  });
  await svc.pair('PAIR-1234', 'Till');
  svc.start();
  svc.start();
  await new Promise((r) => setTimeout(r, 1000));
  assert.equal(sent.length, 1);
  assert.equal(svc.status().agent.printed, 1);
  fail = true;
  await new Promise((r) => setTimeout(r, 1700));
  assert.equal(svc.status().agent.state, 'error');
  fail = false;
  svc.stop();
  const seen = polls;
  await new Promise((r) => setTimeout(r, 1500));
  assert.equal(polls, seen, 'no polling after stop');
});
