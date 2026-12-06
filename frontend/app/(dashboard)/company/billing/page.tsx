'use client';

import { useEffect, useState } from 'react';
import DeskIcon from '../../../../components/DeskIcon';
import PackageOffers from '../../../../components/PackageOffers';
import PageHeader from '../../../../components/PageHeader';
import { api } from '../../../../lib/api';
import { billingGatewayLabel } from '../../../../lib/billingStatus';
import { currencySign, formatDate, formatDateTime, formatMoney, formatNumber, type FormatPrefs } from '../../../../lib/format';
import { isHotelIndustry } from '../../../../lib/tenantNav';
import './billing-page.css';

type Plan = {
  name: string;
  amount: number;
  currency: string;
  interval: string;
  code: string;
  net_amount?: number | null;
  tax_amount?: number | null;
  total_amount?: number | null;
  tax_rate?: number | null;
  tax_label?: string | null;
  prices_include_tax?: boolean;
};

type Account = {
  billing_status?: string;
  tenant_status?: string;
  access_note?: string;
  auto_renew?: boolean;
  paid_through?: string | null;
  next_renewal_at?: string | null;
  authorization_present?: boolean;
  authorization_hint?: string | null;
  consent_at?: string | null;
  canceled_at?: string | null;
  trial_ends_at?: string | null;
  plan?: Plan | null;
  provider?: { provider?: string; live_charges?: boolean };
};

type Invoice = {
  id: string;
  status?: string;
  description?: string;
  amount?: number;
  net_amount?: number | null;
  tax_amount?: number | null;
  tax_label?: string | null;
  currency?: string;
  period_start?: string | null;
  period_end?: string | null;
  created_at?: string | null;
};

const HONESTY =
  "Pay now takes this period's payment and saves your card, so later periods renew on their own. An invoice is marked paid only after the payment provider confirms the payment.";

function invoicesPaidAfterReturn(data: any): boolean {
  const status = String(data?.billing_status || '').trim().toLowerCase();
  return status === 'active' && Boolean(data?.paid_through) && new Date(data.paid_through).getTime() > Date.now();
}

const STATUS_LABELS: Record<string, string> = {
  trialing: 'Trial',
  active: 'Active',
  payment_required: 'Payment needed',
  past_due: 'Payment overdue',
  grace_period: 'Grace',
  canceled: 'Renewal off',
  suspended: 'Suspended',
  paid: 'Paid',
  pending: 'Pending',
  failed: 'Failed',
  open: 'Open',
};

function labelStatus(value?: string | null): string {
  const key = String(value || '').trim().toLowerCase();
  if (!key) return '—';
  if (STATUS_LABELS[key]) return STATUS_LABELS[key];
  return key.replace(/_/g, ' ').replace(/\b\w/g, (letter) => letter.toUpperCase());
}

function companyStatusKey(account: Account | null): string {
  const tenant = String(account?.tenant_status || '').trim().toLowerCase();
  if (tenant === 'trial' || tenant === 'active' || tenant === 'grace' || tenant === 'suspended') return tenant;
  const billing = String(account?.billing_status || '').trim().toLowerCase();
  if (billing === 'trialing') return 'trial';
  if (billing === 'active' || billing === 'canceled') return 'active';
  if (billing === 'suspended') return 'suspended';
  if (billing === 'payment_required' || billing === 'past_due' || billing === 'grace_period') return 'grace';
  return billing;
}

function companyStatusLabel(account: Account | null): string {
  const key = companyStatusKey(account);
  if (key === 'trial') return 'Trial';
  if (key === 'active') return 'Active';
  if (key === 'grace') return 'Grace';
  if (key === 'suspended') return 'Suspended';
  return labelStatus(key);
}

function statusTone(value?: string | null): string {
  const key = String(value || '').trim().toLowerCase();
  if (key === 'trial' || key === 'trialing') return 'billing-page-status-trial';
  if (key === 'active' || key === 'paid') return 'billing-page-status-active';
  if (key === 'grace' || key === 'grace_period' || key === 'past_due' || key === 'payment_required') {
    return 'billing-page-status-grace';
  }
  if (key === 'suspended' || key === 'failed' || key === 'canceled') return 'billing-page-status-suspended';
  return 'billing-page-status-other';
}

