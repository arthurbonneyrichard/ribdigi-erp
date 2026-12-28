'use client';

import { useEffect, useState } from 'react';
import { api } from './api';

export type LocalCompany = { code: string; name: string };

let cached: LocalCompany | null | undefined; // undefined = not asked yet

/**
 * On a Lifetime computer (one company per computer) the sign-in pages do not ask for the company code: the data service says
 * which company it holds and the page sends that code itself. On the hosted service, or when unsure, this stays null and the
 * company code field shows as always.
 */
export function useLocalCompany(): LocalCompany | null {
  const [company, setCompany] = useState<LocalCompany | null>(cached ?? null);
  useEffect(() => {
    if (cached !== undefined) {
      setCompany(cached);
      return;
    }
    let live = true;
    api('/public/licence/local-edition', { errorDialog: false })
      .then((r) => {
        const d = r?.data;
        cached = d?.local === true && typeof d.company_code === 'string' && d.company_code ? { code: d.company_code, name: String(d.company_name || '') } : null;
      })
      .catch(() => {
        cached = null; // older service or offline: keep the field
      })
      .finally(() => {
        if (live) setCompany(cached ?? null);
      });
    return () => {
      live = false;
    };
  }, []);
  return company;
}
