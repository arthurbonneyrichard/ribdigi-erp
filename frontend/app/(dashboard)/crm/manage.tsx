'use client';

import { useState } from 'react';
import EmptyState from '../../../components/EmptyState';
import { Metric, Tag } from '../../../components/PlatformUi';
import { api, apiRoot } from '../../../lib/api';
import { CRM, LEAD_STAGES, post, when, words } from '../../../lib/crm';
import { useAction, useLoad, type Say } from '../platform/field-marketing/shared';

type Counts = {
  conversations?: { open: number; pending: number; unread_messages: number; unassigned: number };
  tickets?: { open: number; mine: number; unassigned: number; overdue: number; urgent: number };
  leads?: Record<string, number>;
  contacts?: number;
};

export function Overview({ say, go }: { say: Say; go: (next: Record<string, string>) => void }) {
  const { data } = useLoad<Counts>(`${CRM}/overview`, say);
  if (!data) return <p className="muted">Loading…</p>;
  const link = (tab: string) => `/crm?tab=${tab}`;
  return (
    <>
      <div className="plat-metrics hcrm-metrics">
        {data.conversations ? (
          <>
            <Metric label="Unread messages" value={data.conversations.unread_messages} href={`${link('inbox')}&view=unread`} />
            <Metric label="Open conversations" value={data.conversations.open} note={`${data.conversations.pending} pending`} href={link('inbox')} />
            <Metric label="Unassigned conversations" value={data.conversations.unassigned} href={`${link('inbox')}&view=unassigned`} />
          </>
        ) : null}
        {data.tickets ? (
          <>
            <Metric label="Open tickets" value={data.tickets.open} note={`${data.tickets.mine} assigned to you`} href={link('tickets')} />
            <Metric label="Overdue tickets" value={data.tickets.overdue} tone={data.tickets.overdue ? 'bad' : undefined} href={`${link('tickets')}&view=overdue`} />
            <Metric label="Critical tickets" value={data.tickets.urgent} href={`${link('tickets')}&view=critical`} />
          </>
        ) : null}
        {data.contacts !== undefined ? <Metric label="Customers" value={data.contacts} href={link('contacts')} /> : null}
      </div>
      {data.leads ? (
        <section>
          <h4>Sales pipeline</h4>
          {Object.keys(data.leads).length ? (
            <ul className="hcrm-pipeline">
              {LEAD_STAGES.filter(([k]) => data.leads![k]).map(([k, label]) => (
                <li key={k}><button type="button" onClick={() => go({ tab: 'leads' })}>{label} <strong>{data.leads![k]}</strong></button></li>
              ))}
            </ul>
          ) : <p className="muted">No leads yet.</p>}
        </section>
      ) : null}
    </>
  );
}

type Member = { id: string; full_name: string; email: string; username: string; role: string; role_label: string; is_active: boolean };
const ROLES: [string, string][] = [
  ['crm_support', 'Customer Support Agent'],
  ['crm_engineer', 'Technical Support Engineer'],
  ['crm_sales', 'Sales Representative'],
  ['crm_supervisor', 'Support Supervisor'],
  ['crm_manager', 'CRM Manager'],
  ['crm_marketing', 'Marketing Manager'],
];

