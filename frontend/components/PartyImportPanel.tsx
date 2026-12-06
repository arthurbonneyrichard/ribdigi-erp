'use client';

import { useCallback, useEffect, useState } from 'react';
import { api, apiFetch } from '../lib/api';
import { downloadAttachment } from '../lib/attachments';
import { formatWhen } from '../lib/format';
import { getMe } from '../lib/meCache';

type Row = { row: number; name: string; errors: string[]; warnings: string[] };
type Report = {
  headers: string[]; columns: Record<string, string>; ignored_columns: string[];
  total: number; ready: number; with_errors: number; possible_duplicates: number;
  can_import: boolean; rows: Row[];
};
type Batch = {
  id: string; filename: string; status: string; created_count: number; skipped_count: number;
  created_at: string; by: string | null; undone_by: string | null; undo_reason: string | null;
};

const FIELD_LABEL: Record<string, string> = {
  name: 'Name', code: 'Code', email: 'Email', phone: 'Phone', address: 'Address', category: 'Category',
  profile_type: 'Type', status: 'Status', credit_limit: 'Credit limit',
  payment_terms_days: 'Payment days', customer_group: 'Customer group',
};

// A spreadsheet runs cells that start with these as formulas.
function csvCell(value: string): string {
  const safe = /^[=+\-@\t\r]/.test(value) ? `'${value}` : value;
  return `"${safe.replace(/"/g, '""')}"`;
}

