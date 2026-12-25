'use client';

import { useCallback, useEffect, useState, type FormEvent } from 'react';
import PageSkeleton from '../../../../components/PageSkeleton';
import { Metric, Tabs, Tag } from '../../../../components/PlatformUi';
import { api, apiFetch } from '../../../../lib/api';
import { getMe } from '../../../../lib/meCache';
import './security.css';

const PLATFORM_ROLES = ['super_admin', 'platform_owner', 'platform_admin', 'platform_support', 'platform_finance'];
const ACT_ROLES = ['super_admin', 'platform_owner', 'platform_admin'];
const REFRESH_MS = 20_000;

type Ev = {
  id: string; at: string; category: string; severity: string; reason: string; response?: string | null;
  ip?: string | null; endpoint?: string | null; user_id?: string | null; status: string;
};
type Alert = { id: string; severity: string; subject: string; status: string; attempts: number; channels: string[]; suppressed: number; at: string; last_error?: string | null };
type Block = { id: string; ip: string; reason: string; source: string; expires_at?: string | null; created_at: string };
type Overview = { status: string; events_by_severity: Record<string, number>; open_serious: number; top_ips: { ip: string; events: number }[]; alerts: Record<string, number> };

const SEV_TONE: Record<string, 'ok' | 'info' | 'warn' | 'bad'> = { low: 'info', medium: 'warn', high: 'bad', critical: 'bad' };
const STATUS_WORD: Record<string, string> = {
  normal: 'No serious threats', attention: 'Serious events need a look', critical: 'Critical event in the last day',
};
const words = (s?: string | null) => String(s || '').replace(/_/g, ' ').replace(/^./, (c) => c.toUpperCase());
const when = (v?: string | null) => (v ? new Date(v.endsWith('Z') ? v : `${v}Z`).toLocaleString() : '—');

