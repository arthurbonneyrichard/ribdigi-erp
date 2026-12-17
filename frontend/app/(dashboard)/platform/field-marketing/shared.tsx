'use client';

import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react';
import EmptyState from '../../../../components/EmptyState';
import { Avatar } from '../../../../components/PlatformUi';
import { api } from '../../../../lib/api';
import { fetchAttachment } from '../../../../lib/attachments';
import { errorText, todayLocal } from '../../../../lib/field';

export const BASE = '/platform/field-marketing';

export type Say = (tone: 'ok' | 'err', text: string) => void;
export type Marketer = {
  user_id: string; code: string; full_name: string; email: string; username: string; phone: string | null; is_active: boolean; locked: boolean;
  region: string | null; home_address: string | null; emergency_contact: string | null; started_on: string | null; notes: string | null; has_photo: boolean;
  territory_ids: string[]; territories: string[]; notice_accepted: boolean; sharing_enabled: boolean;
};
export type Territory = { id: string; name: string; regions: string[]; districts: string[]; notes: string | null; is_active: boolean; marketers: { user_id: string; name: string }[]; prospects: number };

export function useLoad<T>(path: string | null, say: Say) {
  const [data, setData] = useState<T | null>(null);
  const latest = useRef(path);
  latest.current = path;
  const speak = useRef(say);
  speak.current = say;
  const reload = useCallback(async () => {
    if (!path) return;
    try {
      const res = await api(path);
      if (latest.current === path) setData((res?.data ?? null) as T);
    } catch (err) {
      speak.current('err', errorText(err, 'Could not load.'));
    }
  }, [path]);
  useEffect(() => {
    setData(null);
    void reload();
  }, [reload]);
  return { data, reload };
}

export function useAction(say: Say) {
  const [busy, setBusy] = useState(false);
  const running = useRef(false);
  async function run(work: () => Promise<any>, done?: string): Promise<any> {
    if (running.current) return null;
    running.current = true;
    setBusy(true);
    try {
      const result = await work();
      const text = done || result?.message;
      if (text) say('ok', text);
      return result ?? true;
    } catch (err) {
      say('err', errorText(err));
      return null;
    } finally {
      running.current = false;
      setBusy(false);
    }
  }
  return { busy, run };
}

export const post = (path: string, body?: unknown) => api(path, { method: 'POST', ...(body === undefined ? {} : { body: JSON.stringify(body) }) });

export function Panel({ title, aside, children }: { title: string; aside?: ReactNode; children: ReactNode }) {
  return (
    <div className="plat-panel">
      <div className="plat-panel-head">
        <h2>{title}</h2>
        {aside}
      </div>
      {children}
    </div>
  );
}

export function Table({ head, rows, empty }: { head: string[]; rows: { key: string; cells: ReactNode[] }[] | null; empty: string }) {
  if (!rows) return <p className="muted">Loading…</p>;
  if (!rows.length) return <EmptyState title={empty} />;
  return (
    <div className="plat-table-wrap">
      <table className="table">
        <thead>
          <tr>{head.map((h, i) => <th key={`${h}-${i}`} scope="col">{h}</th>)}</tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.key}>{row.cells.map((cell, i) => <td key={i}>{cell}</td>)}</tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function Field({ label, children, full }: { label: string; children: ReactNode; full?: boolean }) {
  return (
    <label className={`plat-field${full ? ' plat-form-full' : ''}`}>
      <span>{label}</span>
      {children}
    </label>
  );
}

export function MarketerPick({ marketers, value, onChange, label = 'Marketer', blank = 'Everyone', activeOnly }: {
  marketers: Marketer[]; value: string; onChange: (v: string) => void; label?: string; blank?: string; activeOnly?: boolean;
}) {
  return (
    <Field label={label}>
      <select value={value} onChange={(e) => onChange(e.target.value)}>
        <option value="">{blank}</option>
        {marketers.filter((p) => !activeOnly || p.is_active).map((p) => (
          <option key={p.user_id} value={p.user_id}>{p.full_name} ({p.code}){p.is_active ? '' : ', inactive'}</option>
        ))}
      </select>
    </Field>
  );
}

export function useRange(daysBack = 0) {
  const [from, setFrom] = useState(daysBack ? todayLocal(-daysBack) : `${todayLocal().slice(0, 8)}01`);
  const [to, setTo] = useState(todayLocal());
  const fields = (
    <>
      <Field label="From"><input type="date" value={from} max={to} onChange={(e) => e.target.value && setFrom(e.target.value)} /></Field>
      <Field label="To"><input type="date" value={to} min={from} onChange={(e) => e.target.value && setTo(e.target.value)} /></Field>
    </>
  );
  return { from, to, fields, query: `from=${from}&to=${to}` };
}

export function Filters({ children }: { children: ReactNode }) {
  return <div className="fmk-filters">{children}</div>;
}

/** A marketer's photo needs the signed-in token, so it is fetched and shown from memory. */
export function Face({ userId, name, hasPhoto, version = 0 }: { userId: string; name: string; hasPhoto: boolean; version?: number }) {
  const [url, setUrl] = useState('');
  useEffect(() => {
    if (!hasPhoto) { setUrl(''); return; }
    let made = '';
    let gone = false;
    fetchAttachment(`${BASE}/marketers/${userId}/photo`)
      .then(({ blob }) => { if (!gone) { made = URL.createObjectURL(blob); setUrl(made); } })
      .catch(() => undefined);
    return () => { gone = true; if (made) URL.revokeObjectURL(made); };
  }, [userId, hasPhoto, version]);
  // eslint-disable-next-line @next/next/no-img-element
  return url ? <img className="fmk-face" src={url} alt="" /> : <Avatar name={name} />;
}
