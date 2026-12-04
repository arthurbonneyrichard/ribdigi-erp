'use client';

import { useEffect, useState } from 'react';
import { api } from './api';

/**
 * Whether this sign-in may record a supplier payment. Asked before "I bought these" saves anything,
 * so goods are never received by someone whose payment would then be refused without being told.
 * `canPay` stays null while checking, and if the check fails.
 */
export function useCanPaySuppliers() {
  const [canPay, setCanPay] = useState<boolean | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    let live = true;
    api('/me')
      .then((res) => live && setCanPay(Boolean(res?.data?.can_pay_suppliers)))
      .catch(() => live && setFailed(true));
    return () => {
      live = false;
    };
  }, []);
  return { canPay, failed };
}

export const CANNOT_PAY_NOTICE =
  'Your sign-in cannot record supplier payments. Nothing has been saved yet. You can receive the goods into stock and leave the money owing for someone who can pay.';
export const CHECK_FAILED_NOTICE = 'Could not check whether you can record the payment. Close this and try again.';
