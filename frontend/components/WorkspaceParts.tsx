'use client';

/**
 * Look-only pieces of the workspace dashboards: the headline counts, the section titles and the
 * round "open" button of a notched card. No data is fetched here; each desk passes its own.
 */

import Link from 'next/link';
import type { ReactNode } from 'react';

export type WorkCount = {
  n: number | string;
  name: string;
  tag: string;
  tone?: 'warn' | 'bad' | 'good';
  href?: string;
};

/** The round "open" button in a card's cut corner. The whole card is the link. */
export function OpenArrow() {
  return (
    <span className="ws-go" aria-hidden="true">
      <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
        <path d="M7 17 17 7M9 7h8v8" />
      </svg>
    </span>
  );
}

export function WorkCounts({ items }: { items: WorkCount[] }) {
  if (!items.length) return null;
  return (
    <div className="ws-counts">
      {items.map((c) => {
        const body = (
          <>
            <b>{c.n}</b>
            <span>
              <em className={c.tone ? `is-${c.tone}` : undefined}>{c.tag}</em>
              {c.name}
            </span>
          </>
        );
        return c.href ? (
          <Link className="ws-count" key={c.name} href={c.href}>{body}</Link>
        ) : (
          <div className="ws-count" key={c.name}>{body}</div>
        );
      })}
    </div>
  );
}

export function SectionTitle({ children }: { children: ReactNode }) {
  return <h2 className="ws-section">{children}</h2>;
}
