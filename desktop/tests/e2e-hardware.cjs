'use strict';
// End-to-end for the printer and cash drawer inside the real app, against a SIMULATED network printer (a TCP server that
// records the bytes it is sent). No real printer is touched.
//   offline receipt through the page bridge -> printed once; drawer pulse; the ERP page cannot reach the settings channels;
//   the native Hardware window saves settings, sends a test slip and a drawer pulse; the till is paired with the real backend
//   and an online sale prints through the app's own agent, the server marking the job printed.
//   E2E_COMPANY=<code> E2E_EMAIL=<email> E2E_PASSWORD=<password> [E2E_API=...] node tests/e2e-hardware.cjs
const fs = require('fs');
const net = require('net');
const L = require('./e2e-lib.cjs');

const API = process.env.E2E_API || 'http://127.0.0.1:8001/api/v1';
const click = (t) => `(() => { const b = [...document.querySelectorAll('button')].find((b) => b.offsetParent && (b.getAttribute('aria-label') || b.textContent).trim().startsWith(${JSON.stringify(t)})); if (!b) throw new Error('no button ' + ${JSON.stringify(t)}); b.click(); return true; })()`;
const text = 'document.body.innerText';
async function api(method, p, body, token) {
  const r = await fetch(API + p, { method, headers: { 'Content-Type': 'application/json', ...(token ? { Authorization: 'Bearer ' + token } : {}) }, body: body ? JSON.stringify(body) : undefined });
  const t = await r.text();
  try { return { status: r.status, body: JSON.parse(t) }; } catch { return { status: r.status, body: t }; }
}