export function Team({ say, onChange }: { say: Say; onChange: () => Promise<void> }) {
  const team = useLoad<Member[]>(`${CRM}/team`, say);
  const empty = { full_name: '', email: '', username: '', password: '', role: 'crm_support' };
  const [form, setForm] = useState(empty);
  const [reset, setReset] = useState({ id: '', password: '' });
  const { busy, run } = useAction(say);
  const reload = async () => { await Promise.all([team.reload(), onChange()]); };
  const change = async (id: string, body: unknown, message: string) => {
    if (await run(() => api(`${CRM}/team/${id}`, post(body, 'PATCH')), message)) await reload();
  };
  const input = (label: string, key: keyof typeof empty, type = 'text') => (
    <label>{label}<input type={type} required value={form[key]} autoComplete={type === 'password' ? 'new-password' : 'off'} onChange={(e) => setForm((f) => ({ ...f, [key]: e.target.value }))} /></label>
  );

  return (
    <>
      <p className="muted">These accounts see only the CRM. They sign in on the User tab with their username. Software owner and platform staff are managed under Staff.</p>
      {!team.data ? <p className="muted">Loading…</p> : null}
      {team.data && !team.data.length ? <EmptyState title="No CRM staff yet" /> : null}
      {team.data?.length ? (
        <div className="plat-table-wrap">
          <table className="table">
            <thead><tr><th>Name</th><th>Username</th><th>Role</th><th>Status</th><th /></tr></thead>
            <tbody>
              {team.data.map((m) => (
                <tr key={m.id}>
                  <td>{m.full_name}<br /><small className="muted">{m.email}</small></td>
                  <td>{m.username}</td>
                  <td>
                    <select value={m.role} disabled={busy} aria-label={`Role for ${m.full_name}`} onChange={(e) => void change(m.id, { role: e.target.value }, 'Role changed.')}>
                      {ROLES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
                    </select>
                  </td>
                  <td>{m.is_active ? <Tag tone="ok">Active</Tag> : <Tag tone="bad">Off</Tag>}</td>
                  <td className="hcrm-actions">
                    <button type="button" disabled={busy} className={m.is_active ? 'btn-danger' : 'btn-ok'} onClick={() => {
                      if (m.is_active && !window.confirm(`Switch off ${m.full_name}? They are signed out and their work becomes unassigned.`)) return;
                      void change(m.id, { is_active: !m.is_active }, m.is_active ? 'Account switched off.' : 'Account switched on.');
                    }}>{m.is_active ? 'Switch off' : 'Switch on'}</button>
                    {reset.id === m.id ? (
                      <span className="hcrm-inline">
                        <input type="password" autoFocus autoComplete="new-password" value={reset.password} aria-label={`New password for ${m.full_name}`} placeholder="New password" onChange={(e) => setReset({ id: m.id, password: e.target.value })} />
                        <button type="button" className="btn-ok" disabled={busy || !reset.password} onClick={async () => {
                          if (await run(() => api(`${CRM}/team/${m.id}`, post({ password: reset.password }, 'PATCH')), 'Password changed.')) setReset({ id: '', password: '' });
                        }}>Save</button>
                        <button type="button" onClick={() => setReset({ id: '', password: '' })}>Cancel</button>
                      </span>
                    ) : (
                      <button type="button" disabled={busy} onClick={() => setReset({ id: m.id, password: '' })}>New password</button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}
      <form className="card hcrm-form" onSubmit={async (e) => {
        e.preventDefault();
        if (await run(() => api(`${CRM}/team`, post(form)), 'Account created. Give them the password yourself.')) {
          setForm(empty);
          await reload();
        }
      }}>
        <h4>Add a team member</h4>
        {input('Full name', 'full_name')}
        {input('Email', 'email', 'email')}
        {input('Username', 'username')}
        {input('First password', 'password', 'password')}
        <label>Role<select value={form.role} onChange={(e) => setForm((f) => ({ ...f, role: e.target.value }))}>{ROLES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></label>
        <button type="submit" className="btn-primary" disabled={busy}>Create account</button>
      </form>
    </>
  );
}

type NumberRow = {
  id: string; label: string; waba_id: string; phone_number_id: string; display_phone: string | null; verified_name: string | null;
  quality_rating: string | null; token_hint: string | null; token_saved: boolean; is_primary: boolean; status: string;
  last_error: string | null; last_checked_at: string | null; last_webhook_at: string | null;
};
type Setup = { numbers: NumberRow[]; webhook_path: string; app_secret_set: boolean; verify_token_set: boolean; failed_events: number };

export function WhatsappSettings({ say }: { say: Say }) {
  const setup = useLoad<Setup>(`${CRM}/whatsapp`, say);
  const empty = { label: 'Main number', waba_id: '', phone_number_id: '', access_token: '' };
  const [form, setForm] = useState(empty);
  const { busy, run } = useAction(say);
  const act = async (id: string, action: string, message: string) => {
    if (await run(() => api(`${CRM}/whatsapp/numbers/${id}/${action}`, { method: 'POST' }), message)) await setup.reload();
  };
  const data = setup.data;
  if (!data) return <p className="muted">Loading…</p>;
  const root = apiRoot();
  const webhook = typeof window === 'undefined' ? data.webhook_path : new URL(`${root.replace(/\/api\/v1\/?$/, '')}${data.webhook_path}`, window.location.origin).toString();
  const input = (label: string, key: keyof typeof empty, type = 'text') => (
    <label>{label}<input type={type} required value={form[key]} autoComplete="off" onChange={(e) => setForm((f) => ({ ...f, [key]: e.target.value }))} /></label>
  );

  return (
    <>
      <div className="card hcrm-form hcrm-settings">
        <h4>Webhook for Meta</h4>
        <p>Callback URL: <code>{webhook}</code></p>
        <p>App secret on the server: {data.app_secret_set ? <Tag tone="ok">Set</Tag> : <Tag tone="bad">Missing WHATSAPP_APP_SECRET</Tag>}</p>
        <p>Verify token: {data.verify_token_set ? <Tag tone="ok">Set</Tag> : <Tag tone="bad">Missing WHATSAPP_VERIFY_TOKEN</Tag>}</p>
        <p className="muted">Subscribe the app to the “messages” and “message_template_status_update” fields. {data.failed_events ? `${data.failed_events} received event(s) failed and are being retried.` : ''}</p>
      </div>
      {!data.numbers.length ? <EmptyState title="No WhatsApp number connected yet" /> : null}
      {data.numbers.map((n) => (
        <div key={n.id} className="card hcrm-form hcrm-settings">
          <h4>{n.label} {n.is_primary ? <Tag tone="info">Primary</Tag> : null} <Tag tone={n.status === 'connected' ? 'ok' : 'bad'}>{words(n.status)}</Tag></h4>
          <p>{n.verified_name} · {n.display_phone}</p>
          <p className="muted">Phone Number ID {n.phone_number_id} · Business Account ID {n.waba_id}</p>
          <p className="muted">
            Token {n.token_saved ? `saved (${n.token_hint})` : 'removed'} · Last checked {when(n.last_checked_at)} · Last event from Meta {when(n.last_webhook_at)}
            {n.quality_rating ? ` · Quality ${n.quality_rating}` : ''}
          </p>
          {n.last_error ? <p className="erp-banner err">{n.last_error}</p> : null}
          <div className="hcrm-actions">
            {n.token_saved ? <button type="button" disabled={busy} onClick={() => void act(n.id, 'check', 'Checked with Meta.')}>Check connection</button> : null}
            {n.token_saved && !n.is_primary ? <button type="button" disabled={busy} onClick={() => void act(n.id, 'primary', 'Primary number set.')}>Make primary</button> : null}
            {n.token_saved ? (
              <button type="button" className="btn-danger" disabled={busy} onClick={() => { if (window.confirm('Disconnect this number? The saved token is deleted and replies stop.')) void act(n.id, 'disconnect', 'Disconnected.'); }}>Disconnect</button>
            ) : null}
          </div>
        </div>
      ))}
      <form className="card hcrm-form" onSubmit={async (e) => {
        e.preventDefault();
        if (await run(() => api(`${CRM}/whatsapp/numbers`, post(form)), 'WhatsApp number connected.')) {
          setForm(empty);
          await setup.reload();
        }
      }}>
        <h4>Connect or reconnect a Ribdigi House number</h4>
        <p className="muted">Use the permanent system-user token from Meta Business settings. It is stored encrypted and never shown again.</p>
        {input('Label', 'label')}
        {input('WhatsApp Business Account ID', 'waba_id')}
        {input('Phone Number ID', 'phone_number_id')}
        {input('Access token', 'access_token', 'password')}
        <button type="submit" className="btn-primary" disabled={busy}>Connect</button>
      </form>
    </>
  );
}
