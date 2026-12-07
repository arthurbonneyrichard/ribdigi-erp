'use client';

/** Rules: when something happens and it matches, do up to five things. Off until approved. */

import { useState } from 'react';
import EmptyState from '../../../components/EmptyState';
import { Drawer, Tag } from '../../../components/PlatformUi';
import { api } from '../../../lib/api';
import { CATEGORY_WORDS, CRM, LEAD_STAGES, PRIORITY_WORDS, TICKET_STATUS_WORDS, post, when, type Staff } from '../../../lib/crm';
import { useAction, useLoad, type Say } from '../platform/field-marketing/shared';

type Action = Record<string, string | number | string[]> & { type: string };
type Rule = {
  id: string; name: string; trigger: string; conditions: Record<string, string | number | boolean>; actions: Action[]; enabled: boolean;
  created_by: string | null; enabled_by: string | null; runs: Record<string, number>;
};
type Setup = { items: Rule[]; triggers: { code: string; label: string }[]; actions: string[] };
type Run = { id: string; status: string; attempts: number; log: string[]; error: string | null; created_at: string };

const ACTION_WORDS: Record<string, string> = {
  send_template: 'Send a WhatsApp template', assign: 'Assign to a person', create_lead: 'Make a lead', create_ticket: 'Open a support ticket',
  notify: 'Tell the managers', create_followup: 'Plan a follow-up', set_lead_stage: 'Move the lead to a stage', escalate_ticket: 'Escalate the ticket',
};

export function Automation({ say, caps, staff }: { say: Say; caps: string[]; staff: Staff[] }) {
  const setup = useLoad<Setup>(`${CRM}/automations`, say);
  const [editing, setEditing] = useState<Rule | 'new' | null>(null);
  const [history, setHistory] = useState<Rule | null>(null);
  const { busy, run } = useAction(say);
  const data = setup.data;
  if (!data) return <p className="muted">Loading…</p>;
  const label = (code: string) => data.triggers.find((t) => t.code === code)?.label || code;
  return (
    <>
      <div className="hcrm-toolbar">
        <button type="button" className="btn-primary" onClick={() => setEditing('new')}>New rule</button>
        <button type="button" onClick={() => void setup.reload()}>Refresh</button>
      </div>
      <p className="muted">A rule acts only on what happens after it is switched on, once for each event. Rules never react to records other rules made.</p>
      {!data.items.length ? <EmptyState title="No rules yet" /> : (
        <ul className="hcrm-mini">
          {data.items.map((r) => (
            <li key={r.id}>
              <strong>{r.name}</strong> <Tag tone={r.enabled ? 'ok' : 'none'}>{r.enabled ? 'On' : 'Off'}</Tag>
              <p>{label(r.trigger)} → {r.actions.map((a) => ACTION_WORDS[a.type] || a.type).join(', ')}</p>
              <small>
                Written by {r.created_by || '—'}{r.enabled_by ? `, switched on by ${r.enabled_by}` : ''} · done {r.runs.done || 0} · waiting {(r.runs.pending || 0) + (r.runs.running || 0)} · failed {r.runs.failed || 0}
              </small>
              <div className="hcrm-actions">
                {caps.includes('approve') ? (
                  <button type="button" className={r.enabled ? 'btn-danger' : 'btn-ok'} disabled={busy} onClick={async () => {
                    if (await run(() => api(`${CRM}/automations/${r.id}/switch`, post({ enabled: !r.enabled })), r.enabled ? 'Switched off.' : 'Switched on.')) await setup.reload();
                  }}>{r.enabled ? 'Switch off' : 'Switch on'}</button>
                ) : null}
                <button type="button" onClick={() => setEditing(r)}>Change</button>
                <button type="button" onClick={() => setHistory(r)}>Log</button>
              </div>
            </li>
          ))}
        </ul>
      )}
      {editing ? <RuleForm say={say} staff={staff} setup={data} rule={editing === 'new' ? null : editing} close={() => setEditing(null)} done={() => { setEditing(null); void setup.reload(); }} /> : null}
      {history ? <Log rule={history} say={say} close={() => setHistory(null)} /> : null}
    </>
  );
}

