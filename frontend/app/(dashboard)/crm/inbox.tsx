'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import EmptyState from '../../../components/EmptyState';
import { Drawer, Tag } from '../../../components/PlatformUi';
import { api, apiFetch, formatApiError } from '../../../lib/api';
import { fetchAttachment } from '../../../lib/attachments';
import { CATEGORY_WORDS, CRM, PRIORITY_WORDS, TICKET_STATUS_WORDS, post, sendRef, when, type Contact, type Conversation, type Message, type Staff, type Ticket } from '../../../lib/crm';
import { errorText } from '../../../lib/field';
import { useAction, type Say } from '../platform/field-marketing/shared';
import { TicketForm } from './tickets';

const VIEWS: [string, string][] = [
  ['all', 'All conversations'],
  ['new', 'Not answered yet'],
  ['unassigned', 'Unassigned'],
  ['mine', 'My conversations'],
  ['open', 'Open'],
  ['pending', 'Pending'],
  ['resolved', 'Resolved'],
  ['sales', 'Sales enquiries'],
  ['support', 'Technical support'],
  ['complaint', 'Complaints'],
  ['erp_tenant', 'ERP companies'],
  ['prospect', 'Prospects'],
];

type Thread = { conversation: Conversation; contact: Contact; messages: Message[]; has_more: boolean; tickets: Ticket[] };
type Template = { name: string; language: string; category: string; body: string };
type Quick = { id: string; title: string; body: string };

const TICKS: Record<string, string> = { queued: 'Sending…', sent: 'Sent ✓', delivered: 'Delivered ✓✓', read: 'Read ✓✓', failed: 'Not sent' };

function Media({ message, say }: { message: Message; say: Say }) {
  const [url, setUrl] = useState('');
  const [busy, setBusy] = useState(false);
  const image = (message.media_mime || '').startsWith('image/');
  useEffect(() => () => { if (url) URL.revokeObjectURL(url); }, [url]);

  async function open() {
    setBusy(true);
    try {
      const file = await fetchAttachment(`${CRM}/messages/${message.id}/media`);
      const next = URL.createObjectURL(file.blob);
      if (image) {
        setUrl(next);
      } else {
        const link = document.createElement('a');
        link.href = next;
        link.download = message.media_name || `whatsapp-${message.kind}`;
        link.click();
        window.setTimeout(() => URL.revokeObjectURL(next), 30000);
      }
    } catch (err) {
      say('err', errorText(err, 'Could not get the file.'));
    } finally {
      setBusy(false);
    }
  }

  if (url) {
    // eslint-disable-next-line @next/next/no-img-element
    return <img src={url} alt={message.media_name || 'Photo from WhatsApp'} />;
  }
  return (
    <button type="button" className="hcrm-file" onClick={open} disabled={busy}>
      {busy ? 'Getting…' : image ? 'Show photo' : `Download ${message.media_name || message.kind}`}
    </button>
  );
}

