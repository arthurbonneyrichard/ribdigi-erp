import { headers } from 'next/headers';
import UmamiScript from '../components/UmamiScript';
import CookieConsent from '../components/CookieConsent';
import './globals.css';

export const viewport = {
  width: 'device-width',
  initialScale: 1,
  viewportFit: 'cover',
  themeColor: '#4AB012',
};

export const metadata = {
  metadataBase: new URL('https://erp.ribdigihouse.com'),
  title: 'RIBDIGI ERP',
  description: 'One System. Total Business Control. A Ribdigi House Product.',
  applicationName: 'RIBDIGI ERP',
  icons: {
    icon: [
      { url: '/favicon.ico', sizes: 'any' },
      { url: '/icon.png', type: 'image/png' },
    ],
    apple: [{ url: '/apple-icon.png', sizes: '180x180', type: 'image/png' }],
  },
  openGraph: {
    title: 'RIBDIGI ERP',
    description: 'One System. Total Business Control. A Ribdigi House Product.',
    siteName: 'RIBDIGI ERP',
    images: [{ url: '/brand/logo-full.png', alt: 'RIBDIGI ERP — One System. Total Business Control.' }],
    type: 'website',
  },
  twitter: {
    card: 'summary_large_image',
    title: 'RIBDIGI ERP',
    description: 'One System. Total Business Control. A Ribdigi House Product.',
    images: ['/brand/logo-full.png'],
  },
};

// Runs before paint to avoid a flash of the wrong theme.
// Prefer the active signed-in user's scoped key; signed out, use the last theme shown on this device; otherwise light.
const themeInit = `(function(){try{var uid=localStorage.getItem('ribdigi.theme.userId');var c=uid?localStorage.getItem('ribdigi.theme.'+uid):localStorage.getItem('ribdigi.theme.device');if(c!=='light'&&c!=='dark'&&c!=='system'){c='light'}var t=c==='system'?(window.matchMedia&&window.matchMedia('(prefers-color-scheme: dark)').matches?'dark':'light'):c;document.documentElement.setAttribute('data-theme',t);document.documentElement.setAttribute('data-theme-choice',c);}catch(e){document.documentElement.setAttribute('data-theme','light')}})();`;

const swInit = `(function(){try{if('serviceWorker' in navigator){navigator.serviceWorker.register('/sw.js').catch(function(){})}}catch(e){}})();`;

// Clicking anywhere in a date box opens the calendar, not only the small icon.
const datePickerInit = `(function(){try{var T={date:1,'datetime-local':1,month:1,week:1};document.addEventListener('click',function(e){var el=e.target;if(!el||el.tagName!=='INPUT'||!T[el.type]||el.disabled||el.readOnly||typeof el.showPicker!=='function')return;try{el.showPicker()}catch(_){}},true)}catch(e){}})();`;

// Reading the request headers makes every page render per request, which is what a fresh nonce needs.
export default async function RootLayout({ children }: { children: React.ReactNode }) {
  const nonce = (await headers()).get('x-nonce') ?? undefined;
  return (
    <html lang="en" suppressHydrationWarning>
      <head>
        <link rel="preload" as="image" href="/brand/logo-full.png" fetchPriority="high" />
        <script nonce={nonce} dangerouslySetInnerHTML={{ __html: themeInit }} />
        <script nonce={nonce} dangerouslySetInnerHTML={{ __html: swInit }} />
        <script nonce={nonce} dangerouslySetInnerHTML={{ __html: datePickerInit }} />
        <UmamiScript />
      </head>
      {/* Browser extensions (Grammarly, password managers) add attributes to <body> before
          React loads; this only stops React warning about those attributes, not about children. */}
      <body suppressHydrationWarning>
        {children}
        <CookieConsent />
      </body>
    </html>
  );
}
