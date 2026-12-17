'use client';

import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react';
import { api, apiFetch } from '../../lib/api';
import { downloadAttachment } from '../../lib/attachments';
import { errorText, when, type Tone } from '../../lib/field';

export type Say = (tone: 'ok' | 'err' | 'warn', text: string) => void;
export type Go = (params: Record<string, string>) => void;

export function Tag({ tone = 'none', children }: { tone?: Tone; children: ReactNode }) {
  return <span className={`fm-tag is-${tone}`}>{children}</span>;
}

export function Card({ title, aside, children }: { title?: string; aside?: ReactNode; children: ReactNode }) {
  return (
    <section className="fm-card">
      {title ? (
        <div className="fm-head">
          <h2>{title}</h2>
          {aside}
        </div>
      ) : null}
      {children}
    </section>
  );
}

export function Options({ list, blank }: { list: [string, string][]; blank?: string }) {
  return (
    <>
      {blank !== undefined ? <option value="">{blank}</option> : null}
      {list.map(([value, label]) => (
        <option key={value} value={value}>
          {label}
        </option>
      ))}
    </>
  );
}

/** Loads one GET and lets the caller reload it. `null` until the first answer. */
export function useLoad<T>(path: string | null, say: Say) {
  const [data, setData] = useState<T | null>(null);
  const [loading, setLoading] = useState(Boolean(path));
  const latest = useRef(path);
  latest.current = path;
  const speak = useRef(say);
  speak.current = say;
  const reload = useCallback(async () => {
    if (!path) return;
    setLoading(true);
    try {
      const res = await api(path);
      if (latest.current === path) setData((res?.data ?? null) as T);
    } catch (err) {
      speak.current('err', errorText(err, 'Could not load. Check your connection.'));
    } finally {
      if (latest.current === path) setLoading(false);
    }
  }, [path]);
  useEffect(() => {
    setData(null);
    void reload();
  }, [reload]);
  return { data, loading, reload };
}

/** Runs one write, reports the result, and stops a second tap while it is in flight. */
export function useAction(say: Say) {
  const [busy, setBusy] = useState(false);
  const running = useRef(false);
  async function run<T>(work: () => Promise<T>, done?: string): Promise<T | null> {
    if (running.current) return null;
    running.current = true;
    setBusy(true);
    try {
      const result = await work();
      const message = done || (result as { message?: string } | null)?.message;
      if (message) say('ok', message);
      return result;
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

export function post(path: string, body?: unknown) {
  return api(path, { method: 'POST', ...(body === undefined ? {} : { body: JSON.stringify(body) }) });
}

export type FileRow = { id: string; kind: string; filename: string; size: number; caption: string | null; created_at: string };

const KINDS: [string, string][] = [
  ['photo', 'Business photograph'],
  ['business_card', 'Business card'],
  ['document', 'Supporting document'],
  ['note', 'Visit note'],
];

export function Attachments({
  base,
  ownerType,
  ownerId,
  files,
  onChange,
  say,
  locked,
  canAdd = true,
}: {
  base: string;
  ownerType: 'report' | 'prospect' | 'visit';
  ownerId: string;
  files: FileRow[];
  onChange: () => void;
  say: Say;
  locked?: boolean;
  canAdd?: boolean;
}) {
  const [kind, setKind] = useState('document');
  const [caption, setCaption] = useState('');
  const [authorised, setAuthorised] = useState(false);
  const [file, setFile] = useState<File | null>(null);
  const input = useRef<HTMLInputElement>(null);
  const { busy, run } = useAction(say);
  const picture = kind === 'photo' || kind === 'business_card';

  async function upload() {
    if (!file) return;
    const form = new FormData();
    form.append('owner_type', ownerType);
    form.append('owner_id', ownerId);
    form.append('kind', kind);
    form.append('authorised', String(authorised));
    if (caption.trim()) form.append('caption', caption.trim());
    form.append('file', file);
    const ok = await run(async () => {
      const res = await apiFetch(`${base}/attachments`, { method: 'POST', body: form });
      const body = await res.json().catch(() => ({}));
      if (!res.ok) {
        const detail = (body as { detail?: unknown }).detail;
        throw new Error(typeof detail === 'string' ? detail : 'Upload failed. Use a photo or PDF under 6 MB.');
      }
      return body;
    });
    if (ok) {
      setFile(null);
      setCaption('');
      setAuthorised(false);
      if (input.current) input.current.value = '';
      onChange();
    }
  }

  return (
    <>
      {files.length ? (
        <ul className="fm-list">
          {files.map((f) => (
            <li key={f.id} className="fm-item">
              <div className="fm-head">
                <span className="fm-row-main">
                  <strong>{f.caption || f.filename}</strong>
                  <span className="fm-muted">
                    {KINDS.find(([k]) => k === f.kind)?.[1] || f.kind} · {when(f.created_at)}
                  </span>
                </span>
                <span className="fm-actions" style={{ flex: 'none' }}>
                  <button
                    type="button"
                    className="fm-small"
                    onClick={() => void run(() => downloadAttachment(`${base}/attachments/${f.id}`, f.filename))}
                  >
                    Download
                  </button>
                  {canAdd && !locked ? (
                    <button
                      type="button"
                      className="fm-small fm-danger"
                      disabled={busy}
                      onClick={async () => {
                        if (!window.confirm(`Remove ${f.filename}?`)) return;
                        if (await run(() => api(`${base}/attachments/${f.id}`, { method: 'DELETE' }))) onChange();
                      }}
                    >
                      Remove
                    </button>
                  ) : null}
                </span>
              </div>
            </li>
          ))}
        </ul>
      ) : (
        <p className="fm-muted">No files yet.</p>
      )}
      {canAdd && !locked ? (
        <div className="fm-form">
          <label>
            What is it
            <select value={kind} onChange={(e) => setKind(e.target.value)}>
              <Options list={KINDS} />
            </select>
          </label>
          <label>
            Photo or PDF
            <input ref={input} type="file" accept="image/png,image/jpeg,image/webp,application/pdf" onChange={(e) => setFile(e.target.files?.[0] || null)} />
          </label>
          <label className="fm-wide">
            Caption
            <input value={caption} maxLength={300} onChange={(e) => setCaption(e.target.value)} />
          </label>
          {picture ? (
            <label className="fm-check fm-wide">
              <input type="checkbox" checked={authorised} onChange={(e) => setAuthorised(e.target.checked)} />
              The business allowed me to take and keep this picture.
            </label>
          ) : null}
          <div className="fm-actions fm-wide">
            <button type="button" disabled={busy || !file || (picture && !authorised)} onClick={upload}>
              {busy ? 'Uploading…' : 'Add file'}
            </button>
          </div>
        </div>
      ) : null}
    </>
  );
}
