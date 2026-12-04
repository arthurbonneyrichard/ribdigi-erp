'use client';

import { useCallback, useEffect, useRef, useState, type KeyboardEvent as ReactKeyboardEvent } from 'react';
import { useRouter } from 'next/navigation';
import { api } from '../lib/api';

type Hit = { id: string; title: string; subtitle?: string; href: string };
type Group = { key: string; label: string; items: Hit[] };

/** Ctrl/Cmd+K search over products, customers, suppliers and invoices the user may see. */
export default function GlobalSearch() {
  const router = useRouter();
  const [open, setOpen] = useState(false);
  const [q, setQ] = useState('');
  const [groups, setGroups] = useState<Group[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const inputRef = useRef<HTMLInputElement>(null);
  const seq = useRef(0);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault();
        setOpen((v) => !v);
      } else if (e.key === 'Escape') {
        setOpen(false);
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, []);

  useEffect(() => {
    if (!open) {
      setQ('');
      setGroups([]);
      setError('');
      return;
    }
    const opener = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    const t = setTimeout(() => inputRef.current?.focus(), 0);
    return () => {
      clearTimeout(t);
      opener?.focus();
    };
  }, [open]);

  function keepTabInside(e: ReactKeyboardEvent<HTMLDivElement>) {
    if (e.key !== 'Tab') return;
    const list = Array.from(e.currentTarget.querySelectorAll<HTMLElement>('input,button:not([disabled]),a[href]'));
    if (!list.length) return;
    const first = list[0];
    const last = list[list.length - 1];
    if (e.shiftKey && document.activeElement === first) {
      e.preventDefault();
      last.focus();
    } else if (!e.shiftKey && document.activeElement === last) {
      e.preventDefault();
      first.focus();
    }
  }

  const run = useCallback(async (term: string) => {
    const my = ++seq.current;
    setBusy(true);
    setError('');
    try {
      const res = await api(`/search?q=${encodeURIComponent(term)}`);
      if (my === seq.current) setGroups(res.data?.groups || []);
    } catch (err: unknown) {
      if (my === seq.current) setError(err instanceof Error ? err.message : 'Search failed');
    } finally {
      if (my === seq.current) setBusy(false);
    }
  }, []);

  useEffect(() => {
    const term = q.trim();
    if (!open || term.length < 2) {
      setGroups([]);
      return;
    }
    const t = setTimeout(() => void run(term), 250);
    return () => clearTimeout(t);
  }, [q, open, run]);

  return (
    <>
      <button type="button" className="bell" aria-label="Search (Ctrl+K)" title="Search (Ctrl+K)" onClick={() => setOpen(true)}>
        <span className="bell-ico" aria-hidden>
          <svg viewBox="0 0 24 24" width="17" height="17" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
            <circle cx="11" cy="11" r="7" />
            <path d="m20 20-3.5-3.5" />
          </svg>
        </span>
        <span className="bell-label">Search</span>
      </button>
      {open ? (
        <div
          role="dialog"
          aria-modal="true"
          aria-label="Search"
          onKeyDown={keepTabInside}
          style={{ position: 'fixed', inset: 0, background: 'rgba(0,0,0,.4)', zIndex: 1000, display: 'flex', justifyContent: 'center', alignItems: 'flex-start', paddingTop: '10vh' }}
          onClick={() => setOpen(false)}
        >
          <div className="card" style={{ width: 'min(560px, 94vw)', maxHeight: '70vh', overflow: 'auto' }} onClick={(e) => e.stopPropagation()}>
            <input
              ref={inputRef}
              value={q}
              maxLength={80}
              placeholder="Search products, customers, suppliers, invoices"
              aria-label="Search everything"
              style={{ width: '100%' }}
              onChange={(e) => setQ(e.target.value)}
            />
            {error ? <p style={{ color: '#b91c1c' }}>{error}</p> : null}
            {busy ? <p className="muted">Searching…</p> : null}
            {!busy && q.trim().length >= 2 && !error && groups.length === 0 ? (
              <p className="muted">Nothing found for “{q.trim()}”.</p>
            ) : null}
            {groups.map((g) => (
              <div key={g.key}>
                <h3 style={{ marginBottom: 4 }}>{g.label}</h3>
                <ul style={{ listStyle: 'none', padding: 0, margin: 0 }}>
                  {g.items.map((it) => (
                    <li key={it.id}>
                      <button
                        type="button"
                        style={{ width: '100%', display: 'flex', gap: 6, justifyContent: 'flex-start', alignItems: 'baseline', textAlign: 'left' }}
                        onClick={() => {
                          setOpen(false);
                          router.push(it.href);
                        }}
                      >
                        <strong>{it.title}</strong>
                        {it.subtitle ? <span className="muted"> · {it.subtitle}</span> : null}
                      </button>
                    </li>
                  ))}
                </ul>
              </div>
            ))}
            <p className="muted">Esc closes. Results only include what your role may open.</p>
          </div>
        </div>
      ) : null}
    </>
  );
}
