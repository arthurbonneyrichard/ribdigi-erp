'use client';

/**
 * One QR code per table. A guest scans it, orders from their phone, and the order waits on the
 * Orders board until staff send it to the kitchen.
 */

import { useState } from 'react';
import { api } from '../lib/api';

type TableCode = { id: string; code: string; url: string; qr: string };

function escapeHtml(text: string) {
  return text.replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[c] as string);
}

export default function RestaurantTableCodes() {
  const [data, setData] = useState<{ ordering_open: boolean; company_name: string; tables: TableCode[] } | null>(null);
  const [error, setError] = useState('');

  async function load() {
    setError('');
    try {
      const res = await api('/restaurant/tables/qr');
      setData(res.data);
    } catch (err: any) {
      setError(err?.message || 'Could not load the table codes');
    }
  }

  function print(rows: TableCode[]) {
    const sheet = window.open('', '_blank', 'width=800,height=900');
    if (!sheet) {
      setError('Allow this page to open a window, then press print again.');
      return;
    }
    const name = escapeHtml(data?.company_name || '');
    sheet.document.write(
      `<!doctype html><title>Table codes</title><style>body{font-family:Arial,sans-serif;margin:0;display:grid;grid-template-columns:1fr 1fr}` +
        `.c{text-align:center;padding:24px;border:1px dashed #999;break-inside:avoid}img{width:220px;height:220px}h2{margin:0 0 6px;font-size:18px}b{font-size:28px;display:block}</style>` +
        rows
          .map(
            (t) =>
              `<div class="c"><h2>${name}</h2><b>Table ${escapeHtml(t.code)}</b><img src="${t.qr}" alt=""><div>Scan to see the menu and order</div></div>`,
          )
          .join(''),
    );
    sheet.document.close();
    sheet.focus();
    window.setTimeout(() => sheet.print(), 300);
  }

  return (
    <details className="rd-panel rd-domain" onToggle={(e) => (e.currentTarget.open && !data ? void load() : undefined)}>
      <summary>
        <strong>Order from the table</strong>
        <span>QR codes to put on each table</span>
      </summary>
      <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
        <p className="rd-hint-line">
          Guests scan the code and order from their phone. The order shows on the Orders board and nothing is cooked until a member
          of staff sends it to the kitchen. They pay as usual.
        </p>
        {data && !data.ordering_open ? (
          <p className="rd-hint-line rd-warn-text" role="status">
            Online orders are switched off, so these codes will not take orders. Turn online orders on first.
          </p>
        ) : null}
        {error ? <p role="alert">{error}</p> : null}
        {data?.tables.length ? (
          <>
            <button type="button" aria-label="Print all table codes" onClick={() => print(data.tables)}>
              Print all codes
            </button>
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill,minmax(150px,1fr))', gap: 12 }}>
              {data.tables.map((t) => (
                <figure key={t.id} style={{ margin: 0, padding: 10, textAlign: 'center', border: '1px solid var(--line, #D4E5C4)', borderRadius: 12, background: '#fff', color: '#10211b' }}>
                  {/* eslint-disable-next-line @next/next/no-img-element */}
                  <img src={t.qr} alt={`QR code for table ${t.code}`} style={{ width: '100%', maxWidth: 160 }} />
                  <figcaption>
                    <strong>Table {t.code}</strong>
                  </figcaption>
                  <button type="button" aria-label={`Print code for table ${t.code}`} onClick={() => print([t])}>
                    Print
                  </button>
                </figure>
              ))}
            </div>
          </>
        ) : data ? (
          <p className="rd-hint-line">Add your tables first.</p>
        ) : null}
      </div>
    </details>
  );
}
