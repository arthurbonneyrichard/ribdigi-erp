'use client';

import { Suspense } from 'react';
import DesktopSyncBadge from '../../components/DesktopSyncBadge';
import DesktopSyncBridge from '../../components/DesktopSyncBridge';
import ErrorCenter from '../../components/ErrorCenter';
import ReceiptPrinterHost from '../../components/ReceiptPrinter';
import Shell from '../../components/Shell';
import './workspace.css';
import './ease.css';

/**
 * Shared chrome for every signed-in dashboard page.
 * This layout stays mounted while navigating between dashboard routes
 * (Platform → Staff, Dashboard → Inventory, etc.), so the sidebar stays static.
 */
export default function DashboardLayout({ children }: { children: React.ReactNode }) {
  return (
    <Suspense fallback={<div className="page-skeleton" role="status" aria-live="polite"><div className="page-skeleton-progress" /><p className="muted">Loading workspace…</p></div>}>
      <Shell>{children}</Shell>
      <ReceiptPrinterHost />
      <ErrorCenter />
      <DesktopSyncBridge />
      <DesktopSyncBadge />
    </Suspense>
  );
}