export function Inbox({ say, caps, staff, initial, go }: { say: Say; caps: string[]; staff: Staff[]; initial: string; go: (next: Record<string, string>) => void }) {
  const [view, setView] = useState('all');
  const [q, setQ] = useState('');
  const [list, setList] = useState<{ total: number; items: Conversation[] } | null>(null);
  const [limit, setLimit] = useState(50);
  const [chat, setChat] = useState(initial);
  const [thread, setThread] = useState<Thread | null>(null);
  const [panel, setPanel] = useState(false);
  const chatRef = useRef(chat);
  chatRef.current = chat;
  const bottom = useRef<HTMLDivElement>(null);
  const speak = useRef(say);
  speak.current = say;

  const loadList = useCallback(async () => {
    try {
      const params = new URLSearchParams({ view, limit: String(limit) });
      if (q.trim()) params.set('q', q.trim());
      const res = await api(`${CRM}/conversations?${params}`);
      setList(res.data);
    } catch (err) {
      speak.current('err', errorText(err, 'Could not load conversations.'));
    }
  }, [view, q, limit]);

  const loadThread = useCallback(async () => {
    const id = chatRef.current;
    if (!id) return;
    try {
      const res = await api(`${CRM}/conversations/${id}`);
      if (chatRef.current !== id) return;
      setThread(res.data);
      if (res.data.conversation.unread_count && document.visibilityState === 'visible') {
        await api(`${CRM}/conversations/${id}/read`, { method: 'POST' });
      }
    } catch (err) {
      speak.current('err', errorText(err, 'Could not open that conversation.'));
    }
  }, []);

  useEffect(() => {
    const timer = window.setTimeout(() => void loadList(), q ? 300 : 0);
    return () => window.clearTimeout(timer);
  }, [loadList, q]);

  useEffect(() => {
    setThread(null);
    setPanel(false);
    void loadThread();
  }, [chat, loadThread]);

  // New messages appear without refreshing: ask a cheap version, reload only when it changes.
  useEffect(() => {
    let last = '';
    let asking = false;
    const tick = async () => {
      if (asking || document.visibilityState !== 'visible') return;
      asking = true;
      try {
        const res = await api(`${CRM}/inbox/version`);
        if (last && res.data.version !== last) {
          await Promise.all([loadList(), loadThread()]);
        }
        last = res.data.version;
      } catch {
        /* the next tick tries again */
      } finally {
        asking = false;
      }
    };
    void tick();
    const id = window.setInterval(tick, 4000);
    return () => window.clearInterval(id);
  }, [loadList, loadThread]);

  const lastMessage = thread?.messages[thread.messages.length - 1]?.id;
  useEffect(() => {
    bottom.current?.scrollIntoView({ block: 'nearest' });
  }, [lastMessage]);

  const refresh = useCallback(async () => {
    await Promise.all([loadList(), loadThread()]);
  }, [loadList, loadThread]);

  return (
    <div className={`hcrm-inbox${chat ? ' has-chat' : ''}${panel ? ' show-panel' : ''}`}>
      <section className="hcrm-list" aria-label="Conversations">
        <div className="hcrm-list-tools">
          <select value={view} onChange={(e) => setView(e.target.value)} aria-label="Conversation filter">
            {VIEWS.map(([key, label]) => <option key={key} value={key}>{label}</option>)}
          </select>
          <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search name or number" aria-label="Search conversations" />
        </div>
        {!list ? <p className="muted">Loading…</p> : null}
        {list && !list.items.length ? <EmptyState title="No conversations here" /> : null}
        <ul>
          {list?.items.map((row) => (
            <li key={row.id}>
              <button type="button" className={row.id === chat ? 'is-on' : undefined} onClick={() => setChat(row.id)}>
                <span className="hcrm-row-top">
                  <strong>{row.name}</strong>
                  <small>{when(row.last_message_at)}</small>
                </span>
                <span className="hcrm-row-mid">
                  <span>{row.last_preview || '—'}</span>
                  {row.unread_count ? <em aria-label={`${row.unread_count} unread`}>{row.unread_count}</em> : null}
                </span>
                <span className="hcrm-row-tags">
                  <small>{row.phone}</small>
                  <small>{CATEGORY_WORDS[row.category]}</small>
                  <small>{row.assignee || 'Unassigned'}</small>
                  <small>{row.department}</small>
                  {row.ai_paused && row.ai_note ? <small>AI off</small> : null}
                  {row.priority !== 'normal' ? <small>{PRIORITY_WORDS[row.priority]}</small> : null}
                  {row.status !== 'open' ? <small>{row.status}</small> : null}
                </span>
              </button>
            </li>
          ))}
        </ul>
        {list && list.total > list.items.length && limit < 100 ? (
          <button type="button" onClick={() => setLimit(100)}>Show more</button>
        ) : null}
      </section>

      <section className="hcrm-chat" aria-label="Conversation">
        {!chat ? <EmptyState title="Choose a conversation" /> : null}
        {chat && !thread ? <p className="muted">Loading…</p> : null}
        {thread ? (
          <>
            <header>
              <button type="button" className="hcrm-back" onClick={() => setChat('')} aria-label="Back to conversations">←</button>
              <span>
                <strong>{thread.contact.name}</strong>
                <small>{thread.contact.phone}{thread.contact.business_name ? ` · ${thread.contact.business_name}` : ''}</small>
              </span>
              <button type="button" className="hcrm-panel-toggle" onClick={() => setPanel(true)}>
                Details
              </button>
            </header>
            <div className="hcrm-messages">
              {thread.has_more ? <p className="muted">Only the latest 60 messages are shown.</p> : null}
              {thread.messages.map((message) => (
                <div key={message.id} className={`hcrm-msg is-${message.direction}`}>
                  {message.direction === 'note' ? <b>Internal note</b> : null}
                  {message.template_name ? <b>Template: {message.template_name}</b> : null}
                  {message.has_media ? <Media message={message} say={say} /> : null}
                  {message.body ? <p>{message.body}</p> : null}
                  <small>
                    {message.sent_by ? `${message.sent_by} · ` : ''}
                    {when(message.created_at)}
                    {message.direction === 'out' ? ` · ${TICKS[message.status] || message.status}` : ''}
                  </small>
                  {message.error ? <small className="hcrm-err">{message.error}</small> : null}
                </div>
              ))}
              <div ref={bottom} />
            </div>
            <Composer key={thread.conversation.id} thread={thread} say={say} done={refresh} />
          </>
        ) : null}
      </section>

      <aside className="hcrm-profile" aria-label="Customer profile">
        {panel ? <button type="button" className="hcrm-panel-back" onClick={() => setPanel(false)}>← Back to chat</button> : null}
        {thread ? <Profile thread={thread} say={say} caps={caps} staff={staff} done={refresh} go={go} /> : null}
      </aside>
    </div>
  );
}