function showWhen(value?: string | null, prefs?: FormatPrefs | null): string {
  if (!value) return '—';
  const text = String(value);
  const hasTime = text.includes('T') || /\d{1,2}:\d{2}/.test(text);
  const formatted = hasTime ? formatDateTime(text, prefs) : formatDate(text, prefs);
  return formatted || '—';
}

function moneyLine(amount: number | null | undefined, currency?: string | null, prefs?: FormatPrefs | null): string {
  if (amount === null || amount === undefined || Number.isNaN(Number(amount))) return '—';
  return formatMoney(amount, prefs, currency || 'GHS');
}

function periodWord(interval?: string | null): string {
  if (interval === 'year') return 'year';
  if (interval === 'month') return 'month';
  return interval || 'period';
}

function termWord(interval?: string | null): string {
  if (interval === 'year') return 'Yearly';
  if (interval === 'month') return 'Monthly';
  if (!interval) return '—';
  return interval.charAt(0).toUpperCase() + interval.slice(1);
}

function invoiceWhen(row: Invoice): string | null | undefined {
  return row.created_at || row.period_start || row.period_end;
}

function invoiceDescription(row: Invoice, planName?: string | null): string {
  const provided = String(row.description || '').trim();
  if (provided) return provided;
  const name = planName || 'Subscription';
  return `${name} subscription`;
}

function MoneyRead({
  amount,
  currency,
  prefs,
}: {
  amount: number | null | undefined;
  currency?: string | null;
  prefs?: FormatPrefs | null;
}) {
  if (amount === null || amount === undefined || Number.isNaN(Number(amount))) return <>—</>;
  const code = currency || 'GHS';
  return (
    <span className="billing-page-money">
      <span className="billing-page-sign">{currencySign(code)}</span>
      <span className="billing-page-figure">{formatNumber(amount, prefs)}</span>
    </span>
  );
}

