'use client';

import PageCrash from '../components/PageCrash';

export default function AppError({ error, reset }: { error: Error & { digest?: string }; reset: () => void }) {
  return <PageCrash reference={error.digest} onRetry={reset} publicPage />;
}
