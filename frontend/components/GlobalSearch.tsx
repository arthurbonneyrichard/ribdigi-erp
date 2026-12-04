'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import { useRouter } from 'next/navigation';
import { api } from '../lib/api';
import DeskIcon from './DeskIcon';
import { getPrefetched } from '../lib/prefetchCache';
import { isCustomerCompany } from './PlatformUi';

type Hit = { id: string; title: string; subtitle?: string; href: string };
type Group = { key: string; label: string; items: Hit[] };

type Company = { id: string; slug?: string; company_name?: string; status?: string };

/** The software owner has no stock or invoices to look through: they look for a company. */
async function companyHits(term: string): Promise<Group[]> {
  const res = await getPrefetched('/tenants');
  const needle = term.toLowerCase();
  const items = ((res.data || []) as Company[])
    .filter(isCustomerCompany)
    .filter((row) => `${row.company_name || ''} ${row.slug || ''}`.toLowerCase().includes(needle))
    .slice(0, 8)
    .map((row) => ({
      id: row.id,
      title: row.company_name || row.slug || row.id,
      subtitle: [row.slug, row.status].filter(Boolean).join(' · '),
      href: `/platform/tenants?q=${encodeURIComponent(row.slug || '')}`,
    }));
  return items.length ? [{ key: 'companies', label: 'Companies', items }] : [];
}

/** Ctrl/Cmd+K search over what the user may see. `platform` is the software owner console. */
export default function GlobalSearch({ platform = false }: { platform?: boolean }) {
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
    if (open) setTimeout(() => inputRef.current?.focus(), 0);
    else {
      setQ('');
      setGroups([]);
      setError('');
    }
  }, [open]);

  const run = useCallback(async (term: string) => {
    const my = ++seq.current;
    setBusy(true);
    setError('');
    try {
      const found: Group[] = platform
        ? await companyHits(term)
        : (await api(`/search?q=${encodeURIComponent(term)}`)).data?.groups || [];
      if (my === seq.current) setGroups(found);
    } catch (err: unknown) {
      if (my === seq.current) setError(err instanceof Error ? err.message : 'Search failed');
    } finally {
      if (my === seq.current) setBusy(false);
    }
  }, [platform]);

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
      <button type="button" className="logout-btn" aria-label="Search (Ctrl+K)" title="Search (Ctrl+K)" onClick={() => setOpen(true)}>
        <DeskIcon name="search" size={16} />
        <span className="logout-label">Search</span>
      </button>
      {open ? (
        <div
          role="dialog"
          aria-modal="true"
          aria-label="Search"
          style={{ position: 'fixed', inset: 0, background: 'rgba(0,0,0,.4)', zIndex: 1000, display: 'flex', justifyContent: 'center', alignItems: 'flex-start', paddingTop: '10vh' }}
          onClick={() => setOpen(false)}
        >
          <div className="card" style={{ width: 'min(560px, 94vw)', maxHeight: '70vh', overflow: 'auto' }} onClick={(e) => e.stopPropagation()}>
            <input
              ref={inputRef}
              value={q}
              maxLength={80}
              placeholder={platform ? 'Search companies by name or slug' : 'Search products, customers, suppliers, invoices'}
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
                          if (platform) {
                            const slug = new URL(it.href, window.location.origin).searchParams.get('q');
                            window.dispatchEvent(new CustomEvent('ribdigi:company-search', { detail: slug }));
                          }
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