export default function SubscriptionBillingPage() {
  const [account, setAccount] = useState<Account | null>(null);
  const [invoices, setInvoices] = useState<Invoice[]>([]);
  const [prefs, setPrefs] = useState<FormatPrefs | null>(null);
  const [consent, setConsent] = useState(false);
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');
  const [hotelOps, setHotelOps] = useState(false);

  async function load() {
    const [accountRes, invoiceRes, profileRes] = await Promise.all([
      api('/billing/account'),
      api('/billing/invoices'),
      api('/tenants/me').catch(() => null),
    ]);
    setAccount(accountRes?.data || null);
    setInvoices(invoiceRes?.data || []);
    const profile = profileRes?.data;
    if (profile) {
      setHotelOps(isHotelIndustry(profile.industry));
      setPrefs({
        date_format: profile.date_format,
        time_format: profile.time_format,
        decimal_separator: profile.decimal_separator,
        thousand_separator: profile.thousand_separator,
      });
    }
  }

  useEffect(() => {
    if (account?.consent_at) setConsent(true);
  }, [account?.consent_at]);

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const ref = params.get('checkout_ref') || params.get('reference') || params.get('trxref') || '';
    load()
      .then(async () => {
        if (!ref) return;
        const returned = await api(`/billing/checkout/return?reference=${encodeURIComponent(ref)}`);
        await load();
        const paidNow = invoicesPaidAfterReturn(returned?.data);
        if (paidNow) {
          setMessage('Payment received. Your plan is paid and will renew automatically with this card.');
        } else {
          setMessage(
            'You returned from the payment page. The payment shows here as soon as the provider confirms it, usually within a minute. Refresh this page to check.'
          );
        }
        window.history.replaceState(null, '', window.location.pathname);
      })
      .catch((err) => setError(err.message || 'Could not load billing'));
  }, []);

  const assigned = account?.plan?.name ? account.plan : null;
  const hasAmount = assigned != null && assigned.amount !== null && assigned.amount !== undefined && !Number.isNaN(Number(assigned.amount));
  const taxed = hasAmount && Number(assigned?.tax_amount || 0) > 0;
  const total = taxed ? Number(assigned?.total_amount) : Number(assigned?.amount);
  const taxName = assigned?.tax_label || 'VAT';
  const price = hasAmount
    ? `${moneyLine(total, assigned.currency, prefs)} per ${periodWord(assigned.interval)}${
        taxed ? ` including ${taxName}` : ''
      }`
    : '';
  const canBill = Boolean(assigned?.code);
  const sandboxAvailable = account?.provider?.provider === 'mock' && account?.provider?.live_charges !== true;
  const openInvoice = invoices.find((row) => {
    const status = String(row.status || '').trim().toLowerCase();
    return status === 'open' || status === 'pending' || status === 'failed' || status === 'past_due';
  });

  async function recordConsent() {
    setError('');
    setMessage('');
    if (!assigned?.code) {
      setError('No subscription plan is assigned to this company.');
      return;
    }
    try {
      await api('/billing/consent', {
        method: 'POST',
        body: JSON.stringify({ plan_code: assigned.code, accept: true }),
      });
      setMessage('Renewal agreement saved. A payment is taken only after a payment method is saved.');
      await load();
    } catch (err: any) {
      setError(err.message || 'Could not record consent');
    }
  }

  async function startCheckout() {
    setError('');
    setMessage('');
    if (!assigned?.code) {
      setError('No subscription plan is assigned to this company.');
      return;
    }
    try {
      const result = await api('/billing/checkout', {
        method: 'POST',
        body: JSON.stringify({ plan_code: assigned?.code }),
      });
      if (result?.data?.paid === true) {
        setError('Checkout did not stay unpaid. Refresh this page before trying again.');
        return;
      }
      if (result?.data?.checkout_url) {
        window.location.href = result.data.checkout_url;
        return;
      }
      setMessage('The payment page is not available right now.');
    } catch (err: any) {
      if (err?.status === 503) {
        setError(err.message || 'The payment page is not available right now.');
        return;
      }
      setError(err.message || 'Checkout is not available');
    }
  }

  async function saveSandboxMethod() {
    setError('');
    setMessage('');
    if (!assigned?.code) {
      setError('No subscription plan is assigned to this company.');
      return;
    }
    try {
      const saved = await api('/billing/sandbox/authorize', {
        method: 'POST',
        body: JSON.stringify({ authorization_code: 'mock_auth_ok' }),
      });
      if (saved?.data?.paid === true) {
        setError('The sandbox payment method did not stay unpaid. Refresh this page before trying again.');
        return;
      }
      setMessage('Sandbox payment method saved. No invoice was marked paid.');
      await load();
    } catch (err: any) {
      setError(err.message || 'Could not save the sandbox payment method');
    }
  }

  async function cancelRenewal() {
    if (!window.confirm('Turn off future renewals? Access stays through the date already paid.')) return;
    setError('');
    try {
      await api('/billing/cancel', { method: 'POST', body: JSON.stringify({ confirm: true }) });
      setMessage('Future renewals are turned off.');
      await load();
    } catch (err: any) {
      setError(err.message || 'Could not cancel renewal');
    }
  }

  const statusKey = companyStatusKey(account);
  const agreed = Boolean(account?.consent_at);
  const cardSaved = Boolean(account?.authorization_present);
  const facts = [
    {
      icon: 'calendar',
      label: 'Next renewal',
      value: showWhen(account?.next_renewal_at, prefs),
      note: account?.auto_renew ? 'Charged to your saved card' : 'Renewal is off',
    },
    {
      icon: 'calendarCheck',
      label: 'Paid through',
      value: showWhen(account?.paid_through, prefs),
      note:
        account?.trial_ends_at && statusKey === 'trial'
          ? `14-day trial ends ${showWhen(account.trial_ends_at, prefs)}`
          : 'Access continues to this date',
    },
    {
      icon: 'clock',
      label: 'Automatic renewal',
      value: account?.auto_renew ? 'On' : 'Off',
      note: agreed ? `Agreed ${showWhen(account?.consent_at, prefs)}` : 'Not agreed yet',
    },
    {
      icon: 'wallet',
      label: 'Payment method',
      value: cardSaved ? 'Card saved' : 'Not saved',
      note: cardSaved && account?.authorization_hint ? `Ending ${account.authorization_hint}` : 'Saved when you pay',
    },
  ];

  return (
    <main className="page billing-page">
      <PageHeader
        className="billing-page-head"
        title="Subscription"
        subtitle={
          hotelOps
            ? 'This is your Ribdigi ERP plan. It is separate from payments you take from guests.'
            : 'This is your Ribdigi ERP plan. It is separate from payments you take from your own customers.'
        }
      />
      {error && (
        <p className="billing-page-banner billing-page-banner-error" role="alert">
          <DeskIcon name="alert" size={18} />
          <span>{error}</span>
        </p>
      )}
      {message && (
        <p className="billing-page-banner billing-page-banner-ok" role="status">
          <DeskIcon name="check" size={18} />
          <span>{message}</span>
        </p>
      )}

      <section className="billing-page-hero" aria-label="Your plan">
        <div className="billing-page-hero-main">
          <p className="billing-page-kicker">Your plan</p>
          <h2 className="billing-page-plan-name">{assigned?.name || 'No plan assigned'}</h2>
          <p className="billing-page-price">
            {hasAmount ? (
              <>
                <MoneyRead amount={total} currency={assigned.currency} prefs={prefs} />
                <span className="billing-page-per"> / {periodWord(assigned.interval)}</span>
              </>
            ) : (
              <span className="billing-page-per">Amount not confirmed yet</span>
            )}
          </p>
          {taxed && (
            <p className="billing-page-fact-note" aria-label="VAT on this plan">
              {moneyLine(assigned?.net_amount, assigned?.currency, prefs)} + {taxName}{' '}
              {formatNumber(assigned?.tax_rate, prefs)}% ({moneyLine(assigned?.tax_amount, assigned?.currency, prefs)})
            </p>
          )}
          <div className="billing-page-hero-tags">
            <span className={`billing-page-status ${statusTone(statusKey)}`}>{companyStatusLabel(account)}</span>
            {assigned && <span className="billing-page-tag">{termWord(assigned.interval)}</span>}
          </div>
        </div>
        {(account?.access_note || !canBill) && (
          <div className="billing-page-hero-side">
            {account?.access_note && <p className="billing-page-hero-note">{account.access_note}</p>}
            {!canBill && (
              <p className="billing-page-hero-note" role="status">
                {!assigned
                  ? 'Ask Ribdigi House to assign a plan and amount for this company.'
                  : hasAmount
                    ? 'Ask Ribdigi House to finish assigning this renewal plan before you agree.'
                    : `${assigned.name} is this company's plan. Ask Ribdigi House to confirm the amount before you agree to renewal.`}
              </p>
            )}
          </div>
        )}
      </section>

      <div className="billing-page-facts" role="list" aria-label="Subscription details">
        {facts.map((fact) => (
          <div className="billing-page-fact" role="listitem" key={fact.label}>
            <span className="billing-page-fact-ico">
              <DeskIcon name={fact.icon} size={20} />
            </span>
            <div className="billing-page-fact-body">
              <p className="billing-page-kicker">{fact.label}</p>
              <p className="billing-page-value">{fact.value}</p>
              <p className="billing-page-fact-note">{fact.note}</p>
            </div>
          </div>
        ))}
      </div>

      <section className="card billing-page-card" aria-label="Pay for your plan">
        <h2>Pay for your plan</h2>
        <p className="billing-page-plan-line" aria-label="Subscription plan">
          {assigned
            ? hasAmount
              ? `${assigned.name} at ${price}.`
              : `${assigned.name}. The amount is not confirmed yet.`
            : 'Ask Ribdigi House to assign a plan and amount for this company.'}
        </p>
        <ol className="billing-page-steps">
          <li className={`billing-page-step${agreed ? ' is-done' : ''}`}>
            <span className="billing-page-step-num" aria-hidden="true">
              {agreed ? <DeskIcon name="check" size={16} /> : '1'}
            </span>
            <div className="billing-page-step-body">
              <h3>Agree to automatic renewal</h3>
              <label className="billing-page-consent">
                <input
                  aria-label="Consent to automatic renewal"
                  type="checkbox"
                  checked={consent}
                  onChange={(event) => setConsent(event.target.checked)}
                />
                <span>I agree to renew this plan automatically at the amount shown until I turn renewal off.</span>
              </label>
              <p className="billing-page-legal">
                Renewal, cancellation and refunds follow the{' '}
                <a href="/legal/terms" target="_blank" rel="noopener">Terms of Service</a> and the{' '}
                <a href="/legal/refunds" target="_blank" rel="noopener">Refund Policy</a>. Turning renewal off
                keeps access until the date already paid. Ribdigi House adds no fee on top of the amount shown; your bank or
                Mobile Money provider may apply its own charges.
              </p>
              <div className="billing-page-actions">
                <button
                  aria-label="Record renewal consent"
                  className="btn-ok"
                  type="button"
                  disabled={!consent || !canBill}
                  onClick={recordConsent}
                >
                  {agreed ? 'Agreed' : 'Agree to renewal'}
                </button>
              </div>
            </div>
          </li>
          <li className={`billing-page-step${cardSaved ? ' is-done' : ''}${!agreed ? ' is-waiting' : ''}`}>
            <span className="billing-page-step-num" aria-hidden="true">
              {cardSaved ? <DeskIcon name="check" size={16} /> : '2'}
            </span>
            <div className="billing-page-step-body">
              <h3>Pay now</h3>
              <p className="billing-page-honesty">
                {`Payment gateway: ${billingGatewayLabel(account?.provider?.provider)}. ${HONESTY}`}
              </p>
              <div className="billing-page-pay-actions">
                <button
                  aria-label="Pay now"
                  className="btn-primary billing-page-pay-btn"
                  type="button"
                  disabled={!account?.consent_at || !canBill}
                  onClick={startCheckout}
                >
                  <DeskIcon name="wallet" size={18} />
                  <span>{cardSaved ? 'Pay now with another card' : 'Pay now and turn on auto-renew'}</span>
                </button>
                {sandboxAvailable && (
                  <button
                    aria-label="Save sandbox payment method"
                    type="button"
                    disabled={!account?.consent_at || !canBill}
                    onClick={saveSandboxMethod}
                  >
                    Save sandbox payment method
                  </button>
                )}
              </div>
              {!agreed && <p className="billing-page-step-hint">Agree to renewal first, then pay.</p>}
            </div>
          </li>
        </ol>
      </section>

      <section className="card billing-page-card" aria-label="Invoices">
        <div className="billing-page-card-head">
          <h2>Invoices</h2>
          {invoices.length > 0 && (
            <span className={`billing-page-status ${openInvoice ? 'billing-page-status-grace' : 'billing-page-status-active'}`}>
              {openInvoice ? 'Payment waiting' : 'All paid'}
            </span>
          )}
        </div>
        {!invoices.length ? (
          <div className="billing-page-empty" role="status">
            <span className="billing-page-fact-ico">
              <DeskIcon name="receipt" size={22} />
            </span>
            <p>Invoices appear here after your first payment or renewal.</p>
          </div>
        ) : (
          <>
            <p className="billing-page-lead">
              {openInvoice
                ? 'An open invoice stays unpaid until the provider confirms it.'
                : 'Nothing is waiting to be paid. The newest row is the last amount recorded.'}
            </p>
            <div className="billing-page-scroll">
              <table className="billing-page-invoices" aria-label="Subscription invoices">
                <thead>
                  <tr>
                    <th>Date</th>
                    <th>Description</th>
                    <th>Amount</th>
                    <th>Status</th>
                    <th>Period ends</th>
                  </tr>
                </thead>
                <tbody>
                  {invoices.map((row) => (
                    <tr key={row.id}>
                      <td data-label="Date">{showWhen(invoiceWhen(row), prefs)}</td>
                      <td className="billing-page-desc" data-label="Description">
                        {invoiceDescription(row, assigned?.name)}
                      </td>
                      <td data-label="Amount">
                        <MoneyRead amount={row.amount} currency={row.currency} prefs={prefs} />
                        {Number(row.tax_amount || 0) > 0 && (
                          <span className="billing-page-fact-note">
                            {' '}incl. {row.tax_label || 'VAT'} {formatNumber(row.tax_amount, prefs)}
                          </span>
                        )}
                      </td>
                      <td data-label="Status">
                        <span className={`billing-page-status ${statusTone(row.status)}`}>{labelStatus(row.status)}</span>
                      </td>
                      <td data-label="Period ends">{showWhen(row.period_end, prefs)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </>
        )}
      </section>

      <PackageOffers prefs={prefs} />

      <section className="billing-page-stop" aria-label="Turn off renewal">
        <div className="billing-page-stop-text">
          <h2>Turn off renewal</h2>
          <p>
            {account?.canceled_at
              ? `Renewal was turned off on ${showWhen(account.canceled_at, prefs)}. Access continues through ${showWhen(account.paid_through, prefs)}.`
              : 'Stop future charges. Access stays through the date already paid.'}
          </p>
        </div>
        <button
          aria-label="Cancel automatic renewal"
          className="btn-danger"
          type="button"
          disabled={!account?.auto_renew}
          onClick={cancelRenewal}
        >
          Turn off renewal
        </button>
      </section>
    </main>
  );
}