(async () => {
  const cred = L.credentials();
  await L.waitPortFree();
  // the simulated printer
  const chunks = [];
  const printer = net.createServer((s) => s.on('data', (d) => { if (!(d.length === 3 && d[0] === 0x10 && d[1] === 0x04)) chunks.push(d); }));
  await new Promise((r) => printer.listen(0, '127.0.0.1', r));
  const port = printer.address().port;
  const got = () => Buffer.concat(chunks);
  const KICK = Buffer.from([0x1b, 0x70, 0x00, 0x19, 0xfa]);
  const out = {};
  const profile = L.newProfile();
  let child, c, h;
  try {
    const login = await api('POST', '/auth/login', { tenant_id: cred.company, email: cred.email, password: cred.password, portal: 'admin' });
    const token = (login.body.data || login.body).access_token;

    child = L.launch(profile, ['--pos', '--hardware']);
    c = L.cdp(await L.pageSocket());
    await c.ready;
    h = L.cdp(await L.pageSocket(9333, 60000, 'data:text/html'));
    await h.ready;
    await L.waitFor(h, `!!window.ribdigiHardware`, 'hardware window bridge');

    // The settings window
    out.installedPrinters = await h.eval(`window.ribdigiHardware.listPrinters().then((n) => Array.isArray(n))`);
    out.refusedFile = (await h.eval(`window.ribdigiHardware.save({ receiptTarget: 'file:/dev/usb/lp0', drawerTarget: '' })`)).ok === false;
    out.saved = (await h.eval(`window.ribdigiHardware.save({ receiptTarget: 'tcp:127.0.0.1:${port}', drawerTarget: '', label: 'E2E till' })`)).ok === true;
    out.testSlip = (await h.eval(`window.ribdigiHardware.testPrint()`)).ok === true;
    await L.sleep(300);
    out.slipBytes = got().toString('latin1').includes('RIBDIGI test print');
    chunks.length = 0;
    await L.sleep(600);
    out.testDrawer = (await h.eval(`window.ribdigiHardware.testDrawer()`)).ok === true;
    await L.sleep(300);
    out.drawerBytes = got().equals(KICK);
    chunks.length = 0;

    // The ERP page: can ask to print text and to open the drawer, nothing else
    await L.signIn(c, cred);
    await L.waitFor(c, `location.pathname === '/pos'`, 'till page', 30000);
    out.pageHasNoSettingsBridge = await c.eval(`typeof window.ribdigiHardware === 'undefined'`);
    out.pageStatus = await c.eval(`window.ribdigiDesktop.hardwareStatus()`);
    const evil = 'Hello Receipt\\u001bp\\u0000\\u0019\\u00fa tail';
    out.print1 = await c.eval(`window.ribdigiDesktop.printLocal('OFF-E2E-HW-1', ${JSON.stringify('Hello Receipt\u001bp\u0000\u0019\u00fa tail')}, false)`);
    out.print2 = await c.eval(`window.ribdigiDesktop.printLocal('OFF-E2E-HW-1', 'Hello Receipt', false)`);
    await L.sleep(300);
    const printed = got();
    out.printedText = printed.toString('latin1').includes('Hello Receipt');
    out.noInjectedKick = !printed.includes(KICK);
    out.printedOnce = printed.toString('latin1').split('Hello Receipt').length === 2;
    chunks.length = 0;
    await L.sleep(600);
    out.kick = await c.eval(`window.ribdigiDesktop.drawerKick()`);
    await L.sleep(300);
    out.kickBytes = got().equals(KICK);
    chunks.length = 0;
    out.junkRefused = (await c.eval(`window.ribdigiDesktop.printLocal('', 'x', false)`)).ok === false;

    // Pair with the real backend and print an online sale through the app's own agent
    const agent = (await api('POST', '/printers/agents/pairing-codes', { label: 'E2E till ' + Date.now() }, token)).body.data;
    const created = await api('POST', '/printers', { name: 'E2E receipt printer ' + Date.now(), connection_type: 'print_agent', agent_id: agent.id, host: '127.0.0.1', port, purposes: ['customer_receipt'], paper: '80mm' }, token);
    out.printerCreated = created.status;
    out.pairBad = (await h.eval(`window.ribdigiHardware.pair('WRONG-CODE-1', 'x')`)).ok === false;
    out.paired = (await h.eval(`window.ribdigiHardware.pair(${JSON.stringify(agent.pairing_code)}, 'E2E till')`)).ok === true;
    await c.eval(`document.body.focus()`);
    await L.sleep(4000);
    await c.eval(click('Add E2E Plantain Chips'));
    await L.sleep(600);
    await c.eval(click('Cash'));
    await L.sleep(600);
    await c.eval(click('Charge'));
    await L.waitFor(c, `${text}.includes('Sale complete') || ${text}.includes('Paid') || ${text}.includes('New sale')`, 'sale done', 30000);
    const end = Date.now() + 40000;
    while (Date.now() < end && !got().toString('latin1').includes('E2E Plantain Chips')) await L.sleep(500);
    out.agentPrinted = got().toString('latin1').includes('E2E Plantain Chips');
    let jobStatus = null;
    for (let i = 0; i < 20 && jobStatus !== 'printed'; i++) {
      const jobs = (await api('GET', '/printers/jobs', null, token)).body.data || [];
      const mine = jobs.find((j) => j.printer_id === created.body.data.id);
      jobStatus = mine && mine.status;
      if (jobStatus !== 'printed') await L.sleep(500);
    }
    out.serverJobStatus = jobStatus;
    const st = await h.eval(`window.ribdigiHardware.get().then((s) => s.agent)`);
    out.agentCounts = { paired: st.paired, printed: st.printed, failed: st.failed };
    out.unpaired = (await h.eval(`window.ribdigiHardware.unpair()`)).ok === true;

    const ok = out.installedPrinters && out.refusedFile && out.saved && out.testSlip && out.slipBytes && out.testDrawer && out.drawerBytes &&
      out.pageHasNoSettingsBridge && out.pageStatus.printerChosen === true && out.print1.ok && out.print2.duplicate === true &&
      out.printedText && out.noInjectedKick && out.printedOnce && out.kick.ok && out.kickBytes && out.junkRefused &&
      out.pairBad && out.paired && out.agentPrinted && out.serverJobStatus === 'printed' && out.agentCounts.printed >= 1 && out.agentCounts.failed === 0 && out.unpaired;
    console.log(JSON.stringify(out));
    console.log(ok ? 'E2E HARDWARE PASS' : 'E2E HARDWARE FAIL');
    process.exitCode = ok ? 0 : 1;
  } catch (e) {
    console.error('E2E HARDWARE FAIL:', e.message.slice(0, 500), JSON.stringify(out));
    process.exitCode = 1;
  } finally {
    try { c && c.close(); } catch { /* ignore */ }
    try { h && h.close(); } catch { /* ignore */ }
    try { child && child.kill(); } catch { /* ignore */ }
    printer.close();
    await L.sleep(1000);
    fs.rmSync(profile, { recursive: true, force: true });
  }
})();
