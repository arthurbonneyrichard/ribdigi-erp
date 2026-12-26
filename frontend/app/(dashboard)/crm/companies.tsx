'use client';

/** Helping a company that uses the ERP: support facts, and approved, time-limited sign-in help. */

import { useState } from 'react';
import EmptyState from '../../../components/EmptyState';
import { Tag } from '../../../components/PlatformUi';
import { api } from '../../../lib/api';
import { CRM, TICKET_STATUS_WORDS, post, when, words } from '../../../lib/crm';
import { useAction, useLoad, type Say } from '../platform/field-marketing/shared';

type Found = { id: string; reference: string; company_name: string; industry: string; status: string };
type Facts = Found & {
  package: string | null; trial_ends_at: string | null; subscription_ends_at: string | null; support_contact: string | null; phone: string | null; email: string | null;
  administrators: { name: string; email: string; phone: string | null; active: boolean; locked: boolean }[];
  active_users: number; active_stores: number; software_version: string;
  tickets: { id: string; reference: string; subject: string; status: string; created_at: string }[];
};
type Grant = {
  id: string; company_id: string; company_name: string; requested_by_id: string; requested_by: string | null; decided_by: string | null; reason: string;
  minutes: number; status: string; requested_at: string; starts_at: string | null; expires_at: string | null; ended_at: string | null;
  actions: { action: string; target: string | null; at: string }[];
};
type Props = { say: Say; caps: string[]; userId: string; userRole: string };

const TONES: Record<string, 'ok' | 'warn' | 'bad' | 'none'> = { active: 'ok', pending: 'warn', rejected: 'bad' };

