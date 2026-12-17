'use client';

import Link from 'next/link';
import { useEffect, useState } from 'react';
import FormModal from './FormModal';
import { UPGRADE_EVENT, type LockedFeature, type UpgradeAsk } from '../lib/packageLocks';
import './package-upgrade.css';

export const PACKAGES_HREF = '/company/billing#packages';

function NextStep({ canBuy, className, onPick }: { canBuy: boolean; className: string; onPick?: () => void }) {
  return canBuy ? (
    <Link href={PACKAGES_HREF} className={className} onClick={onPick}>
      See packages and upgrade
    </Link>
  ) : (
    <span className="pkg-ask">Ask your company administrator to upgrade.</span>
  );
}

/** In place of a screen the package does not include. */
export function PackageLockedPage({ lock, canBuy, home }: { lock: LockedFeature; canBuy: boolean; home: string }) {
  return (
    <section className="card pkg-locked" aria-labelledby="pkg-locked-title">
      <p className="pkg-kicker">Not in your package</p>
      <h2 id="pkg-locked-title">{lock.label}</h2>
      <p>
        This is part of the <strong>{lock.upgrade_to_name}</strong> package. Your records are safe; upgrading opens
        this screen.
      </p>
      <div className="pkg-actions">
        <NextStep canBuy={canBuy} className="pkg-btn" />
        <Link href={home}>Back to the dashboard</Link>
      </div>
    </section>
  );
}

/** Above a screen that stays readable, or where only one part needs a higher package. */
export function PackageBanner({ lock, canBuy }: { lock: LockedFeature; canBuy: boolean }) {
  return (
    <div className="pkg-banner no-print" role="status">
      <span>
        <strong>{lock.label}:</strong>{' '}
        {lock.page === 'partial'
          ? `needs the ${lock.upgrade_to_name} package.`
          : `needs the ${lock.upgrade_to_name} package. You can view what you already have, but not add or change it.`}
      </span>
      <NextStep canBuy={canBuy} className="pkg-link" />
    </div>
  );
}

/** Appears when something the person tried to do was refused by the package. */
export function PackageUpgradeDialog({ canBuy }: { canBuy: boolean }) {
  const [ask, setAsk] = useState<UpgradeAsk | null>(null);

  useEffect(() => {
    const show = (event: Event) => setAsk((event as CustomEvent<UpgradeAsk>).detail);
    window.addEventListener(UPGRADE_EVENT, show);
    return () => window.removeEventListener(UPGRADE_EVENT, show);
  }, []);

  if (!ask) return null;
  return (
    <FormModal title={`Upgrade to ${ask.upgrade_to_name}`} onClose={() => setAsk(null)} headerClose>
      <div className="pkg-dialog">
        <p>{ask.message}</p>
        <div className="pkg-actions">
          <NextStep canBuy={canBuy} className="pkg-btn" onPick={() => setAsk(null)} />
        </div>
      </div>
    </FormModal>
  );
}