export default function PartyImportPanel({ kind, onChanged }: { kind: 'customer' | 'supplier'; onChanged?: () => void }) {
  const base = `/imports/${kind}s`;
  const module = kind === 'customer' ? 'sales' : 'purchasing';
  const [allowed, setAllowed] = useState(false);
  const [open, setOpen] = useState(false);
  const [file, setFile] = useState<File | null>(null);
  const [inputKey, setInputKey] = useState(0);
  const [countryCode, setCountryCode] = useState('');
  const [mapping, setMapping] = useState<Record<string, string>>({});
  const [includeDuplicates, setIncludeDuplicates] = useState(false);
  const [report, setReport] = useState<Report | null>(null);
  const [stale, setStale] = useState(false);
  const [batches, setBatches] = useState<Batch[]>([]);
  const [reason, setReason] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');

  useEffect(() => {
    getMe()
      .then((r) => {
        const grants = (r.data?.permissions || {}) as Record<string, string[]>;
        setAllowed([...(grants[module] || []), ...(grants['*'] || [])].some((x) => x === 'write' || x === '*'));
      })
      .catch(() => setAllowed(false));
  }, [module]);

  const loadHistory = useCallback(async () => {
    const res = await api(`${base}/batches`);
    setBatches(res.data?.items || []);
  }, [base]);

  useEffect(() => {
    if (allowed && open) loadHistory().catch((e) => setError(e.message));
  }, [allowed, open, loadHistory]);

  async function send(dryRun: boolean) {
    if (!file) return;
    setBusy(true);
    setError('');
    setMessage('');
    try {
      const form = new FormData();
      form.append('file', file);
      if (countryCode.trim()) form.append('country_code', countryCode.trim());
      if (Object.keys(mapping).length) form.append('mapping', JSON.stringify(mapping));
      const res = await apiFetch(`${base}?dry_run=${dryRun}&include_duplicates=${includeDuplicates}`, {
        method: 'POST',
        body: form,
      });
      const body = await res.json().catch(() => ({}));
      if (!res.ok) {
        const detail = body.detail;
        throw new Error(typeof detail === 'string' ? detail : detail?.message || detail?.[0]?.msg || 'That did not work.');
      }
      if (dryRun) {
        setReport(body.data);
        setStale(false);
      } else {
        setMessage(`Imported ${body.data.created_count}. Skipped ${body.data.skipped_count}.`);
        setReport(null);
        setFile(null);
        setInputKey((k) => k + 1); // clears the chosen file name too
        setMapping({});
        await loadHistory();
        onChanged?.();
      }
    } catch (e: any) {
      setError(e?.message || 'That did not work.');
    } finally {
      setBusy(false);
    }
  }

  async function undo(batch: Batch) {
    setBusy(true);
    setError('');
    setMessage('');
    try {
      const res = await apiFetch(`${base}/batches/${batch.id}/undo`, {
        method: 'POST',
        body: JSON.stringify({ reason: reason.trim() }),
      });
      const body = await res.json().catch(() => ({}));
      if (!res.ok) {
        const detail = body.detail;
        const used = (detail?.records || []).slice(0, 5).map((r: any) => `${r.name} (${r.why.join(', ')})`).join('; ');
        throw new Error(typeof detail === 'string' ? detail : `${detail?.message || 'Undo failed.'} ${used}`);
      }
      setMessage(`Removed the ${batch.created_count} record(s) from ${batch.filename}.`);
      setReason('');
      await loadHistory();
      onChanged?.();
    } catch (e: any) {
      setError(e?.message || 'That did not work.');
    } finally {
      setBusy(false);
    }
  }

  async function template(format: 'csv' | 'xlsx') {
    setError('');
    try {
      await downloadAttachment(`${base}/template?format=${format}`, `${kind}s-import-template.${format}`);
    } catch (e: any) {
      setError(e?.message || 'Download failed.');
    }
  }

  function downloadProblems() {
    if (!report) return;
    const lines = [['Row', 'Name', 'Problem', 'Possible duplicate'].join(',')];
    for (const r of report.rows.filter((x) => x.errors.length || x.warnings.length)) {
      lines.push([String(r.row), r.name, r.errors.join('; '), r.warnings.join('; ')].map(csvCell).join(','));
    }
    const url = URL.createObjectURL(new Blob([lines.join('\r\n')], { type: 'text/csv;charset=utf-8' }));
    const link = document.createElement('a');
    link.href = url;
    link.download = `${kind}-import-problems.csv`;
    link.click();
    URL.revokeObjectURL(url);
  }

  if (!allowed) return null;

  const issues = report ? report.rows.filter((r) => r.errors.length || r.warnings.length) : [];
  const willImport = report ? report.ready + (includeDuplicates ? report.possible_duplicates : 0) : 0;

  return (
    <section className="card" aria-label={`Import ${kind}s`}>
      <button type="button" onClick={() => setOpen((o) => !o)} aria-expanded={open}>
        {open ? 'Close import' : `Import ${kind}s from a file`}
      </button>
      {open && (
        <>
          <p className="muted">
            Use a CSV or Excel file with one {kind} per row. Check it first; nothing is saved until you import.
            Balances are not imported: enter opening balances in Accounting.
          </p>
          {error && <p role="alert" style={{ color: 'var(--danger, #b42318)' }}>{error}</p>}
          {message && <p role="status">{message}</p>}
          <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8, alignItems: 'center' }}>
            <button type="button" onClick={() => void template('xlsx')}>Excel template</button>
            <button type="button" onClick={() => void template('csv')}>CSV template</button>
            <input
              key={inputKey}
              type="file"
              accept=".csv,.xlsx"
              aria-label={`${kind} import file`}
              onChange={(e) => { setFile(e.target.files?.[0] || null); setReport(null); setMapping({}); }}
            />
            <input
              value={countryCode}
              onChange={(e) => { setCountryCode(e.target.value); setStale(true); }}
              placeholder="Country code, e.g. +233"
              aria-label="Default country code for phone numbers"
              maxLength={5}
              style={{ maxWidth: 200 }}
            />
            <button type="button" className="btn-primary" onClick={() => void send(true)} disabled={busy || !file}>
              Check file
            </button>
          </div>

          {report && (
            <div>
              <p>
                {report.total} row(s): {report.ready} ready, {report.possible_duplicates} possible duplicate(s),{' '}
                {report.with_errors} with errors.
              </p>
              <details>
                <summary>
                  Columns{report.ignored_columns.length ? ` (not used: ${report.ignored_columns.join(', ')})` : ''}
                </summary>
                <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8 }}>
                  {Object.entries(FIELD_LABEL)
                    .filter(([field]) => kind === 'customer' || field !== 'customer_group')
                    .map(([field, label]) => (
                      <label key={field}>
                        {label}
                        <select
                          value={mapping[field] ?? report.columns[field] ?? ''}
                          aria-label={`Column for ${label}`}
                          onChange={(e) => { setMapping({ ...mapping, [field]: e.target.value }); setStale(true); }}
                        >
                          <option value="">Not in file</option>
                          {report.headers.filter(Boolean).map((h, i) => <option key={`${h}-${i}`} value={h}>{h}</option>)}
                        </select>
                      </label>
                    ))}
                </div>
              </details>
              {issues.length > 0 && (
                <>
                  <table className="table compact">
                    <thead><tr><th>Row</th><th>Name</th><th>What to look at</th></tr></thead>
                    <tbody>
                      {issues.slice(0, 100).map((r) => (
                        <tr key={r.row}>
                          <td>{r.row}</td>
                          <td>{r.name}</td>
                          <td>{[...r.errors.map((x) => `Error: ${x}`), ...r.warnings.map((x) => `Possible duplicate: ${x}`)].join('. ')}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                  <button type="button" onClick={downloadProblems}>
                    Download all {issues.length} row(s) to fix
                  </button>
                </>
              )}
              {report.possible_duplicates > 0 && (
                <label>
                  <input type="checkbox" checked={includeDuplicates} onChange={(e) => setIncludeDuplicates(e.target.checked)} />{' '}
                  Also import the possible duplicates
                </label>
              )}
              {stale && <p role="status">You changed a setting. Check the file again.</p>}
              {!report.can_import && <p>Fix the rows with errors, then check the file again. Nothing is imported while any row has an error.</p>}
              <button
                type="button"
                className="btn-ok"
                onClick={() => void send(false)}
                disabled={busy || stale || !report.can_import || willImport === 0}
              >
                Import {willImport} {kind}(s)
              </button>
            </div>
          )}

          {batches.length > 0 && (
            <>
              <h3>Past imports</h3>
              <input
                value={reason}
                onChange={(e) => setReason(e.target.value)}
                placeholder="Reason for undoing"
                aria-label="Import undo reason"
                maxLength={500}
              />
              <table className="table compact">
                <thead><tr><th>When</th><th>File</th><th>Added</th><th>By</th><th>State</th><th /></tr></thead>
                <tbody>
                  {batches.map((b) => (
                    <tr key={b.id}>
                      <td>{formatWhen(b.created_at)}</td>
                      <td>{b.filename}</td>
                      <td>{b.created_count}{b.skipped_count ? ` (${b.skipped_count} skipped)` : ''}</td>
                      <td>{b.by || ''}</td>
                      <td>{b.status === 'undone' ? `Undone by ${b.undone_by || 'staff'}: ${b.undo_reason}` : 'Imported'}</td>
                      <td>
                        {b.status === 'committed' && (
                          <button type="button" className="btn-danger" disabled={busy || reason.trim().length < 3}
                            onClick={() => void undo(b)} aria-label={`Undo import ${b.filename}`}>
                            Undo
                          </button>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </>
          )}
        </>
      )}
    </section>
  );
}