function Log({ rule, say, close }: { rule: Rule; say: Say; close: () => void }) {
  const runs = useLoad<Run[]>(`${CRM}/automations/${rule.id}/runs`, say);
  return (
    <Drawer title={`Log: ${rule.name}`} closeLabel="Close log" onClose={close}>
      {!runs.data ? <p className="muted">Loading…</p> : !runs.data.length ? <p className="muted">Nothing has happened yet.</p> : (
        <ul className="hcrm-mini">
          {runs.data.map((r) => (
            <li key={r.id}>
              <Tag tone={r.status === 'done' ? 'ok' : r.status === 'failed' ? 'bad' : 'warn'}>{r.status}</Tag> {when(r.created_at)}
              {r.log.map((line, i) => <p key={i}>{line}</p>)}
              {r.error ? <p className="muted">{r.error}{r.status === 'pending' ? ` (tried ${r.attempts} of 3)` : ''}</p> : null}
            </li>
          ))}
        </ul>
      )}
    </Drawer>
  );
}

function RuleForm({ say, staff, setup, rule, close, done }: { say: Say; staff: Staff[]; setup: Setup; rule: Rule | null; close: () => void; done: () => void }) {
  const [name, setName] = useState(rule?.name || '');
  const [trigger, setTrigger] = useState(rule?.trigger || 'new_message');
  const [conditions, setConditions] = useState<Record<string, string>>(Object.fromEntries(Object.entries(rule?.conditions || {}).map(([k, v]) => [k, String(v)])));
  const [actions, setActions] = useState<Record<string, string>[]>(
    rule?.actions.map((a) => Object.fromEntries(Object.entries(a).map(([k, v]) => [k, Array.isArray(v) ? v.join('\n') : String(v)]))) || [{ type: 'notify' }],
  );
  const categories = useLoad<{ code: string; label: string }[]>(`${CRM}/tickets/categories`, say);
  const { busy, run } = useAction(say);
  const cond = (key: string, value: string) => setConditions((c) => ({ ...c, [key]: value }));
  const change = (index: number, key: string, value: string) => setActions((all) => all.map((a, i) => (i === index ? { ...a, [key]: value } : a)));
  const choose = (label: string, key: string, options: [string, string][]) => (
    <label>{label}
      <select value={conditions[key] || ''} onChange={(e) => cond(key, e.target.value)}>
        <option value="">Any</option>
        {options.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
      </select>
    </label>
  );
  const text = (index: number, label: string, key: string, required = true, max = 200) => (
    <label>{label}<input required={required} maxLength={max} value={actions[index][key] || ''} onChange={(e) => change(index, key, e.target.value)} /></label>
  );

  return (
    <Drawer title={rule ? 'Change rule' : 'New rule'} closeLabel="Close rule" onClose={close} busy={busy}>
      <form className="hcrm-form" onSubmit={async (e) => {
        e.preventDefault();
        const wanted: Record<string, unknown> = {};
        for (const [key, value] of Object.entries(conditions)) {
          if (value === '') continue;
          if (key === 'days' && trigger !== 'customer_inactive' && trigger !== 'renewal_approaching') continue;
          if (key === 'ticket_status' && trigger !== 'ticket_status') continue;
          wanted[key] = key === 'days' ? Number(value) : key === 'consent' ? value === 'true' : value;
        }
        const body = {
          name: name.trim(), trigger, conditions: wanted,
          actions: actions.map((a) => {
            const out: Record<string, unknown> = {};
            for (const [key, value] of Object.entries(a)) {
              if (value === '') continue;
              out[key] = key === 'days' ? Number(value) : key === 'params' ? value.split('\n').filter((v) => v.trim()) : value;
            }
            return out;
          }),
        };
        if (await run(() => api(rule ? `${CRM}/automations/${rule.id}` : `${CRM}/automations`, post(body, rule ? 'PUT' : 'POST')), 'Rule saved. It is off until switched on.')) done();
      }}>
        <label>Name<input required minLength={2} maxLength={120} value={name} onChange={(e) => setName(e.target.value)} /></label>
        <label>When<select value={trigger} onChange={(e) => setTrigger(e.target.value)}>{setup.triggers.map((t) => <option key={t.code} value={t.code}>{t.label}</option>)}</select></label>
        {trigger === 'ticket_status' ? (
          <label>Which status
            <select required value={conditions.ticket_status || ''} onChange={(e) => cond('ticket_status', e.target.value)}>
              <option value="">Choose…</option>
              {Object.entries(TICKET_STATUS_WORDS).map(([v, l]) => <option key={v} value={v}>{l}</option>)}
            </select>
          </label>
        ) : null}
        {trigger === 'customer_inactive' || trigger === 'renewal_approaching' ? (
          <label>{trigger === 'customer_inactive' ? 'Days without contact' : 'Days before it ends'}<input type="number" min="1" max="365" required value={conditions.days || ''} onChange={(e) => cond('days', e.target.value)} /></label>
        ) : null}
        <fieldset>
          <legend>Only if</legend>
          {choose('Customer type', 'customer_category', Object.entries(CATEGORY_WORDS))}
          <label>Industry<input value={conditions.industry || ''} onChange={(e) => cond('industry', e.target.value)} maxLength={60} /></label>
          <label>Lead source<input value={conditions.lead_source || ''} onChange={(e) => cond('lead_source', e.target.value)} maxLength={40} /></label>
          {choose('Ticket category', 'ticket_category', (categories.data || []).map((c) => [c.code, c.label]))}
          {choose('Priority', 'priority', Object.entries(PRIORITY_WORDS))}
          {choose('Lead stage', 'lead_stage', LEAD_STAGES)}
          {choose('Assigned to', 'assignee', staff.map((s) => [s.id, s.full_name]))}
          {choose('Time', 'hours', [['inside', 'In working hours (Mon–Fri, 8–5)'], ['outside', 'Outside working hours']])}
          {choose('Marketing consent', 'consent', [['true', 'Has agreed'], ['false', 'Has not']])}
        </fieldset>
        {actions.map((a, i) => (
          <fieldset key={i}>
            <legend>Then {i + 1}</legend>
            <label>Do<select value={a.type} onChange={(e) => setActions((all) => all.map((x, n) => (n === i ? { type: e.target.value } : x)))}>{setup.actions.map((k) => <option key={k} value={k}>{ACTION_WORDS[k] || k}</option>)}</select></label>
            {a.type === 'send_template' ? (
              <>
                {text(i, 'Approved template name', 'template_name', true, 120)}
                {text(i, 'Language code (en if blank)', 'language', false, 8)}
                <label>Values, one per line ({'{first_name}'} is filled in)<textarea rows={3} value={a.params || ''} onChange={(e) => change(i, 'params', e.target.value)} /></label>
              </>
            ) : null}
            {a.type === 'assign' ? (
              <label>Person<select required value={a.user_id || ''} onChange={(e) => change(i, 'user_id', e.target.value)}><option value="">Choose…</option>{staff.map((s) => <option key={s.id} value={s.id}>{s.full_name}</option>)}</select></label>
            ) : null}
            {a.type === 'create_ticket' ? (
              <>
                {text(i, 'Subject', 'subject', true, 120)}
                <label>Category<select required value={a.category || ''} onChange={(e) => change(i, 'category', e.target.value)}><option value="">Choose…</option>{(categories.data || []).map((c) => <option key={c.code} value={c.code}>{c.label}</option>)}</select></label>
              </>
            ) : null}
            {a.type === 'notify' ? text(i, 'Message', 'message') : null}
            {a.type === 'create_followup' ? (
              <>
                <label>In how many days<input type="number" min="0" max="365" required value={a.days || ''} onChange={(e) => change(i, 'days', e.target.value)} /></label>
                {text(i, 'Notes', 'notes', false)}
              </>
            ) : null}
            {a.type === 'set_lead_stage' ? (
              <label>Stage<select required value={a.stage || ''} onChange={(e) => change(i, 'stage', e.target.value)}><option value="">Choose…</option>{LEAD_STAGES.filter(([k]) => k !== 'converted').map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></label>
            ) : null}
            {a.type === 'escalate_ticket' ? text(i, 'Why', 'reason') : null}
            {actions.length > 1 ? <button type="button" onClick={() => setActions((all) => all.filter((_, n) => n !== i))}>Remove</button> : null}
          </fieldset>
        ))}
        {actions.length < 5 ? <button type="button" onClick={() => setActions((all) => [...all, { type: 'notify' }])}>Add another action</button> : null}
        <button type="submit" className="btn-primary" disabled={busy}>Save rule</button>
      </form>
    </Drawer>
  );
}
