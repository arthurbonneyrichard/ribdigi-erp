'use client';

import { useCallback, useEffect, useState } from 'react';
import { api } from '../lib/api';
import { formatWhen } from '../lib/format';

/** A refused action that can be sent to someone else to decide. */
export type ApprovalAsk = { path: string; body: Record<string, unknown> };

const CHANGED = 'ribdigi:approvals';

/** Returns what to send for approval when the server refused because of a company limit. */
export function approvalAsk(err: unknown, path: string, body: Record<string, unknown>): ApprovalAsk | null {
  const detail = (err as { detail?: { code?: string } })?.detail;
  if (detail?.code !== 'APPROVER_NEEDED') return null;
  return { path, body };
}

export function SendForApproval({ ask, onSent }: { ask: ApprovalAsk | null; onSent: () => void }) {
  const [note, setNote] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  useEffect(() => setError(''), [ask]);
  if (!ask) return null;

  async function send() {
    if (!ask || busy) return;
    setBusy(true);
    setError('');
    try {
      await api(ask.path, { method: 'POST', body: JSON.stringify({ ...ask.body, note: note.trim() }) });
      setNote('');
      window.dispatchEvent(new Event(CHANGED));
      onSent();
    } catch (e: any) {
      setError(e?.message || 'It could not be sent.');
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="card" aria-label="Send for approval" style={{ display: 'grid', gap: 8, width: '100%' }}>
      <strong>Needs approval</strong>
      <p className="muted" style={{ margin: 0 }}>Nothing has been saved yet. Someone else can approve it for you.</p>
      <input value={note} onChange={(e) => setNote(e.target.value)} maxLength={500}
        placeholder="Why is this needed?" aria-label="Reason for approval request" />
      {error ? <p role="alert" style={{ margin: 0, color: 'var(--danger, #b42318)' }}>{error}</p> : null}
      <button type="button" className="btn-primary" onClick={() => void send()} disabled={busy || note.trim().length < 3}>
        {busy ? 'Sending…' : 'Send for approval'}
      </button>
    </div>
  );
}

type Item = {
  id: string; kind: string; label: string; status: string; summary: string; amount: number; note: string;
  facts: string[]; requested_by: string | null; requested_at: string; decided_by: string | null;
  decision_note: string | null; result: string | null; can_decide: boolean; can_cancel: boolean; can_give: boolean;
};

const STATUS: Record<string, string> = {
  pending: 'Waiting', approved: 'Approved, not yet given', done: 'Done', rejected: 'Rejected',
  cancelled: 'Cancelled', expired: 'Expired',
};

/**
 * Requests waiting for you to decide, and your own. Shows nothing when there are none.
 * `till` lists the cashier's own refunds, with the button that gives an approved one.
 */
export function ApprovalQueue({
  kinds,
  till = false,
  onChanged,
  onGiven,
}: {
  kinds?: string[];
  till?: boolean;
  onChanged?: () => void;
  onGiven?: (data: any) => void;
}) {
  const [items, setItems] = useState<Item[]>([]);
  const [notes, setNotes] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');
  const query = (kinds || []).map((k) => `kind=${k}`).join('&');

  const load = useCallback(async () => {
    try {
      const res = await api(till ? '/pos/return-requests' : `/approvals/requests${query ? `?${query}` : ''}`);
      setItems(res.data?.items || []);
    } catch {
      setItems([]); // nothing to show to someone who cannot read the queue
    }
  }, [till, query]);

  useEffect(() => {
    void load();
    const again = () => void load();
    window.addEventListener(CHANGED, again);
    return () => window.removeEventListener(CHANGED, again);
  }, [load]);

  async function act(item: Item, path: string, body: unknown, done: string) {
    setBusy(item.id);
    setError('');
    setMessage('');
    try {
      const res = await api(path, { method: 'POST', body: body ? JSON.stringify(body) : undefined });
      setMessage(done);
      if (path.endsWith('/give')) onGiven?.(res.data);
      onChanged?.();
    } catch (e: any) {
      setError(e?.message || 'That did not work.');
    } finally {
      setBusy('');
      await load();
    }
  }

  const base = (item: Item) => (till ? `/pos/return-requests/${item.id}` : `/approvals/requests/${item.id}`);
  // Open requests first; keep a short tail of finished ones.
  const open = items.filter((i) => i.status === 'pending' || i.status === 'approved');
  const shown = [...open, ...items.filter((i) => !open.includes(i)).slice(0, till ? 3 : 5)];
  if (!shown.length && !message && !error) return null;

  return (
    <section className="card" aria-label="Approval requests" style={{ display: 'grid', gap: 10, marginBottom: 16 }}>
      <h3 style={{ margin: 0 }}>Approvals{open.length ? ` (${open.length} open)` : ''}</h3>
      {error ? <p role="alert" style={{ margin: 0, color: 'var(--danger, #b42318)' }}>{error}</p> : null}
      {message ? <p role="status" style={{ margin: 0 }}>{message}</p> : null}
      {shown.map((item) => (
        <div key={item.id} style={{ borderTop: '1px solid var(--line, #d4e5c4)', paddingTop: 8, display: 'grid', gap: 4 }}>
          <div>
            <strong>{item.summary}</strong> · {item.amount.toLocaleString(undefined, { minimumFractionDigits: 2 })} ·{' '}
            {STATUS[item.status] || item.status}
          </div>
          <small className="muted">
            {item.requested_by || 'Someone'}, {formatWhen(item.requested_at)}: {item.note}
            {item.decided_by ? ` · ${item.decided_by}: ${item.decision_note}` : ''}
            {item.status === 'done' && item.result ? ` · ${item.result}` : ''}
          </small>
          {item.facts?.length ? <small>{item.facts.join(' · ')}</small> : null}
          {item.can_decide && !till ? (
            <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8 }}>
              <input value={notes[item.id] || ''} maxLength={500} placeholder="Note on your decision"
                aria-label={`Decision note for ${item.summary}`}
                onChange={(e) => setNotes({ ...notes, [item.id]: e.target.value })} />
              <button type="button" className="btn-ok" disabled={busy === item.id || (notes[item.id] || '').trim().length < 3}
                onClick={() => void act(item, `${base(item)}/decision`, { action: 'approve', note: notes[item.id].trim() },
                  item.kind === 'till_refund' ? 'Approved. The cashier can now give the refund.' : 'Approved and entered.')}>
                {item.kind === 'till_refund' ? 'Approve' : 'Approve and enter'}
              </button>
              <button type="button" className="btn-danger" disabled={busy === item.id || (notes[item.id] || '').trim().length < 3}
                onClick={() => void act(item, `${base(item)}/decision`, { action: 'reject', note: notes[item.id].trim() }, 'Rejected.')}>
                Reject
              </button>
            </div>
          ) : null}
          {item.can_give || item.can_cancel ? (
            <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8 }}>
              {item.can_give && till ? (
                <button type="button" className="btn-primary" disabled={busy === item.id}
                  onClick={() => void act(item, `${base(item)}/give`, null, 'Refund saved.')}>
                  Give refund now
                </button>
              ) : null}
              {item.can_cancel ? (
                <button type="button" disabled={busy === item.id}
                  onClick={() => void act(item, `${base(item)}/cancel`, null, 'Request cancelled.')}>
                  Cancel request
                </button>
              ) : null}
            </div>
          ) : null}
        </div>
      ))}
    </section>
  );
}
