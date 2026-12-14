'use client';

import PageCrash from '../components/PageCrash';

export default function GlobalError({ error, reset }: { error: Error & { digest?: string }; reset: () => void }) {
  return (
    <html lang="en">
      <body style={{ margin: 0, padding: 12, background: '#F5F7EC', fontFamily: '"Segoe UI", Arial, sans-serif' }}>
        <PageCrash reference={error.digest} onRetry={reset} publicPage />
      </body>
    </html>
  );
}
