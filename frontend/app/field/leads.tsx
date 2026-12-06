'use client';

import { useEffect, useState, type FormEvent } from 'react';
import { api } from '../../lib/api';
import {
  ERP_CHOICES,
  INDUSTRIES,
  LEVELS,
  SIZES,
  SOURCES,
  STATUSES,
  errorCode,
  errorText,
  filled,
  flagWords,
  hoursMinutes,
  localToIso,
  mapLink,
  money,
  readPosition,
  statusTone,
  when,
  wordFor,
  type Fix,
} from '../../lib/field';
import { Attachments, Card, Options, Tag, post, useAction, useLoad, type FileRow, type Go, type Say } from './parts';
import { startVisit, type VisitRow } from './work';

type Lead = Record<string, any>;
type Event = { id: string; kind: string; body: string | null; from: string | null; to: string | null; important: boolean; by: string | null; at: string };
type Task = { id: string; kind: string; kind_label: string; due_at: string; overdue: boolean; notes: string | null; status: string; outcome: string | null };
export type LeadDetail = Lead & { events: Event[]; tasks: Task[]; visits: VisitRow[]; attachments: FileRow[]; conversion: Record<string, any> | null };

export function LeadList({ go, say }: { go: Go; say: Say }) {
  const [q, setQ] = useState('');
  const [typed, setTyped] = useState('');
  const [status, setStatus] = useState('');
  const [limit, setLimit] = useState(50);
  useEffect(() => {
    const timer = window.setTimeout(() => setQ(typed.trim()), 350);
    return () => window.clearTimeout(timer);
  }, [typed]);
  const params = new URLSearchParams({ limit: String(limit) });
  if (q) params.set('q', q);
  if (status) params.set('status', status);
  const { data, loading } = useLoad<{ items: Lead[]; total: number; by_status: Record<string, number> }>(`/field/prospects?${params}`, say);
  return (
    <>
      <div className="fm-actions">
        <button type="button" className="fm-primary" onClick={() => go({ tab: 'leads', new: '1' })}>
          Register a business
        </button>
      </div>
      <Card title="My leads" aside={<span className="fm-muted">{data ? `${data.total} shown` : ''}</span>}>
        <label>
          Search
          <input value={typed} maxLength={100} placeholder="Name, phone, area or reference" onChange={(e) => setTyped(e.target.value)} />
        </label>
        <div className="fm-chips" aria-label="Filter by status">
          <button type="button" aria-pressed={!status} onClick={() => setStatus('')}>
            All
          </button>
          {STATUSES.map(([key, label]) => (
            <button key={key} type="button" aria-pressed={status === key} onClick={() => setStatus(key)}>
              {label}
              {data?.by_status?.[key] ? ` (${data.by_status[key]})` : ''}
            </button>
          ))}
        </div>
        {loading && !data ? <p className="fm-muted">Loading…</p> : null}
        {data && !data.items.length ? <p className="fm-muted">No leads here yet.</p> : null}
        <ul className="fm-list">
          {data?.items.map((row) => (
            <li key={row.id}>
              <button type="button" className="fm-item fm-row" onClick={() => go({ tab: 'leads', lead: row.id })}>
                <span className="fm-row-main">
                  <strong>{row.business_name}</strong>
                  <span className="fm-muted">
                    {[row.contact_name, row.district || row.location].filter(Boolean).join(' · ') || row.reference}
                  </span>
                  {row.next_follow_up_at ? <span className="fm-muted">Next: {when(row.next_follow_up_at)}</span> : null}
                </span>
                <Tag tone={statusTone(row.status)}>{row.status_label}</Tag>
              </button>
            </li>
          ))}
        </ul>
        {data && data.total > data.items.length && limit < 500 ? (
          <button type="button" onClick={() => setLimit((n) => Math.min(500, n + 50))}>
            Show more
          </button>
        ) : null}
      </Card>
    </>
  );
}

const BLANK: Record<string, string> = {
  business_name: '', category: '', industry: '', business_size: '', location: '', digital_address: '', physical_address: '', region: '',
  district: '', contact_name: '', contact_position: '', phone: '', whatsapp: '', alt_phone: '', email: '', website: '', social_links: '',
  interested_in: '', erp_interest: '', branch_count: '', current_software: '', challenges: '', requirements: '', potential: '',
  potential_value: '', source: 'field_visit', priority: 'medium', status: 'new', note: '', next_follow_up_at: '',
};