export default function SecurityOperationsCentre() {
  const [allowed, setAllowed] = useState<boolean | null>(null);
  const [canAct, setCanAct] = useState(false);
  const [tab, setTab] = useState('incidents');
  const [overview, setOverview] = useState<Overview | null>(null);
  const [events, setEvents] = useState<Ev[]>([]);
  const [alerts, setAlerts] = useState<Alert[]>([]);
  const [blocks, setBlocks] = useState<Block[]>([]);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [chain, setChain] = useState<string>('');
  const [stepToken, setStepToken] = useState('');
  const [stepUntil, setStepUntil] = useState(0);
  const [pending, setPending] = useState<null | { label: string; run: (token: string) => Promise<void> }>(null);
  const [pw, setPw] = useState('');
  const [code, setCode] = useState('');
  const [blockIp, setBlockIp] = useState('');
  const [blockWhy, setBlockWhy] = useState('');
  const [blockHours, setBlockHours] = useState('24');
  const [filter, setFilter] = useState('');
  const [cfg, setCfg] = useState<any>(null);

  const load = useCallback(async () => {
    try {
      const [o, e, a, b, s] = await Promise.all([
        api('/platform/security/overview', { errorDialog: false }),
        api(`/platform/security/events?limit=200${filter ? `&severity=${filter}` : ''}`, { errorDialog: false }),
        api('/platform/security/alerts?limit=100', { errorDialog: false }),
        api('/platform/security/blocks', { errorDialog: false }),
        api('/platform/security/settings', { errorDialog: false }),
      ]);
      setOverview(o.data); setEvents(e.data || []); setAlerts(a.data || []); setBlocks(b.data || []);
      setCfg((prev: any) => prev || s.data);
      setError('');
    } catch (err: any) {
      setError(err.message || 'Could not load security data');
    }
  }, [filter]);

  useEffect(() => {
    getMe().then((me: any) => {
      const role = String(me?.data?.role || '');
      setAllowed(PLATFORM_ROLES.includes(role));
      setCanAct(ACT_ROLES.includes(role));
    }).catch(() => setAllowed(false));
  }, []);
  useEffect(() => {
    if (!allowed) return;
    load();
    const t = setInterval(load, REFRESH_MS);
    return () => clearInterval(t);
  }, [allowed, load]);

  /** Runs a critical action, asking for the password again when the 5 minute confirmation has lapsed. */
  function critical(label: string, run: (token: string) => Promise<void>) {
    setNotice(''); setError('');
    if (stepToken && Date.now() < stepUntil) {
      run(stepToken).catch((e: any) => setError(e.message || 'Action failed'));
    } else {
      setPending({ label, run });
    }
  }
  async function confirmStep(e: FormEvent) {
    e.preventDefault();
    if (!pending) return;
    try {
      const r = await api('/auth/step-up', { method: 'POST', body: JSON.stringify({ password: pw, code: code.trim() || null }), errorDialog: false });
      const token = r.data.step_up_token as string;
      setStepToken(token); setStepUntil(Date.now() + (r.data.expires_in - 15) * 1000);
      const job = pending;
      setPending(null); setPw(''); setCode('');
      await job.run(token);
    } catch (err: any) {
      setError(err.message || 'Confirmation failed');
    }
  }
  async function emailCode() {
    try {
      const r = await api('/auth/step-up/email-code', { method: 'POST', errorDialog: false });
      setNotice(r.message || 'Code sent');
    } catch (err: any) { setError(err.message || 'Could not send a code'); }
  }
  const act = (token: string, path: string, body?: unknown) =>
    api(path, { method: 'POST', body: body ? JSON.stringify(body) : undefined, headers: { 'X-Step-Up': token }, errorDialog: false });

  const exportCsv = () => critical('Download the security event log', async (t) => {
    const r = await apiFetch('/platform/security/events/export?hours=168', { headers: { 'X-Step-Up': t }, errorDialog: false });
    if (!r.ok) throw new Error('Could not export the log');
    const url = URL.createObjectURL(await r.blob());
    const a = document.createElement('a');
    a.href = url; a.download = 'security-events.csv'; a.click();
    URL.revokeObjectURL(url);
    setNotice('Last 7 days of events downloaded');
  });

  async function verifyChain() {
    try { const r = await api('/platform/security/verify', { method: 'POST', errorDialog: false });
      setChain(r.data.ok ? `Log intact (${r.data.checked} records checked)` : `LOG TAMPERED near record ${r.data.broken_at}`);
    } catch (err: any) { setError(err.message); }
  }
  const submitBlock = (ev: FormEvent) => {
    ev.preventDefault();
    const body = { ip: blockIp.trim(), reason: blockWhy.trim(), hours: blockHours === 'forever' ? null : Number(blockHours) };
    critical('Block this address', async (t) => {
      await act(t, '/platform/security/blocks', body);
      setBlockIp(''); setBlockWhy(''); setNotice('Address blocked'); load();
    });
  };

  if (allowed === null) return <PageSkeleton />;
  if (!allowed) return <div className="plat"><p>Platform staff only.</p></div>;

  const sev = overview?.events_by_severity || {};
  const honeypot = events.filter((e) => e.category === 'honeypot');
  const logins = events.filter((e) => ['brute_force', 'account_locked', 'new_device', 'new_network'].includes(e.category));
  const tone = overview?.status === 'critical' ? 'bad' : overview?.status === 'attention' ? 'warn' : 'ok';

  return (
    <div className="plat">
      <h1>Ribdigi Security Operations Centre</h1>
      <p aria-live="polite"><Tag tone={tone as any}>{STATUS_WORD[overview?.status || 'normal']}</Tag>{' '}
        <span style={{ opacity: 0.7 }}>Refreshes every 20 seconds</span></p>
      {error && <div className="alert-error" role="alert">{error}</div>}
      {notice && <div className="alert-ok" role="status">{notice}</div>}

      <div className="plat-metrics">
        <Metric label="Critical (24h)" value={sev.critical || 0} tone={sev.critical ? 'bad' : undefined} />
        <Metric label="High (24h)" value={sev.high || 0} tone={sev.high ? 'bad' : undefined} />
        <Metric label="Medium (24h)" value={sev.medium || 0} />
        <Metric label="Open serious" value={overview?.open_serious || 0} />
        <Metric label="Blocked addresses" value={blocks.length} />
        <Metric label="Alerts waiting" value={overview?.alerts?.pending || 0} note={`${overview?.alerts?.failed || 0} failed`} />
      </div>

      <Tabs label="Security sections" active={tab} onChange={setTab} tabs={[
        { key: 'incidents', label: 'Incidents', count: events.length },
        { key: 'blocks', label: 'Blocked IPs', count: blocks.length },
        { key: 'logins', label: 'Sign-in threats', count: logins.length },
        { key: 'honeypot', label: 'Honeypot', count: honeypot.length },
        { key: 'alerts', label: 'Alert delivery', count: alerts.length, alert: alerts.some((a) => a.status === 'failed') },
        { key: 'sources', label: 'Top sources' },
        { key: 'settings', label: 'Alert channels' },
      ]} />

      {tab === 'incidents' && (<>
        <label>Severity{' '}
          <select aria-label="Filter by severity" value={filter} onChange={(e) => setFilter(e.target.value)}>
            <option value="">All</option><option value="critical">Critical</option><option value="high">High</option>
            <option value="medium">Medium</option><option value="low">Low</option>
          </select></label>{' '}
        <button className="btn" onClick={verifyChain}>Check log integrity</button>{' '}
        {canAct && <button className="btn" aria-label="Download security events as CSV" onClick={exportCsv}>Download events (CSV)</button>} {chain && <strong>{chain}</strong>}
        <EventTable rows={events} canAct={canAct} onBlock={(ip) => { setBlockIp(ip); setTab('blocks'); }} />
      </>)}

      {tab === 'blocks' && (<>
        {canAct ? (
          <form onSubmit={submitBlock} className="plat-form" aria-label="Block an address">
            <input aria-label="IP address to block" placeholder="IP address" value={blockIp} onChange={(e) => setBlockIp(e.target.value)} required />
            <input aria-label="Reason for blocking" placeholder="Reason" value={blockWhy} onChange={(e) => setBlockWhy(e.target.value)} required minLength={3} />
            <select aria-label="How long" value={blockHours} onChange={(e) => setBlockHours(e.target.value)}>
              <option value="1">1 hour</option><option value="24">24 hours</option><option value="168">7 days</option><option value="forever">Until I lift it</option>
            </select>
            <button className="btn btn-danger" type="submit">Block address</button>
          </form>
        ) : <p>Only the owner or a platform admin can block addresses.</p>}
        <table className="plat-table"><thead><tr><th>Address</th><th>Reason</th><th>By</th><th>Since</th><th>Ends</th><th /></tr></thead>
          <tbody>
            {blocks.map((b) => (
              <tr key={b.id}><td>{b.ip}</td><td>{b.reason}</td><td>{b.source === 'auto' ? 'Automatic' : 'Staff'}</td>
                <td>{when(b.created_at)}</td><td>{b.expires_at ? when(b.expires_at) : 'Until lifted'}</td>
                <td>{canAct && <button className="btn btn-ok" aria-label={`Unblock ${b.ip}`}
                  onClick={() => critical('Unblock this address', async (t) => { await act(t, `/platform/security/blocks/${b.id}/lift`); setNotice('Address unblocked'); load(); })}>Unblock</button>}</td></tr>
            ))}
            {!blocks.length && <tr><td colSpan={6}>No addresses are blocked.</td></tr>}
          </tbody></table>
      </>)}

      {tab === 'logins' && <EventTable rows={logins} canAct={canAct} onBlock={(ip) => { setBlockIp(ip); setTab('blocks'); }}
        extra={(e) => e.user_id && canAct ? (
          <><button className="btn" onClick={() => critical('End all sessions of this account', async (t) => { const r = await act(t, `/platform/security/users/${e.user_id}/revoke-sessions`); setNotice(`${r.data.revoked} sessions ended`); })}>End sessions</button>{' '}
          <button className="btn btn-danger" onClick={() => critical('Suspend this account', async (t) => { await act(t, `/platform/security/users/${e.user_id}/suspend`); setNotice('Account suspended'); load(); })}>Suspend account</button></>
        ) : null} />}

      {tab === 'honeypot' && (<><p>Decoy paths nobody legitimate uses. Every visit is blocked and recorded.</p>
        <EventTable rows={honeypot} canAct={canAct} onBlock={(ip) => { setBlockIp(ip); setTab('blocks'); }} /></>)}

      {tab === 'alerts' && (<>
        {canAct && <button className="btn" onClick={() => critical('Send a test alert', async (t) => { const r = await act(t, '/platform/security/test-alert'); setNotice(`Test alert: ${r.data.sent} sent, ${r.data.retry} retrying`); load(); })}>Send a test alert</button>}
        <table className="plat-table"><thead><tr><th>When</th><th>Alert</th><th>Status</th><th>Channels</th><th>Tries</th><th>Repeats held back</th></tr></thead>
          <tbody>{alerts.map((a) => (
            <tr key={a.id}><td>{when(a.at)}</td><td>{a.subject}</td>
              <td><Tag tone={a.status === 'sent' ? 'ok' : a.status === 'failed' ? 'bad' : 'warn'}>{words(a.status)}</Tag>{a.last_error ? ` ${a.last_error}` : ''}</td>
              <td>{(a.channels || []).join(', ') || '—'}</td><td>{a.attempts}</td><td>{a.suppressed}</td></tr>))}
            {!alerts.length && <tr><td colSpan={6}>No alerts yet.</td></tr>}</tbody></table>
      </>)}

      {tab === 'sources' && (
        <table className="plat-table"><thead><tr><th>Address</th><th>Events (24h)</th><th /></tr></thead>
          <tbody>{(overview?.top_ips || []).map((r) => (
            <tr key={r.ip}><td>{r.ip}</td><td>{r.events}</td>
              <td>{canAct && <button className="btn btn-danger" onClick={() => { setBlockIp(r.ip); setTab('blocks'); }}>Block…</button>}</td></tr>))}
            {!overview?.top_ips?.length && <tr><td colSpan={3}>Nothing in the last day.</td></tr>}</tbody></table>
      )}
      {tab === 'settings' && cfg && (
        <form className="plat-form" aria-label="Alert channels" onSubmit={(ev) => {
          ev.preventDefault();
          const lines = (s: string) => s.split(/[\n,]+/).map((x) => x.trim()).filter(Boolean);
          const body = {
            email_enabled: cfg.email_enabled,
            whatsapp: { enabled: cfg.whatsapp.enabled, min_severity: cfg.whatsapp.min_severity, to: Array.isArray(cfg.whatsapp.to) ? cfg.whatsapp.to : lines(cfg.whatsapp.to) },
            sms: { enabled: cfg.sms.enabled, min_severity: cfg.sms.min_severity, to: Array.isArray(cfg.sms.to) ? cfg.sms.to : lines(cfg.sms.to) },
          };
          critical('Save alert channels', async (t) => {
            const r = await api('/platform/security/settings', { method: 'PUT', body: JSON.stringify(body), headers: { 'X-Step-Up': t }, errorDialog: false });
            setCfg(r.data); setNotice('Alert channels saved');
          });
        }}>
          <label><input type="checkbox" checked={cfg.email_enabled} onChange={(e) => setCfg({ ...cfg, email_enabled: e.target.checked })} /> Email to platform staff</label>
          {(['whatsapp', 'sms'] as const).map((ch) => (
            <fieldset key={ch}>
              <legend>{ch === 'whatsapp' ? 'WhatsApp' : 'SMS'} {cfg[`${ch}_ready`] ? '' : '(not set up on the server yet)'}</legend>
              <label><input type="checkbox" checked={cfg[ch].enabled} onChange={(e) => setCfg({ ...cfg, [ch]: { ...cfg[ch], enabled: e.target.checked } })} /> Send</label>{' '}
              <label>From level{' '}
                <select aria-label={`${ch} minimum level`} value={cfg[ch].min_severity} onChange={(e) => setCfg({ ...cfg, [ch]: { ...cfg[ch], min_severity: e.target.value } })}>
                  <option value="low">Low</option><option value="medium">Medium</option><option value="high">High</option><option value="critical">Critical only</option>
                </select></label>
              <textarea aria-label={`${ch} phone numbers`} rows={2} placeholder="+233241234567 (one per line)"
                value={Array.isArray(cfg[ch].to) ? cfg[ch].to.join('\n') : cfg[ch].to}
                onChange={(e) => setCfg({ ...cfg, [ch]: { ...cfg[ch], to: e.target.value } })} />
            </fieldset>
          ))}
          <button className="btn btn-primary" type="submit">Save</button>
          <p style={{ opacity: 0.7 }}>Phone numbers need the country code. Keys and tokens are kept on the server, never here.</p>
        </form>
      )}
      <p style={{ opacity: 0.7, marginTop: 16 }}>Location is not shown: an address does not prove who someone is or where they are.</p>

      {pending && (
        <div role="dialog" aria-modal="true" aria-label="Confirm it is you" className="plat-modal" data-dialog-close>
          <form onSubmit={confirmStep} className="plat-card">
            <h2>Confirm it is you</h2>
            <p>To {pending.label.toLowerCase()}, enter your password again.</p>
            <input type="password" aria-label="Your password" autoComplete="current-password" value={pw} onChange={(e) => setPw(e.target.value)} required autoFocus />
            <input aria-label="Authenticator or emailed code" inputMode="numeric" placeholder="Code (if you use an authenticator or passkey)" value={code} onChange={(e) => setCode(e.target.value)} />
            <p><button type="button" className="btn" onClick={emailCode}>Email me a code</button></p>
            <button className="btn btn-primary" type="submit">Confirm</button>{' '}
            <button className="btn" type="button" onClick={() => { setPending(null); setPw(''); setCode(''); }}>Cancel</button>
          </form>
        </div>
      )}
    </div>
  );
}

function EventTable({ rows, canAct, onBlock, extra }: {
  rows: Ev[]; canAct: boolean; onBlock: (ip: string) => void; extra?: (e: Ev) => React.ReactNode;
}) {
  return (
    <table className="plat-table">
      <thead><tr><th>When</th><th>Severity</th><th>What</th><th>Address</th><th>Where</th><th>Response</th><th /></tr></thead>
      <tbody>
        {rows.map((e) => (
          <tr key={e.id}>
            <td>{when(e.at)}</td><td><Tag tone={SEV_TONE[e.severity] || 'none'}>{words(e.severity)}</Tag></td>
            <td><strong>{words(e.category)}</strong><br />{e.reason}</td>
            <td>{e.ip || '—'}</td><td>{e.endpoint || '—'}</td><td>{e.response || '—'}</td>
            <td>{extra?.(e)}{canAct && e.ip && <button className="btn" aria-label={`Block ${e.ip}`} onClick={() => onBlock(e.ip!)}>Block…</button>}</td>
          </tr>))}
        {!rows.length && <tr><td colSpan={7}>Nothing to show.</td></tr>}
      </tbody>
    </table>
  );
}
