'use client';

/**
 * Owner console: the newest Windows installer of each product, for download. Uploading a new one replaces the old one,
 * so only the latest is ever kept. Keep your own copy too: the server's media folder is not part of company backups.
 */
import { useCallback, useEffect, useState } from 'react';
import { api } from '../../../../lib/api';
import { downloadAttachment } from '../../../../lib/attachments';
import { formatWhen } from '../../../../lib/format';

type Item = { product: string; label: string; available: boolean; filename?: string | null; version?: string | null; size_bytes?: number | null; sha256?: string | null; uploaded_at?: string | null };

const mb = (n?: number | null) => (n ? `${(n / 1048576).toFixed(1)} MB` : '');

export default function Installers() {
  const [items, setItems] = useState<Item[]>([]);
  const [versions, setVersions] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');

  const load = useCallback(async () => {
    try {
      const r = await api('/platform/software');
      setItems(Array.isArray(r?.data) ? r.data : []);
    } catch (err: any) {
      setError(err?.message || 'Could not load the installers');
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  async function upload(product: string, file: File) {
    setBusy(product);
    setError('');
    setMessage('');
    try {
      const form = new FormData();
      form.append('file', file);
      form.append('version', (versions[product] || '').trim());
      const r = await api(`/platform/software/${product}`, { method: 'POST', body: form });
      setMessage(r?.message || 'Saved');
      await load();
    } catch (err: any) {
      setError(err?.message || 'Could not upload the installer');
    } finally {
      setBusy('');
    }
  }

  return (
    <div className="plat-panel">
      <div className="plat-panel-head"><h2>Installers (latest only)</h2></div>
      <p className="muted">Download the newest installer of each product here. Uploading a new file replaces the old one. Keep your own copy as well.</p>
      {error ? <p className="erp-banner err" role="alert">{error}</p> : null}
      {message ? <p className="erp-banner ok" role="status">{message}</p> : null}
      <div className="plat-table-wrap">
        <table className="table">
          <thead>
            <tr>
              <th scope="col">Product</th>
              <th scope="col">Installer</th>
              <th scope="col">Uploaded</th>
              <th scope="col">Action</th>
            </tr>
          </thead>
          <tbody>
            {items.map((it) => (
              <tr key={it.product}>
                <td className="plat-co">{it.label}</td>
                <td>
                  {it.available ? (
                    <>
                      {it.filename}{it.version ? ` (version ${it.version})` : ''}, {mb(it.size_bytes)}
                      <div className="muted" title={it.sha256 || ''}>SHA-256 {it.sha256?.slice(0, 16)}…</div>
                    </>
                  ) : (
                    <span className="muted">Nothing uploaded yet</span>
                  )}
                </td>
                <td>{it.available ? formatWhen(it.uploaded_at) : <span className="muted">—</span>}</td>
                <td>
                  <div className="plat-stack">
                    {it.available ? (
                      <button type="button" className="btn-ok" disabled={!!busy} aria-label={`Download ${it.label} installer`} onClick={() => downloadAttachment(`/platform/software/${it.product}/download`, it.filename || 'installer.exe').catch((e: any) => setError(e?.message || 'Download failed'))}>
                        Download
                      </button>
                    ) : null}
                    <input aria-label={`Version of ${it.label}`} placeholder="Version, e.g. 0.2.0" maxLength={40} value={versions[it.product] || ''} onChange={(e) => setVersions({ ...versions, [it.product]: e.target.value })} />
                    <label>
                      {busy === it.product ? 'Uploading…' : it.available ? 'Replace with a newer installer' : 'Upload installer'}
                      <input type="file" accept=".exe" disabled={!!busy} aria-label={`Upload ${it.label} installer`} onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ''; if (f) void upload(it.product, f); }} />
                    </label>
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