function Composer({ thread, say, done }: { thread: Thread; say: Say; done: () => Promise<void> }) {
  const { conversation } = thread;
  const [mode, setMode] = useState<'reply' | 'note'>('reply');
  const [text, setText] = useState('');
  const [file, setFile] = useState<File | null>(null);
  const [quick, setQuick] = useState<Quick[]>([]);
  const [templates, setTemplates] = useState<Template[] | null>(null);
  const [chosen, setChosen] = useState('');
  const [naming, setNaming] = useState<string | null>(null);
  const [used, setUsed] = useState('');
  const [params, setParams] = useState<string[]>([]);
  const ref = useRef(sendRef());
  const picker = useRef<HTMLInputElement>(null);
  const { busy, run } = useAction(say);
  const base = `${CRM}/conversations/${conversation.id}`;
  const closed = !conversation.window_open;
  const template = templates?.find((t) => `${t.name}|${t.language}` === chosen);
  const wanted = template ? new Set(template.body.match(/\{\{\d+\}\}/g) || []).size : 0;

  const loadQuick = useCallback(async () => {
    try {
      setQuick((await api(`${CRM}/quick-replies`)).data || []);
    } catch {
      /* quick replies are a convenience */
    }
  }, []);
  useEffect(() => { void loadQuick(); }, [loadQuick]);

  async function finish(result: any) {
    // A message Meta refused is kept in the thread with its reason.
    if (result?.data?.status === 'failed') say('err', result.data.error || 'WhatsApp did not send it.');
    ref.current = sendRef();
    setText('');
    setFile(null);
    setChosen('');
    setParams([]);
    if (picker.current) picker.current.value = '';
    await done();
  }

  async function sendFile(upload: File) {
    const form = new FormData();
    form.set('client_ref', ref.current);
    form.set('upload', upload);
    if (text.trim()) form.set('caption', text.trim());
    const res = await apiFetch(`${base}/files`, { method: 'POST', body: form });
    const body = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(formatApiError(body, res.status));
    return body;
  }

  async function submit() {
    let result;
    if (mode === 'note') {
      result = await run(() => api(`${base}/notes`, post({ body: text.trim() })));
    } else if (template) {
      result = await run(() => api(`${base}/messages`, post({ client_ref: ref.current, template_name: template.name, template_language: template.language, template_params: params.slice(0, wanted) })));
    } else if (file) {
      result = await run(() => sendFile(file));
    } else {
      result = await run(() => api(`${base}/messages`, post({ client_ref: ref.current, text: text.trim() })));
    }
    if (result) await finish(result);
  }

  async function openTemplates() {
    const result = await run(() => api(`${base}/templates`));
    if (result) setTemplates(result.data);
  }

  async function saveQuick() {
    if (!naming?.trim()) return;
    if (await run(() => api(`${CRM}/quick-replies`, post({ title: naming.trim(), body: text.trim() })), 'Quick reply saved.')) {
      setNaming(null);
      await loadQuick();
    }
  }

  async function removeQuick() {
    if (!window.confirm('Delete this quick reply?')) return;
    if (await run(() => api(`${CRM}/quick-replies/${used}`, { method: 'DELETE' }), 'Quick reply deleted.')) {
      setUsed('');
      await loadQuick();
    }
  }

  const templateReady = !!template && params.slice(0, wanted).filter((v) => v?.trim()).length === wanted;
  const ready = mode === 'note' ? !!text.trim() : template ? templateReady : !closed && (!!text.trim() || !!file);

  return (
    <form className={`hcrm-composer${mode === 'note' ? ' is-note' : ''}`} onSubmit={(e) => { e.preventDefault(); if (ready && !busy) void submit(); }}>
      {mode === 'reply' && closed ? (
        <p className="erp-banner">More than 24 hours since the customer wrote. WhatsApp allows only an approved template.</p>
      ) : null}
      <div className="hcrm-composer-tools">
        <button type="button" aria-pressed={mode === 'reply'} onClick={() => setMode('reply')}>Reply</button>
        <button type="button" aria-pressed={mode === 'note'} onClick={() => { setMode('note'); setChosen(''); setFile(null); }}>Internal note</button>
        {mode === 'reply' ? (
          <>
            {quick.length ? (
              <select value="" onChange={(e) => { setUsed(e.target.value); setText(quick.find((r) => r.id === e.target.value)?.body || text); }} aria-label="Quick reply">
                <option value="">Quick reply…</option>
                {quick.map((r) => <option key={r.id} value={r.id}>{r.title}</option>)}
              </select>
            ) : null}
            {used ? <button type="button" onClick={removeQuick} disabled={busy}>Delete quick reply</button> : null}
            {text.trim() && naming === null ? <button type="button" onClick={() => setNaming('')}>Save as quick reply</button> : null}
            <button type="button" onClick={openTemplates} disabled={busy}>Templates</button>
          </>
        ) : null}
      </div>
      {mode === 'reply' && naming !== null ? (
        <div className="hcrm-inline">
          <input autoFocus value={naming} onChange={(e) => setNaming(e.target.value)} placeholder="Name this quick reply" aria-label="Quick reply name" maxLength={80}
            onKeyDown={(e) => { if (e.key === 'Enter') { e.preventDefault(); void saveQuick(); } }} />
          <button type="button" className="btn-ok" onClick={saveQuick} disabled={busy || !naming.trim() || !text.trim()}>Save</button>
          <button type="button" onClick={() => setNaming(null)}>Cancel</button>
        </div>
      ) : null}
      {mode === 'reply' && templates ? (
        <div className="hcrm-template">
          <select value={chosen} onChange={(e) => { setChosen(e.target.value); setParams([]); }} aria-label="Approved template">
            <option value="">{templates.length ? 'No template' : 'No approved templates on this account'}</option>
            {templates.map((t) => <option key={`${t.name}|${t.language}`} value={`${t.name}|${t.language}`}>{t.name} ({t.language}, {t.category.toLowerCase()})</option>)}
          </select>
          {template ? <p>{template.body}</p> : null}
          {Array.from({ length: wanted }, (_, i) => (
            <input key={i} value={params[i] || ''} placeholder={`Value for {{${i + 1}}}`} aria-label={`Template value ${i + 1}`}
              onChange={(e) => setParams((all) => { const next = [...all]; next[i] = e.target.value; return next; })} />
          ))}
        </div>
      ) : null}
      {!template ? (
        <textarea value={text} onChange={(e) => setText(e.target.value)} rows={3} maxLength={4096}
          disabled={mode === 'reply' && closed}
          aria-label={mode === 'note' ? 'Internal note' : 'Reply message'}
          placeholder={mode === 'note' ? 'Only your team sees this' : 'Write a reply'} />
      ) : null}
      <div className="hcrm-composer-send">
        {mode === 'reply' && !closed && !template ? (
          <input ref={picker} type="file" aria-label="Attach a file" onChange={(e) => setFile(e.target.files?.[0] || null)}
            accept="image/jpeg,image/png,video/mp4,audio/mpeg,audio/ogg,audio/mp4,application/pdf,text/plain,.doc,.docx,.xls,.xlsx" />
        ) : <span />}
        <button type="submit" className="btn-primary" disabled={!ready || busy}>{mode === 'note' ? 'Add note' : 'Send'}</button>
      </div>
    </form>
  );
}

