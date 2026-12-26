'use client';

import { Suspense, useEffect, useState } from 'react';
import Link from 'next/link';
import { api } from '../../lib/api';
import { useLocalCompany } from '../../lib/localCompany';
import { useSearchParams } from 'next/navigation';
import LoginBrandLogo from '../../components/LoginBrandLogo';

function ForgotPasswordForm() {
  const params = useSearchParams();
  const localCompany = useLocalCompany();
  const [tenant, setTenant] = useState('');
  useEffect(() => {
    if (localCompany) setTenant(localCompany.code); // a Lifetime computer holds one company: no code to type
  }, [localCompany]);
  const [email, setEmail] = useState('');
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');
  const [debugToken, setDebugToken] = useState('');
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    const t = params.get('tenant');
    const e = params.get('email');
    if (t) setTenant(t);
    if (e) setEmail(e);
  }, [params]);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setError('');
    setMessage('');
    setDebugToken('');
    const trimmedTenant = tenant.trim();
    if (!trimmedTenant) {
      setError('Password reset tenant is required');
      return;
    }
    setSubmitting(true);
    try {
      const r = await api('/auth/password-reset-request', {
        method: 'POST',
        body: JSON.stringify({ email: email.trim(), tenant_id: trimmedTenant }),
      });
      setMessage(
        r.message ||
          'If the account exists, a reset link was sent. Check your email (or console mail in development).'
      );
      if (r.data?.reset_token) {
        setDebugToken(String(r.data.reset_token));
      }
    } catch (err: any) {
      setError(err.message || 'Unable to request password reset');
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="login-stage">
      <div className="login-stage-bg" aria-hidden>
        <span className="login-orb login-orb-a" />
        <span className="login-orb login-orb-b" />
        <span className="login-grid" />
      </div>

      <div className="login">
        <LoginBrandLogo />

        <h1 className="login-heading">Forgot password</h1>
        <p className="login-hint" style={{ marginBottom: 12 }}>
          {localCompany
            ? 'Enter your email. If this shop has email set up, we send a one-hour reset link. If you are the administrator and nothing arrives, open the app on the main computer and choose Window, then Reset the administrator password. Staff: ask your administrator to set a new password in Users.'
            : 'Enter your workspace and email. If an account matches, we send a one-hour reset link.'}
        </p>

        <form className="login-form" onSubmit={submit}>
          {localCompany ? null : (
            <label className="login-field">
              <span>Company code</span>
              <input
                aria-label="Password reset tenant"
                value={tenant}
                onChange={(e) => setTenant(e.target.value)}
                placeholder="Your company code"
                autoComplete="organization"
                required
              />
            </label>
          )}
          <label className="login-field">
            <span>Email</span>
            <input
              aria-label="Password reset email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder="you@company.com"
              type="email"
              autoComplete="username"
              required
            />
          </label>

          <button
            className="login-primary"
            type="submit"
            disabled={submitting}
            aria-label="Send password reset link"
          >
            {submitting ? 'Sending…' : 'Send reset link'}
          </button>

          <Link className="login-ghost" href="/" style={{ display: 'block', textAlign: 'center' }}>
            Back to sign in
          </Link>

          {error && (
            <p className="login-error" role="alert">
              {error}
            </p>
          )}
          {message && (
            <p className="login-success" role="status">
              {message}
            </p>
          )}
          {debugToken && (
            <p className="login-hint">
              Dev reset link:{' '}
              <Link href={`/reset-password?token=${encodeURIComponent(debugToken)}`}>
                Open reset form
              </Link>
            </p>
          )}
        </form>

        <p className="login-foot">
          <a href="https://ribdigihouse.com" target="_blank" rel="noopener noreferrer">
            A Ribdigi House Product
          </a>
        </p>
      </div>
    </div>
  );
}

export default function ForgotPasswordPage() {
  return (
    <Suspense
      fallback={
        <div className="login-stage">
          <div className="login">
            <h1 className="login-heading">Forgot password</h1>
            <p className="login-hint">Loading…</p>
          </div>
        </div>
      }
    >
      <ForgotPasswordForm />
    </Suspense>
  );
}
