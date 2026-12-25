'use client';

import { useEffect, useState } from 'react';
import { Tag } from '../../../components/PlatformUi';
import { api } from '../../../lib/api';
import { CRM, post, when } from '../../../lib/crm';
import { useAction, useLoad, type Say } from '../platform/field-marketing/shared';

type Setup = {
  enabled: boolean; key_configured: boolean; model: string; knowledge: string; max_per_chat: number; max_per_day: number;
  updated_at: string | null;
  usage: { days: number; turns: number; handed_over: number; input_tokens: number; output_tokens: number };
};
type Line = { who: 'customer' | 'us'; text: string };
type Answer = { reply: string; hand_over: boolean; hand_over_reason: string; person_name: string; business_name: string; wants_demo: boolean; demo_notes: string };

const STARTER = `What Ribdigi ERP does:
-

Where we are and office hours:
-

How a demonstration works:
-

Common questions and our answers:
- `;

export function Receptionist({ say }: { say: Say }) {
  const setup = useLoad<Setup>(`${CRM}/receptionist`, say);
  const [form, setForm] = useState<{ knowledge: string; max_per_chat: number; max_per_day: number } | null>(null);
  const [lines, setLines] = useState<Line[]>([]);
  const [question, setQuestion] = useState('');
  const [last, setLast] = useState<Answer | null>(null);
  const { busy, run } = useAction(say);
  const data = setup.data;

  useEffect(() => {
    if (data) setForm({ knowledge: data.knowledge || STARTER, max_per_chat: data.max_per_chat, max_per_day: data.max_per_day });
  }, [data]);

  if (!data || !form) return <p className="muted">Loading…</p>;

  async function save(enabled: boolean, done: string) {
    const body = { ...form, enabled };
    if (await run(() => api(`${CRM}/receptionist`, post(body, 'PUT')), done)) await setup.reload();
  }

  async function ask() {
    const next: Line[] = [...lines, { who: 'customer', text: question.trim() }];
    const result = await run(() => api(`${CRM}/receptionist/try`, post({ knowledge: form!.knowledge, messages: next.slice(-20) })));
    if (!result) return;
    const answer = result.data as Answer;
    setLast(answer);
    setLines([...next, { who: 'us', text: answer.reply || '(no reply: handed to staff)' }]);
    setQuestion('');
  }

  return (
    <>
      <div className="card hcrm-form">
        <h4>AI receptionist {data.enabled ? <Tag tone="ok">On</Tag> : <Tag tone="info">Off</Tag>}</h4>
        <p>
          Answers new WhatsApp messages, takes the person&apos;s name and business, plans a follow-up when they ask for a demonstration,
          and hands the chat to staff when it is unsure. It stops as soon as a person replies or takes the chat.
        </p>
        <p className="muted">
          Messages are sent to Anthropic (Claude, model {data.model}) to write the reply. Say so in the privacy notice before switching on.
        </p>
        {!data.key_configured ? <p className="erp-banner err">No AI key on the server. Set ANTHROPIC_API_KEY and redeploy.</p> : null}
        <p className="muted">
          Last {data.usage.days} days: {data.usage.turns} message(s) taken up, {data.usage.handed_over} handed to staff,{' '}
          {data.usage.input_tokens.toLocaleString()} tokens in and {data.usage.output_tokens.toLocaleString()} out.
          {data.updated_at ? ` Saved ${when(data.updated_at)}.` : ''}
        </p>
      </div>

      <form className="card hcrm-form" onSubmit={(e) => { e.preventDefault(); void save(data.enabled, 'Saved.'); }}>
        <h4>What it should know</h4>
        <p className="muted">It answers only from this and your current plan prices, which are added for you. Do not write prices here.</p>
        <label>
          Facts and answers
          <textarea rows={14} maxLength={20000} value={form.knowledge} onChange={(e) => setForm({ ...form, knowledge: e.target.value })} />
        </label>
        <label>
          Most AI replies in one chat a day
          <input type="number" min={1} max={50} required value={form.max_per_chat} onChange={(e) => setForm({ ...form, max_per_chat: Number(e.target.value) })} />
        </label>
        <label>
          Most AI replies a day, all chats
          <input type="number" min={1} max={5000} required value={form.max_per_day} onChange={(e) => setForm({ ...form, max_per_day: Number(e.target.value) })} />
        </label>
        <div className="hcrm-actions">
          <button type="submit" disabled={busy}>Save</button>
          {data.enabled ? (
            <button type="button" className="btn-danger" disabled={busy} onClick={() => void save(false, 'Switched off.')}>Switch off</button>
          ) : (
            <button type="button" className="btn-ok" disabled={busy || !data.key_configured} onClick={() => void save(true, 'Switched on.')}>Save and switch on</button>
          )}
        </div>
      </form>

      <form className="card hcrm-form" onSubmit={(e) => { e.preventDefault(); void ask(); }}>
        <h4>Try it</h4>
        <p className="muted">Write as a customer would. Nothing is sent on WhatsApp or saved. Each try uses the AI account.</p>
        {lines.map((line, i) => <p key={i}><strong>{line.who === 'customer' ? 'Customer' : 'Receptionist'}:</strong> {line.text}</p>)}
        {last?.hand_over ? <p><Tag tone="info">Would hand over</Tag> {last.hand_over_reason}</p> : null}
        {last?.wants_demo ? <p><Tag tone="info">Would plan a demonstration</Tag> {last.demo_notes}</p> : null}
        <label>
          Customer says
          <input value={question} maxLength={4096} required onChange={(e) => setQuestion(e.target.value)} />
        </label>
        <div className="hcrm-actions">
          <button type="submit" disabled={busy || !data.key_configured || !question.trim()}>Ask</button>
          {lines.length ? <button type="button" onClick={() => { setLines([]); setLast(null); }}>Start again</button> : null}
        </div>
      </form>
    </>
  );
}
