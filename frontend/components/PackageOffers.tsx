'use client';

/** Company billing page: the packages on sale to this business type, and a request to move up. */
import { useEffect, useState } from 'react';
import { api } from '../lib/api';
import { formatMoney, type FormatPrefs } from '../lib/format';
import './package-upgrade.css';

type Price = { amount: number; total_amount?: number | null; currency: string } | null;
type Offer = { code: string; name: string; current: boolean; prices: { month: Price; year: Price } };
type Feature = { key: string; label: string; packages: Record<string, boolean> };
type Offers = {
  currency: string;
  package_code: string;
  package_name: string;
  packages: Offer[];
  features: Feature[];
};

export default function PackageOffers({ prefs }: { prefs: FormatPrefs | null }) {
  const [data, setData] = useState<Offers | null>(null);
  const [busy, setBusy] = useState('');
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');

  useEffect(() => {
    // A first visit can meet the price list still being set up; one more try settles it.
    api('/billing/packages')
      .catch(() => api('/billing/packages'))
      .then((res) => {
        setData(res.data || null);
        // Arriving from an upgrade offer: bring the comparison into view once it exists.
        if (window.location.hash === '#packages') {
          window.setTimeout(() => document.getElementById('packages')?.scrollIntoView(), 50);
        }
      })
      .catch(() => setData(null));
  }, []);

  if (!data) return null;
  const currentIndex = data.packages.findIndex((p) => p.current);

  async function ask(offer: Offer) {
    setBusy(offer.code);
    setError('');
    setMessage('');
    try {
      const res = await api('/billing/upgrade-request', {
        method: 'POST',
        body: JSON.stringify({ package_code: offer.code }),
      });
      setMessage(
        `Your request for ${offer.name} has been sent (${res.data?.reference}). Nothing changes and nothing is charged until Ribdigi House confirms it.`
      );
    } catch (err: any) {
      setError(err.message || 'The request could not be sent');
    } finally {
      setBusy('');
    }
  }

  const price = (value: Price, word: string) =>
    value ? `${formatMoney(value.total_amount ?? value.amount, prefs, value.currency)} / ${word}` : null;

  return (
    <section id="packages" className="card billing-page-card" aria-label="Packages">
      <h2>Packages</h2>
      <p className="billing-page-lead">Each package is for one store. Prices are in {data.currency}.</p>
      {error ? (
        <p className="login-error" role="alert">
          {error}
        </p>
      ) : null}
      {message ? (
        <p className="pkg-banner" role="status">
          {message}
        </p>
      ) : null}
      <ul className="pkg-offers">
        {data.packages.map((offer, index) => (
          <li key={offer.code} className={offer.current ? 'is-current' : undefined}>
            <h3>{offer.name}</h3>
            <p>{price(offer.prices.month, 'month') || 'Ask for the monthly price'}</p>
            <p>{price(offer.prices.year, 'year')}</p>
            {offer.current ? (
              <strong>Your package</strong>
            ) : index > currentIndex ? (
              <button type="button" className="pkg-btn" disabled={Boolean(busy)} onClick={() => void ask(offer)}>
                {busy === offer.code ? 'Sending…' : `Ask to upgrade to ${offer.name}`}
              </button>
            ) : null}
          </li>
        ))}
      </ul>
      {data.features.length ? (
        <div className="pkg-compare-wrap">
          <table className="pkg-compare" aria-label="What each package includes">
            <thead>
              <tr>
                <th scope="col">Feature</th>
                {data.packages.map((p) => (
                  <th scope="col" key={p.code}>
                    {p.name}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {data.features.map((feature) => (
                <tr key={feature.key}>
                  <th scope="row">{feature.label}</th>
                  {data.packages.map((p) => (
                    <td key={p.code}>{feature.packages[p.code] ? 'Yes' : <span className="muted">No</span>}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}
    </section>
  );
}
