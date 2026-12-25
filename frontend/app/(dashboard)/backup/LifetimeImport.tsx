'use client';

/**
 * Move a company that ran on its own computer (Ribdigi ERP Lifetime) onto this server.
 * The file comes from the app: Window menu, "Move my data to the Ribdigi server". It can only go into a company that has
 * no records yet. First "Check file" (changes nothing), then "Import".
 */
import { useState } from 'react';
import { api } from '../../../lib/api';

export default function LifetimeImport() {
  const [file, setFile] = useState<File | null>(null);
  const [password, setPassword] = useState('');
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');
  const [counts, setCounts] = useState<Record<string, number> | null>(null);
  const [checked, setChecked] = useState(false);

  async function run(apply: boolean) {
    if (!file) return;
    setBusy(apply ? 'import' : 'check');
    setError('');
    setMessage('');
    try {
      const form = new FormData();
      form.append('file', file);
      form.append('password', password);
      form.append('apply', apply ? 'true' : 'false');
      const r = await api('/backup/import-lifetime', { method: 'POST', body: form });
      const d = r?.data || {};
      setCounts(d.record_counts || d.restored || null);
      if (apply) {
        setMessage(`Imported ${d.source_company ? `"${d.source_company}"` : 'your data'}. Check your products, customers and reports now. Create your staff sign-ins again under Users.`);
        setChecked(false);
        setPassword('');
      } else {
        setChecked(true);
        setMessage('The file is good. Nothing has been changed yet. Press Import to bring the data in.');
      }
    } catch (err: any) {
      setChecked(false);
      setError(err?.message || 'Could not read the file.');
    } finally {
      setBusy('');
    }
  }

  const shown = counts ? Object.entries(counts).filter(([, n]) => n > 0) : [];
  return (
    <div className="backup-ui-card" aria-label="Import from Ribdigi ERP Lifetime">
      <h2>Move a Lifetime company here</h2>
      <p className="muted">
        Were you using Ribdigi ERP Lifetime on your own computer? In that app open the Window menu, choose &quot;Move my data to the Ribdigi server&quot;,
        and save the file. Upload it here. This only works in a company that has no products, sales or journals yet. People who sign in are not moved.
      </p>
      {error ? <p className="erp-banner err" role="alert">{error}</p> : null}
      {message ? <p className="erp-banner ok" role="status">{message}</p> : null}
      <label>
        Export file
        <input
          type="file"
          accept=".ribdigi-export"
          aria-label="Lifetime export file"
          onChange={(e) => {
            setFile(e.target.files?.[0] || null);
            setChecked(false);
            setCounts(null);
          }}
        />
      </label>
      <label>
        File password
        <input type="password" aria-label="Lifetime export password" value={password} autoComplete="off" onChange={(e) => { setPassword(e.target.value); setChecked(false); }} />
      </label>
      {shown.length ? (
        <ul className="muted" aria-label="What is in the file">
          {shown.map(([name, n]) => (
            <li key={name}>{name.replace(/_/g, ' ')}: {n}</li>
          ))}
        </ul>
      ) : null}
      <div className="backup-ui-row-actions">
        <button type="button" disabled={!file || !password || !!busy} onClick={() => run(false)} aria-label="Check lifetime export file">
          {busy === 'check' ? 'Checking…' : 'Check file'}
        </button>
        <button type="button" className="btn-ok" disabled={!checked || !!busy} onClick={() => run(true)} aria-label="Import lifetime export">
          {busy === 'import' ? 'Importing…' : 'Import'}
        </button>
      </div>
    </div>
  );
}