function Profile({ thread, say, caps, staff, done, go }: { thread: Thread; say: Say; caps: string[]; staff: Staff[]; done: () => Promise<void>; go: (next: Record<string, string>) => void }) {
  const { conversation, contact, tickets } = thread;
  const [ticket, setTicket] = useState(false);
  const { busy, run } = useAction(say);
  const change = async (body: Record<string, unknown>) => {
    if (await run(() => api(`${CRM}/conversations/${conversation.id}`, post(body, 'PATCH')))) await done();
  };
  const field = (label: string, key: string, value: string, options: [string, string][]) => (
    <label>
      {label}
      <select value={value} disabled={busy} onChange={(e) => void change({ [key]: e.target.value || null })}>
        {options.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
      </select>
    </label>
  );
  const inboxStaff: [string, string][] = [['', 'Unassigned'], ...staff.filter((s) => s.capabilities.includes('inbox')).map((s): [string, string] => [s.id, s.full_name])];

  return (
    <>
      <h3>{contact.name}</h3>
      <p>
        <Tag tone="info">{CATEGORY_WORDS[contact.category]}</Tag>{' '}
        {contact.opted_out ? <Tag tone="bad">No marketing</Tag> : contact.marketing_consent ? <Tag tone="ok">Marketing agreed</Tag> : null}
      </p>
      <dl>
        {[['Phone', contact.phone], ['Email', contact.email], ['Business', contact.business_name], ['Location', contact.location],
          ['Source', contact.source], ['Sales owner', contact.sales_owner], ['Support owner', contact.support_owner], ['Notes', contact.notes]]
          .filter(([, value]) => value)
          .map(([label, value]) => <div key={label as string}><dt>{label}</dt><dd>{value}</dd></div>)}
      </dl>
      {caps.includes('contacts') ? <button type="button" onClick={() => go({ tab: 'contacts', contact: contact.id })}>Open customer record</button> : null}
      {caps.includes('leads') && !contact.linked_prospect_id ? (
        <button type="button" disabled={busy} onClick={async () => { if (await run(() => api(`${CRM}/contacts/${contact.id}/lead`, { method: 'POST' }), 'Added to the sales pipeline.')) await done(); }}>
          Add to sales pipeline
        </button>
      ) : null}
      <h4>This conversation</h4>
      {field('Assigned to', 'assignee_id', conversation.assignee_id || '', inboxStaff)}
      {field('Status', 'status', conversation.status, [['open', 'Open'], ['pending', 'Pending'], ['resolved', 'Resolved']])}
      {field('Department', 'department', conversation.department, [['general', 'General'], ['sales', 'Sales'], ['support', 'Support'], ['technical', 'Technical']])}
      {field('About', 'topic', conversation.topic, [['general', 'General'], ['sales', 'Sales enquiry'], ['support', 'Technical support'], ['complaint', 'Complaint']])}
      {field('Priority', 'priority', conversation.priority, Object.entries(PRIORITY_WORDS))}
      <p>
        AI receptionist: {conversation.ai_paused ? `off for this chat (${conversation.ai_note || 'turned off'})` : 'may answer this chat when switched on'}
      </p>
      <button type="button" disabled={busy} onClick={() => void change({ ai_paused: !conversation.ai_paused })}>
        {conversation.ai_paused ? 'Let the AI answer this chat again' : 'Stop the AI for this chat'}
      </button>
      {caps.includes('tickets') ? (
        <>
          <h4>Support tickets</h4>
          {!tickets.length ? <p className="muted">None yet.</p> : null}
          <ul className="hcrm-mini">
            {tickets.map((t) => (
              <li key={t.id}>
                <button type="button" onClick={() => go({ tab: 'tickets', ticket: t.id })}>{t.reference}</button> {t.subject} · {TICKET_STATUS_WORDS[t.status]}
              </li>
            ))}
          </ul>
          <button type="button" onClick={() => setTicket(true)}>New ticket from this chat</button>
        </>
      ) : null}
      {ticket ? (
        <Drawer title="New support ticket" closeLabel="Close new ticket" onClose={() => setTicket(false)}>
          <TicketForm say={say} contactId={contact.id} conversationId={conversation.id}
            description={thread.messages.filter((m) => m.direction === 'in' && m.body).slice(-5).map((m) => m.body).join('\n')}
            done={async () => { setTicket(false); await done(); }} />
        </Drawer>
      ) : null}
    </>
  );
}
