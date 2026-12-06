'use client';

/** Owner console: what a company loses and gains on the package chosen, before it is assigned. */
import { useEffect, useState } from 'react';
import { api } from '../lib/api';
import './package-upgrade.css';

type Preview = {
  loses: { key: string; label: string; mode: string; in_use: boolean }[];
  gains: { key: string; label: string }[];
};

export default function PackagePreview({ slug, packageCode }: { slug: string; packageCode: string }) {
  const [preview, setPreview] = useState<Preview | null>(null);

  useEffect(() => {
    let live = true;
    setPreview(null);
    api(`/platform/tenants/${encodeURIComponent(slug)}/package-preview?package_code=${encodeURIComponent(packageCode)}`)
      .then((res) => {
        if (live) setPreview(res.data || null);
      })
      .catch(() => undefined);
    return () => {
      live = false;
    };
  }, [slug, packageCode]);

  if (!preview || (!preview.loses.length && !preview.gains.length)) return null;
  return (
    <div className="pkg-preview" role="status">
      {preview.loses.length ? (
        <>
          <strong>This company will lose:</strong>
          <ul>
            {preview.loses.map((f) => (
              <li key={f.key}>
                {f.label}
                {f.in_use ? <em> (in use now)</em> : null}
              </li>
            ))}
          </ul>
          <p>Records stay. Stores allowed do not change.</p>
        </>
      ) : null}
      {preview.gains.length ? (
        <p>
          <strong>It gains:</strong> {preview.gains.map((f) => f.label).join(', ')}.
        </p>
      ) : null}
    </div>
  );
}
