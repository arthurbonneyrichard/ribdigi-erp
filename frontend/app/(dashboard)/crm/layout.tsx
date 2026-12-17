import type { ReactNode } from 'react';
import '../platform/platform-ui.css';
import './crm.css';

/** Ribdigi House CRM uses the software owner console styling. */
export default function CrmLayout({ children }: { children: ReactNode }) {
  return <>{children}</>;
}