function Field({ form, set, name, label, wide, type = 'text', area, max = 200, required }: {
  form: Record<string, string>; set: (k: string, v: string) => void; name: string; label: string; wide?: boolean; type?: string; area?: boolean; max?: number; required?: boolean;
}) {
  return (
    <label className={wide ? 'fm-wide' : undefined}>
      {label}
      {area ? (
        <textarea value={form[name]} maxLength={4000} onChange={(e) => set(name, e.target.value)} />
      ) : (
        <input type={type} inputMode={type === 'number' ? 'decimal' : undefined} value={form[name]} maxLength={max} required={required} onChange={(e) => set(name, e.target.value)} />
      )}
    </label>
  );
}

function Pick({ form, set, name, label, list, blank = 'Choose…' }: {
  form: Record<string, string>; set: (k: string, v: string) => void; name: string; label: string; list: [string, string][]; blank?: string | null;
}) {
  return (
    <label>
      {label}
      <select value={form[name]} onChange={(e) => set(name, e.target.value)}>
        <Options list={list} blank={blank === null ? undefined : blank} />
      </select>
    </label>
  );
}

/** Registration of a new business, or correction of one already held. */
export function LeadForm({ existing, go, say, onDuty }: { existing?: LeadDetail | null; go: Go; say: Say; onDuty: boolean }) {
  const [form, setForm] = useState<Record<string, string>>(() =>
    existing ? Object.fromEntries(Object.keys(BLANK).map((k) => [k, existing[k] == null ? '' : String(existing[k])])) : { ...BLANK },
  );
  const [pin, setPin] = useState<Fix | null>(null);
  const [pinNote, setPinNote] = useState('');
  const [confirmDuplicate, setConfirmDuplicate] = useState('');
  const [busy, setBusy] = useState(false);
  const set = (k: string, v: string) => setForm((f) => ({ ...f, [k]: v }));
  const props = { form, set };

  async function takePin() {
    setPinNote('Reading your position…');
    const result = await readPosition();
    setPin(result.location);
    setPinNote(result.location ? `Position taken, accurate to about ${Math.round(result.location.accuracy_m)} m.` : result.problem);
  }

  async function save(e: FormEvent, confirmed = false) {
    e.preventDefault();
    if (busy) return;
    setBusy(true);
    try {
      const { status, note, next_follow_up_at, ...rest } = form;
      if (existing) {
        const changes: Record<string, unknown> = {};
        for (const [k, v] of Object.entries(rest)) {
          const before = existing[k] == null ? '' : String(existing[k]);
          if (v !== before) changes[k] = v === '' ? null : v;
        }
        if (pin && !existing.coordinates) changes.coordinates = pin;
        if (Object.keys(changes).length) await api(`/field/prospects/${existing.id}`, { method: 'PATCH', body: JSON.stringify(changes) });
        say('ok', 'Saved');
        go({ tab: 'leads', lead: existing.id });
      } else {
        const body = filled({ ...rest, status, note, next_follow_up_at: next_follow_up_at ? localToIso(next_follow_up_at) : '' });
        if (pin) body.coordinates = pin;
        if (confirmed) body.confirm_not_duplicate = true;
        const res = await post('/field/prospects', body);
        say('ok', res?.message || 'Business registered');
        go({ tab: 'leads', lead: res.data.id });
      }
    } catch (err) {
      if (errorCode(err) === 'POSSIBLE_DUPLICATE') setConfirmDuplicate(errorText(err));
      else say('err', errorText(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={(e) => void save(e)} style={{ display: 'contents' }}>
      <Card title={existing ? `Edit ${existing.business_name}` : 'Register a business'}>
        <h3>The business</h3>
        <div className="fm-form">
          <Field {...props} name="business_name" label="Business name *" wide max={180} required />
          <Field {...props} name="category" label="Category" max={80} />
          <Pick {...props} name="industry" label="Industry" list={INDUSTRIES} />
          <Pick {...props} name="business_size" label="Size" list={SIZES} />
          <Field {...props} name="branch_count" label="Number of branches" type="number" />
        </div>
        <h3>Where it is</h3>
        <div className="fm-form">
          <Field {...props} name="location" label="Area / landmark" />
          <Field {...props} name="digital_address" label="Digital address" max={40} />
          <Field {...props} name="region" label="Region" max={80} />
          <Field {...props} name="district" label="District" max={120} />
          <Field {...props} name="physical_address" label="Physical address" wide max={400} />
          <div className="fm-wide">
            {existing?.coordinates ? (
              <p className="fm-muted">The map pin is saved. Ask your manager if it is wrong.</p>
            ) : (
              <>
                <div className="fm-actions">
                  <button type="button" onClick={() => void takePin()}>
                    {pin ? 'Take the position again' : 'Save my position as the business pin'}
                  </button>
                </div>
                <p className="fm-muted" role="status">
                  {pinNote || `Use this only while you are at the business.${onDuty ? '' : ' You are not checked in for work.'}`}
                </p>
              </>
            )}
          </div>
        </div>
        <h3>Contact</h3>
        <div className="fm-form">
          <Field {...props} name="contact_name" label="Contact person" max={150} />
          <Field {...props} name="contact_position" label="Their position" max={120} />
          <Field {...props} name="phone" label="Primary phone" type="tel" max={30} />
          <Field {...props} name="whatsapp" label="WhatsApp" type="tel" max={30} />
          <Field {...props} name="alt_phone" label="Alternative number" type="tel" max={30} />
          <Field {...props} name="email" label="Email" type="email" />
          <Field {...props} name="website" label="Website" />
          <Field {...props} name="social_links" label="Social media pages" max={500} />
        </div>
        <h3>The opportunity</h3>
        <div className="fm-form">
          <Pick {...props} name="erp_interest" label="Ribdigi system of interest" list={ERP_CHOICES} />
          <Field {...props} name="interested_in" label="Products or services of interest" max={500} />
          <Field {...props} name="current_software" label="Software used now" />
          <Pick {...props} name="potential" label="Purchasing potential" list={LEVELS} />
          <Field {...props} name="potential_value" label="Estimated value (GHS)" type="number" />
          <Pick {...props} name="source" label="How we found them" list={SOURCES} />
          <Pick {...props} name="priority" label="Priority" list={LEVELS} blank={null} />
          <Field {...props} name="challenges" label="Challenges they face" area wide />
          <Field {...props} name="requirements" label="What they need" area wide />
        </div>
        {!existing ? (
          <>
            <h3>Today</h3>
            <div className="fm-form">
              <Pick {...props} name="status" label="Lead status" list={STATUSES.filter(([k]) => k !== 'converted')} blank={null} />
              <Field {...props} name="next_follow_up_at" label="Next follow-up" type="datetime-local" />
              <Field {...props} name="note" label="Notes from this conversation" area wide />
            </div>
          </>
        ) : null}
        {confirmDuplicate ? (
          <div className="fm-banner is-warn" role="alert">
            <p>{confirmDuplicate}</p>
            <div className="fm-actions" style={{ marginTop: 8 }}>
              <button type="button" disabled={busy} onClick={(e) => void save(e, true)}>
                It is a different business, register it
              </button>
            </div>
          </div>
        ) : null}
        <div className="fm-actions">
          <button type="button" onClick={() => go(existing ? { tab: 'leads', lead: existing.id } : { tab: 'leads' })}>
            Cancel
          </button>
          <button type="submit" className="fm-primary" disabled={busy}>
            {busy ? 'Saving…' : existing ? 'Save changes' : 'Register business'}
          </button>
        </div>
      </Card>
    </form>
  );
}

const EVENT_WORDS: Record<string, string> = {
  registered: 'Registered', updated: 'Details changed', status_change: 'Status', note: 'Note', call: 'Phone call', conversation: 'Conversation',
  objection: 'Objection', interest: 'Interest shown', meeting: 'Meeting', visit_started: 'Arrived', visit: 'Visit', assignment: 'Reassigned',
  won_reported: 'Sale reported', conversion: 'Converted',
};

export function eventWords(kind: string): string {
  return EVENT_WORDS[kind] || kind.replace(/_/g, ' ').replace(/^./, (c) => c.toUpperCase());
}

export function Timeline({ events }: { events: Event[] }) {
  if (!events.length) return <p className="fm-muted">Nothing recorded yet.</p>;
  return (
    <ul className="fm-timeline">
      {events.map((e) => (
        <li key={e.id} className={e.important ? 'is-important' : undefined}>
          <strong>
            {eventWords(e.kind)}
            {e.kind === 'status_change' ? `: ${wordFor(STATUSES, e.to)}` : ''}
            {e.kind === 'assignment' ? `: ${e.from} to ${e.to}` : ''}
          </strong>
          {e.body ? <p>{e.body}</p> : null}
          <span className="fm-muted">
            {e.by} · {when(e.at)}
            {e.important ? ' · Important' : ''}
          </span>
        </li>
      ))}
    </ul>
  );
}

export function LeadView({ id, go, say, onDuty, openVisit, refresh }: {
  id: string; go: Go; say: Say; onDuty: boolean; openVisit: VisitRow | null; refresh: () => void;
}) {
  const { data: lead, reload } = useLoad<LeadDetail>(`/field/prospects/${id}`, say);
  const { busy, run } = useAction(say);
  const [status, setStatus] = useState('');
  const [statusNote, setStatusNote] = useState('');
  const [kind, setKind] = useState('conversation');
  const [text, setText] = useState('');
  const [important, setImportant] = useState(false);
  const [taskKind, setTaskKind] = useState('follow_up');
  const [due, setDue] = useState('');
  const [taskNote, setTaskNote] = useState('');
  const [closing, setClosing] = useState<{ id: string; action: 'done' | 'cancel' } | null>(null);
  const [outcome, setOutcome] = useState('');
  const [won, setWon] = useState('');

  if (!lead) return <p className="fm-muted">Loading…</p>;
  const closed = lead.status === 'converted';
  const changed = () => {
    void reload();
    refresh();
  };
  const here = openVisit?.prospect_id === lead.id;

  return (
    <>
      <div className="fm-actions">
        <button type="button" onClick={() => go({ tab: 'leads' })}>
          ← All leads
        </button>
        <button type="button" onClick={() => go({ tab: 'leads', lead: id, edit: '1' })}>
          Edit details
        </button>
      </div>
      <Card title={lead.business_name} aside={<Tag tone={statusTone(lead.status)}>{lead.status_label}</Tag>}>
        <dl className="fm-facts">
          <dt>Reference</dt>
          <dd>{lead.reference}</dd>
          <dt>Contact</dt>
          <dd>{[lead.contact_name, lead.contact_position].filter(Boolean).join(', ') || '—'}</dd>
          <dt>Phone</dt>
          <dd>{lead.phone ? <a href={`tel:${lead.phone}`}>{lead.phone}</a> : '—'}</dd>
          <dt>WhatsApp</dt>
          <dd>{lead.whatsapp ? <a href={`https://wa.me/${lead.whatsapp.replace(/\D/g, '')}`} target="_blank" rel="noreferrer">{lead.whatsapp}</a> : '—'}</dd>
          <dt>Email</dt>
          <dd>{lead.email ? <a href={`mailto:${lead.email}`}>{lead.email}</a> : '—'}</dd>
          <dt>Where</dt>
          <dd>
            {[lead.physical_address, lead.location, lead.district, lead.region, lead.digital_address].filter(Boolean).join(', ') || '—'}
            {mapLink(lead.coordinates) ? (
              <>
                {' '}
                <a href={mapLink(lead.coordinates) as string} target="_blank" rel="noreferrer">Open map</a>
              </>
            ) : null}
          </dd>
          <dt>Interested in</dt>
          <dd>{[wordFor(ERP_CHOICES, lead.erp_interest), lead.interested_in].filter(Boolean).join('. ') || '—'}</dd>
          <dt>Uses now</dt>
          <dd>{lead.current_software || '—'}</dd>
          <dt>Challenges</dt>
          <dd>{lead.challenges || '—'}</dd>
          <dt>Needs</dt>
          <dd>{lead.requirements || '—'}</dd>
          <dt>Priority</dt>
          <dd>{wordFor(LEVELS, lead.priority)}{lead.potential_value != null ? `, about ${money(lead.potential_value)}` : ''}</dd>
          <dt>Registered</dt>
          <dd>{when(lead.created_at)} by {lead.registered_by_name}</dd>
          <dt>Last contact</dt>
          <dd>{when(lead.last_interaction_at)}</dd>
        </dl>
        {lead.conversion ? (
          <div className="fm-banner is-ok">
            Converted on {lead.conversion.converted_on}, credited to {lead.conversion.converted_by_name}. Package: {lead.conversion.package_code}
            {lead.conversion.value != null ? `, ${money(lead.conversion.value, lead.conversion.currency)} per ${lead.conversion.billing_interval}` : ''}.
          </div>
        ) : null}
        <div className="fm-actions">
          {here ? (
            <button type="button" className="fm-primary" onClick={() => go({ tab: 'visits' })}>
              Check out of this visit
            </button>
          ) : (
            <button
              type="button"
              className="fm-primary"
              disabled={busy || !onDuty || Boolean(openVisit)}
              onClick={async () => {
                if (await run(() => startVisit(lead.id, say))) {
                  changed();
                  go({ tab: 'visits' });
                }
              }}
            >
              Check in to this business
            </button>
          )}
        </div>
        {!onDuty ? <p className="fm-muted">Check in for work first (Home).</p> : openVisit && !here ? <p className="fm-muted">You are still checked in at {openVisit.business_name}.</p> : null}
      </Card>

      {!closed ? (
        <Card title="Lead status">
          <div className="fm-form">
            <label>
              Move to
              <select value={status} onChange={(e) => setStatus(e.target.value)}>
                <Options list={STATUSES.filter(([k]) => k !== 'converted' && k !== lead.status)} blank="Choose…" />
              </select>
            </label>
            <label>
              Why{status === 'lost' || status === 'not_interested' ? ' *' : ''}
              <input value={statusNote} maxLength={4000} onChange={(e) => setStatusNote(e.target.value)} />
            </label>
            <div className="fm-actions fm-wide">
              <button
                type="button"
                disabled={busy || !status || ((status === 'lost' || status === 'not_interested') && statusNote.trim().length < 2)}
                onClick={async () => {
                  if (await run(() => post(`/field/prospects/${id}/status`, filled({ status, note: statusNote.trim() })))) {
                    setStatus('');
                    setStatusNote('');
                    changed();
                  }
                }}
              >
                Update status
              </button>
            </div>
            <label className="fm-wide">
              Did they buy? Tell the software owner what was agreed
              <input value={won} maxLength={4000} onChange={(e) => setWon(e.target.value)} />
            </label>
            <div className="fm-actions fm-wide">
              <button
                type="button"
                disabled={busy || won.trim().length < 2}
                onClick={async () => {
                  if (await run(() => post(`/field/prospects/${id}/won`, { note: won.trim() }))) {
                    setWon('');
                    changed();
                  }
                }}
              >
                Report the sale
              </button>
            </div>
          </div>
        </Card>
      ) : null}

      <Card title="Follow-ups, demonstrations and meetings">
        {lead.tasks.filter((t) => t.status === 'open').length ? null : <p className="fm-muted">Nothing planned.</p>}
        <ul className="fm-list">
          {lead.tasks.map((t) => (
            <li key={t.id} className="fm-item">
              <div className="fm-head">
                <strong>{t.kind_label}: {when(t.due_at)}</strong>
                <Tag tone={t.status === 'done' ? 'ok' : t.overdue ? 'bad' : t.status === 'open' ? 'info' : 'none'}>
                  {t.status === 'open' ? (t.overdue ? 'Overdue' : 'Open') : t.status === 'done' ? 'Done' : 'Cancelled'}
                </Tag>
              </div>
              {t.notes ? <p>{t.notes}</p> : null}
              {t.outcome ? <p className="fm-muted">{t.outcome}</p> : null}
              {t.status === 'open' && closing?.id !== t.id ? (
                <div className="fm-actions">
                  <button type="button" className="fm-small" onClick={() => { setClosing({ id: t.id, action: 'done' }); setOutcome(''); }}>Mark done</button>
                  <button type="button" className="fm-small" onClick={() => { setClosing({ id: t.id, action: 'cancel' }); setOutcome(''); }}>Cancel it</button>
                </div>
              ) : null}
              {closing?.id === t.id ? (
                <>
                  <label>
                    {closing.action === 'done' ? 'What happened *' : 'Why cancel *'}
                    <textarea value={outcome} maxLength={4000} onChange={(e) => setOutcome(e.target.value)} />
                  </label>
                  <div className="fm-actions">
                    <button type="button" className="fm-small" onClick={() => setClosing(null)}>Back</button>
                    <button
                      type="button"
                      className="fm-small fm-primary"
                      disabled={busy || outcome.trim().length < 2}
                      onClick={async () => {
                        if (await run(() => post(`/field/tasks/${t.id}/${closing.action}`, { note: outcome.trim() }))) {
                          setClosing(null);
                          changed();
                        }
                      }}
                    >
                      Save
                    </button>
                  </div>
                </>
              ) : null}
            </li>
          ))}
        </ul>
        <div className="fm-form">
          <label>
            Plan a
            <select value={taskKind} onChange={(e) => setTaskKind(e.target.value)}>
              <option value="follow_up">Follow-up</option>
              <option value="demo">Demonstration</option>
              <option value="meeting">Meeting</option>
            </select>
          </label>
          <label>
            Date and time
            <input type="datetime-local" value={due} onChange={(e) => setDue(e.target.value)} />
          </label>
          <label className="fm-wide">
            Note
            <input value={taskNote} maxLength={500} onChange={(e) => setTaskNote(e.target.value)} />
          </label>
          <div className="fm-actions fm-wide">
            <button
              type="button"
              disabled={busy || !due}
              onClick={async () => {
                if (await run(() => post('/field/tasks', filled({ prospect_id: id, kind: taskKind, due_at: localToIso(due), notes: taskNote.trim() })))) {
                  setDue('');
                  setTaskNote('');
                  changed();
                }
              }}
            >
              Schedule
            </button>
          </div>
        </div>
      </Card>

      <Card title="Record a conversation">
        <div className="fm-form">
          <label>
            Type
            <select value={kind} onChange={(e) => setKind(e.target.value)}>
              <option value="conversation">Conversation</option>
              <option value="call">Phone call</option>
              <option value="meeting">Meeting</option>
              <option value="interest">Interest shown</option>
              <option value="objection">Objection</option>
              <option value="note">Note</option>
            </select>
          </label>
          <label className="fm-wide">
            What was said
            <textarea value={text} maxLength={4000} onChange={(e) => setText(e.target.value)} />
          </label>
          <label className="fm-check fm-wide">
            <input type="checkbox" checked={important} onChange={(e) => setImportant(e.target.checked)} />
            Important: tell my manager now
          </label>
          <div className="fm-actions fm-wide">
            <button
              type="button"
              disabled={busy || text.trim().length < 2}
              onClick={async () => {
                if (await run(() => post(`/field/prospects/${id}/interactions`, { kind, body: text.trim(), important }))) {
                  setText('');
                  setImportant(false);
                  changed();
                }
              }}
            >
              Save
            </button>
          </div>
        </div>
      </Card>

      <Card title="My visits here">
        {lead.visits.length ? (
          <ul className="fm-list">
            {lead.visits.map((v) => (
              <li key={v.id} className="fm-item">
                <strong>{when(v.checked_in_at)} · {v.checked_out_at ? hoursMinutes(v.duration_minutes) : 'In progress'}</strong>
                <span>{v.outcome_label}{v.notes ? `. ${v.notes}` : ''}</span>
                {v.flags.length ? <span className="fm-muted">{v.flags.map(flagWords).join(' · ')}</span> : null}
              </li>
            ))}
          </ul>
        ) : (
          <p className="fm-muted">No visits yet.</p>
        )}
      </Card>

      <Card title="Photos and documents">
        <Attachments base="/field" ownerType="prospect" ownerId={id} files={lead.attachments} onChange={reload} say={say} />
      </Card>

      <Card title="History">
        <Timeline events={lead.events} />
      </Card>
    </>
  );
}