export function Companies({ say, caps, userId, userRole }: Props) {
  const [typed, setTyped] = useState('');
  const [q, setQ] = useState('');
  const [company, setCompany] = useState('');
  const found = useLoad<Found[]>(q.length >= 2 ? `${CRM}/companies?q=${encodeURIComponent(q)}` : null, say);
  const grants = useLoad<Grant[]>(`${CRM}/support-access`, say);

  return (
    <>
      <form className="hcrm-toolbar" onSubmit={(e) => { e.preventDefault(); setCompany(''); setQ(typed.trim()); }}>
        <input value={typed} onChange={(e) => setTyped(e.target.value)} placeholder="Business name, reference, email or phone" aria-label="Find a company" maxLength={80} />
        <button type="submit" className="btn-primary" disabled={typed.trim().length < 2}>Find company</button>
      </form>
      {q && found.data && !company ? (
        found.data.length ? (
          <div className="plat-table-wrap">
            <table className="table">
              <thead><tr><th>Business</th><th>Reference</th><th>Industry</th><th>Status</th></tr></thead>
              <tbody>
                {found.data.map((c) => (
                  <tr key={c.id}><td><button type="button" onClick={() => setCompany(c.id)}>{c.company_name}</button></td><td>{c.reference}</td><td>{words(c.industry)}</td><td>{words(c.status)}</td></tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : <EmptyState title="No company matches that" />
      ) : null}
      {company ? <Company key={company} id={company} say={say} caps={caps} onRequested={grants.reload} /> : null}
      <h3>Support access</h3>
      {!grants.data ? <p className="muted">Loading…</p> : !grants.data.length ? <p className="muted">No requests yet.</p> : (
        <ul className="hcrm-mini">
          {grants.data.map((g) => <Access key={g.id} grant={g} say={say} caps={caps} userId={userId} userRole={userRole} reload={grants.reload} />)}
        </ul>
      )}
    </>
  );
}

function Company({ id, say, caps, onRequested }: { id: string; say: Say; caps: string[]; onRequested: () => Promise<void> }) {
  const facts = useLoad<Facts>(`${CRM}/companies/${id}`, say);
  const [reason, setReason] = useState('');
  const [minutes, setMinutes] = useState('60');
  const { busy, run } = useAction(say);
  const c = facts.data;
  if (!c) return <p className="muted">Loading…</p>;
  const date = (v: string | null) => (v ? new Date(v).toLocaleDateString() : '—');
  return (
    <div className="card hcrm-form">
      <h3>{c.company_name} <Tag>{words(c.status)}</Tag></h3>
      <dl>
        <dt>Reference</dt><dd>{c.reference}</dd>
        <dt>Industry and package</dt><dd>{words(c.industry)} · {words(c.package) || '—'}</dd>
        <dt>Trial ends / subscription ends</dt><dd>{date(c.trial_ends_at)} / {date(c.subscription_ends_at)}</dd>
        <dt>Support contact</dt><dd>{[c.support_contact, c.phone, c.email].filter(Boolean).join(' · ') || '—'}</dd>
        <dt>Active users / stores</dt><dd>{c.active_users} / {c.active_stores}</dd>
        <dt>Software version (the same for every company)</dt><dd>{c.software_version || '—'}</dd>
        <dt>Administrators</dt>
        <dd>{c.administrators.map((a) => <div key={a.email}>{a.name} · {a.email}{a.phone ? ` · ${a.phone}` : ''} {a.locked ? <Tag tone="bad">Locked</Tag> : null}{a.active ? null : <Tag>Inactive</Tag>}</div>)}</dd>
        <dt>Recent support tickets</dt>
        <dd>{c.tickets.length ? c.tickets.map((t) => <div key={t.id}>{t.reference} · {t.subject} · {TICKET_STATUS_WORDS[t.status] || words(t.status)} · {when(t.created_at)}</div>) : 'None'}</dd>
      </dl>
      {caps.includes('elevate') ? (
        <form className="hcrm-form" onSubmit={async (e) => {
          e.preventDefault();
          if (await run(() => api(`${CRM}/companies/${id}/support-access`, post({ reason: reason.trim(), minutes: Number(minutes) })), 'Request sent for approval.')) {
            setReason('');
            await onRequested();
          }
        }}>
          <label>Why you need access (kept on record, and the company can read it)<input value={reason} onChange={(e) => setReason(e.target.value)} minLength={10} maxLength={500} required /></label>
          <label>For how long
            <select value={minutes} onChange={(e) => setMinutes(e.target.value)}>
              <option value="15">15 minutes</option><option value="30">30 minutes</option><option value="60">1 hour</option><option value="120">2 hours</option><option value="240">4 hours</option>
            </select>
          </label>
          <button type="submit" className="btn-primary" disabled={busy || reason.trim().length < 10}>Request access</button>
        </form>
      ) : null}
    </div>
  );
}

type Setup = { modules: string[]; timezone: string; currency: string; stores: { name: string; code: string; active: boolean }[]; warehouses: { name: string; active: boolean; linked_to_store: boolean }[] };
type Account = { id: string; name: string; email: string; username: string | null; role: string; active: boolean; email_verified: boolean; two_step: boolean; locked: boolean; failed_attempts: number };

function Access({ grant, say, caps, userId, userRole, reload }: { grant: Grant; say: Say; caps: string[]; userId: string; userRole: string; reload: () => Promise<void> }) {
  const [setup, setSetup] = useState<Setup | null>(null);
  const [users, setUsers] = useState<Account[] | null>(null);
  const [history, setHistory] = useState<{ name: string; events: { action: string; at: string }[] } | null>(null);
  const { busy, run } = useAction(say);
  const mine = grant.requested_by_id === userId;
  const owner = userRole === 'platform_owner' || userRole === 'super_admin';
  const base = `${CRM}/support-access/${grant.id}`;

  async function act(path: string, body: unknown, message: string) {
    if (await run(() => api(`${base}/${path}`, post(body)), message)) await reload();
  }
  async function read<T>(path: string, keep: (data: T) => void) {
    const result = await run(() => api(`${base}/${path}`));
    if (result) { keep(result.data as T); await reload(); }
  }

  return (
    <li>
      <strong>{grant.company_name}</strong> <Tag tone={TONES[grant.status] || 'none'}>{words(grant.status)}</Tag>
      <p>{grant.reason}</p>
      <small>
        {grant.requested_by} · {when(grant.requested_at)} · {grant.minutes} minutes
        {grant.decided_by ? ` · decided by ${grant.decided_by}` : ''}
        {grant.status === 'active' ? ` · until ${when(grant.expires_at)}` : ''}
      </small>
      <div className="hcrm-actions">
        {grant.status === 'pending' && caps.includes('approve_access') && (!mine || owner) ? (
          <>
            <button type="button" className="btn-ok" disabled={busy} onClick={() => void act('decision', { approve: true }, 'Access started. The company has been told.')}>Approve</button>
            <button type="button" className="btn-danger" disabled={busy} onClick={() => void act('decision', { approve: false }, 'Refused.')}>Refuse</button>
          </>
        ) : null}
        {grant.status === 'active' && mine ? (
          <>
            <button type="button" disabled={busy} onClick={() => void read<Setup>('setup', setSetup)}>Look at set-up</button>
            <button type="button" disabled={busy} onClick={() => void read<Account[]>('users', setUsers)}>Look at sign-ins</button>
          </>
        ) : null}
        {(grant.status === 'active' || grant.status === 'pending') && (mine || caps.includes('approve_access')) ? (
          <button type="button" disabled={busy} onClick={() => void act('end', {}, 'Ended.')}>End</button>
        ) : null}
      </div>
      {grant.status === 'active' && setup ? (
        <dl>
          <dt>Modules</dt><dd>{setup.modules.join(', ') || '—'}</dd>
          <dt>Time zone and currency</dt><dd>{setup.timezone} · {setup.currency}</dd>
          <dt>Stores</dt><dd>{setup.stores.map((s) => `${s.name}${s.active ? '' : ' (inactive)'}`).join(', ') || '—'}</dd>
          <dt>Warehouses</dt><dd>{setup.warehouses.map((w) => `${w.name}${w.linked_to_store ? '' : ' (no store)'}`).join(', ') || '—'}</dd>
        </dl>
      ) : null}
      {grant.status === 'active' && users ? (
        <div className="plat-table-wrap">
          <table className="table">
            <thead><tr><th>Name</th><th>Sign-in</th><th>Role</th><th>State</th><th /></tr></thead>
            <tbody>
              {users.map((u) => (
                <tr key={u.id}>
                  <td>{u.name}</td>
                  <td>{u.username || u.email}</td>
                  <td>{u.role.replace(/_/g, ' ')}</td>
                  <td>{u.locked ? <Tag tone="bad">Locked</Tag> : u.active ? 'Active' : 'Inactive'}{u.failed_attempts ? ` · ${u.failed_attempts} wrong tries` : ''}{u.email_verified ? '' : ' · email not confirmed'}</td>
                  <td className="hcrm-actions">
                    <button type="button" disabled={busy} onClick={() => void read<{ action: string; at: string }[]>(`users/${u.id}/sign-ins`, (events) => setHistory({ name: u.name, events }))}>History</button>
                    {u.locked || u.failed_attempts ? (
                      <button type="button" className="btn-ok" disabled={busy} onClick={async () => {
                        if (await run(() => api(`${base}/users/${u.id}/unlock`, post({})), 'Unlocked.')) await read<Account[]>('users', setUsers);
                      }}>Unlock</button>
                    ) : null}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}
      {grant.status === 'active' && history ? (
        <p>{history.name}: {history.events.length ? history.events.map((e) => `${e.action.replace(/_/g, ' ')} (${when(e.at)})`).join(', ') : 'no sign-in problems recorded'}</p>
      ) : null}
      {grant.actions.length ? <small>Done: {grant.actions.map((a) => `${a.action.replace(/_/g, ' ')}${a.target ? ` ${a.target}` : ''} (${when(a.at)})`).join('; ')}</small> : null}
    </li>
  );
}
