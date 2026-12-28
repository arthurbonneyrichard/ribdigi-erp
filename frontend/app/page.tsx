'use client';

import { useEffect, useState } from 'react';
import ErrorCenter from '../components/ErrorCenter';
import { api, clearSessionAndRedirect, idleTimeoutMs, setAuthTokens, unreachableApiMessage } from '../lib/api';
import { explainOfflineAccess, probeApi, UNPREPARED_OFFLINE } from '../lib/connectivity';
import { bumpLastActivity, hasStoredActivity, isIdleExpired, resetIdleWriteThrottle } from '../lib/idleSession';
import { getAccessTokenSync, hydrateAuth } from '../lib/authStorage';
import { getMe, invalidateMeCache } from '../lib/meCache';
import { roleHomePath } from '../lib/tenantNav';
import { invalidatePrefetchCache } from '../lib/prefetchCache';
import { useRouter } from 'next/navigation';
import Link from 'next/link';
import LoginBrandLogo from '../components/LoginBrandLogo';
import { NO_BIOMETRIC_MESSAGE, deviceBiometricAvailable, describeWebAuthnError, promptAbort, webauthnSupported } from '../lib/webauthnClient';
import { loadUserTheme } from '../lib/theme';
import { openShiftForSignedInUser } from '../lib/cashierShift';
import { isTillOnlyLocal } from '../lib/posLock';
import { useLocalCompany } from '../lib/localCompany';

function bufferToBase64url(buf: ArrayBuffer): string {
  const bytes = new Uint8Array(buf);
  let str = '';
  bytes.forEach((b) => {
    str += String.fromCharCode(b);
  });
  return btoa(str).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
}

function base64urlToBuffer(value: string): ArrayBuffer {
  const pad = '='.repeat((4 - (value.length % 4)) % 4);
  const b64 = (value + pad).replace(/-/g, '+').replace(/_/g, '/');
  const raw = atob(b64);
  const bytes = new Uint8Array(raw.length);
  for (let i = 0; i < raw.length; i += 1) bytes[i] = raw.charCodeAt(i);
  return bytes.buffer;
}

export default function Login() {
  const localCompany = useLocalCompany();
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [tenant, setTenant] = useState('');
  // A Lifetime computer holds one company: the page fills the code in and does not ask for it.
  useEffect(() => {
    if (localCompany) setTenant(localCompany.code);
  }, [localCompany]);
  // Two doors: Admin (company code, email, password) for owners and admins; User (username or
  // email, password) for the staff they create. The last one used is remembered on this device.
  const [mode, setMode] = useState<'admin' | 'user'>('admin');
  const [loginName, setLoginName] = useState('');
  useEffect(() => {
    try {
      const saved = localStorage.getItem('ribdigi:signin-mode');
      if (saved === 'user' || saved === 'admin') setMode(saved);
    } catch {
      /* private window: start on Admin */
    }
  }, []);
  function pickMode(next: 'admin' | 'user') {
    setMode(next);
    setError('');
    try {
      localStorage.setItem('ribdigi:signin-mode', next);
    } catch {
      /* ignore */
    }
  }
  const [totpCode, setTotpCode] = useState('');
  const [challengeToken, setChallengeToken] = useState('');
  const [methods, setMethods] = useState<string[]>([]);
  const [needs2fa, setNeeds2fa] = useState(false);
  const [needsEmailVerify, setNeedsEmailVerify] = useState(false);
  const [verifyMessage, setVerifyMessage] = useState('');
  const [debugVerifyToken, setDebugVerifyToken] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  // The form is server-rendered, so it can be clicked before the page's scripts attach; that click would be lost.
  const [ready, setReady] = useState(false);
  useEffect(() => setReady(true), []);
  // Amber until fingerprint is turned on for this device (Security page), green once it is.
  const [bioReady, setBioReady] = useState(false);
  useEffect(() => {
    try {
      const saved = JSON.parse(localStorage.getItem('ribdigi:biometric') || 'null');
      setBioReady(Boolean(saved?.tenant && saved?.email));
    } catch {
      setBioReady(false);
    }
  }, []);
  // Offline selling belongs to the User sign-in: with no internet, a till that a staff member
  // prepared earlier is opened from the User tab, by the person it was prepared for.
  const [offlineTill, setOfflineTill] = useState<{ name: string } | null>(null);
  const [noInternet, setNoInternet] = useState(false);
  const router = useRouter();

  async function openPreparedTill(): Promise<boolean> {
    try {
      await hydrateAuth();
      const offlineMod = await Promise.race([
        import('../lib/posOffline'),
        new Promise<never>((_, reject) => {
          window.setTimeout(() => reject(new Error('offline-module')), 2500);
        }),
      ]);
      const env = await offlineMod.getOfflineAuthEnvelope().catch(() => null);
      const decision = explainOfflineAccess(env);
      if (!decision.prepared || !getAccessTokenSync()) {
        setError(decision.message);
        return false;
      }
      const me = await offlineMod
        .getSnapshot<{ id?: string; full_name?: string; username?: string | null; email?: string } | null>('me')
        .catch(() => null);
      if (!me?.id || String(me.id) !== String(env?.user_id || '')) {
        setError('Online sign-in is required. Saved sales stay on this device.');
        return false;
      }
      setMode('user');
      setOfflineTill({ name: me.full_name || me.username || me.email || 'the staff member who prepared it' });
      setError('');
      return true;
    } catch {
      setError(explainOfflineAccess(null).message);
      return false;
    }
  }

  useEffect(() => {
    let cancelled = false;
    async function look() {
      try {
        await hydrateAuth();
        if (cancelled) return;
        const phase = await probeApi();
        if (cancelled) return;
        setNoInternet(phase !== 'online');
        if (phase === 'online') {
          setOfflineTill(null);
          setError((prev) => (prev === UNPREPARED_OFFLINE ? '' : prev));
          if (!getAccessTokenSync()) return;
          try {
            const me = await getMe();
            if (cancelled) return;
            const mins = Number(me.data?.inactivity_timeout_minutes);
            if (hasStoredActivity() && isIdleExpired(idleTimeoutMs(mins))) {
              clearSessionAndRedirect('idle');
              return;
            }
            // Someone already signed in who lands here (a reload, a bookmark, the installed app)
            // goes to their own screen; an empty form reads as "sign-in did not work".
            const role = String(me.data?.role || '');
            if (role === 'cashier') router.replace(roleHomePath('cashier', me.data?.industry));
            // A till opened with a passcode may only use the till, whatever the person's role.
            else if (isTillOnlyLocal()) router.replace(roleHomePath('cashier', me.data?.industry));
            else if (role) router.replace(roleHomePath(role, me.data?.industry));
          } catch (err) {
            const again = await probeApi();
            if ((err as { status?: number }).status === undefined && again !== 'online') {
              await openPreparedTill();
            }
          }
          return;
        }
        await openPreparedTill();
      } catch {
        if (cancelled) return;
        const phase = await probeApi().catch(() => 'api_down' as const);
        setNoInternet(phase !== 'online');
        if (phase !== 'online') setError(explainOfflineAccess(null).message);
      }
    }
    void look();
    const timer = window.setInterval(() => {
      void look();
    }, 4000);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [router]);

  async function finishLogin(data: any) {
    invalidateMeCache();
    invalidatePrefetchCache();
    await setAuthTokens(data.access_token, data.refresh_token || null);
    resetIdleWriteThrottle();
    bumpLastActivity();
    const tenantId = String(data.user?.tenant_id || '').trim();
    if (/^[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i.test(tenantId)) {
      localStorage.setItem('tenant', tenantId);
    } else {
      localStorage.removeItem('tenant');
    }
    const uid = String(data.user?.id || '').trim();
    if (uid) {
      try {
        sessionStorage.setItem('ribdigi:uid', uid);
      } catch {
        /* ignore */
      }
      loadUserTheme(uid);
    }
    if (!data.must_enroll_2fa && data.user?.role !== 'field_marketer' && !String(data.user?.role || '').startsWith('crm_')) {
      await openShiftForSignedInUser();
    }
    if (data.must_enroll_2fa) {
      router.push('/security');
    } else if (
      ['super_admin', 'platform_owner', 'platform_admin', 'platform_support', 'platform_finance'].includes(
        data.user?.role
      )
    ) {
      router.push('/platform');
    } else {
      router.push(roleHomePath(String(data.user?.role || ''), data.user?.industry));
    }
  }

  async function verifyPasskey() {
    setError('');
    const phase = await probeApi();
    if (phase !== 'online') {
      await openPreparedTill();
      return;
    }
    setBusy(true);
    try {
      if (!window.PublicKeyCredential) {
        throw new Error('This browser does not support passkeys');
      }
      const trimmedChallenge = challengeToken.trim();
      if (!trimmedChallenge) {
        setError('2FA challenge token is required');
        return;
      }
      const opt = await api('/auth/webauthn/login/options', {
        method: 'POST',
        body: JSON.stringify({ challenge_token: trimmedChallenge }),
      });
      const publicKey = { ...opt.data };
      publicKey.challenge = base64urlToBuffer(publicKey.challenge);
      if (Array.isArray(publicKey.allowCredentials)) {
        publicKey.allowCredentials = publicKey.allowCredentials.map((c: any) => ({
          ...c,
          id: base64urlToBuffer(c.id),
        }));
      }
      const cred = (await navigator.credentials.get({ publicKey })) as PublicKeyCredential | null;
      if (!cred) throw new Error('Passkey cancelled');
      const assertion = cred.response as AuthenticatorAssertionResponse;
      const credential = {
        id: cred.id,
        rawId: bufferToBase64url(cred.rawId),
        type: cred.type,
        response: {
          clientDataJSON: bufferToBase64url(assertion.clientDataJSON),
          authenticatorData: bufferToBase64url(assertion.authenticatorData),
          signature: bufferToBase64url(assertion.signature),
          userHandle: assertion.userHandle ? bufferToBase64url(assertion.userHandle) : null,
        },
        clientExtensionResults: cred.getClientExtensionResults?.() || {},
      };
      const r = await api('/auth/webauthn/login/verify', {
        method: 'POST',
        body: JSON.stringify({ challenge_token: trimmedChallenge, credential }),
      });
      await finishLogin(r.data);
    } catch (err: any) {
      setError(err?.name ? describeWebAuthnError(err, 'signin') : err.message || 'Passkey login failed');
    } finally {
      setBusy(false);
    }
  }

  async function passwordlessSignIn(kind: 'biometric') {
    if (busy) return; // one prompt at a time
    setError('');
    const phase = await probeApi();
    if (phase !== 'online') {
      await openPreparedTill();
      return;
    }
    let trimmedTenant = tenant.trim();
    let trimmedEmail = email.trim();
    if (!trimmedTenant || !trimmedEmail) {
      // This device remembers who enabled fingerprint, so the button works with empty fields.
      try {
        const saved = JSON.parse(localStorage.getItem('ribdigi:biometric') || 'null');
        if (saved?.tenant && saved?.email) {
          trimmedTenant = trimmedTenant || String(saved.tenant);
          trimmedEmail = trimmedEmail || String(saved.email);
        }
      } catch {
        /* ignore */
      }
    }
    if (!trimmedTenant || !trimmedEmail) {
      setError(
        'Fingerprint is not turned on for this device yet. Type your company code and email and sign in with your password once, then open Security and choose "Enable fingerprint / face on this device". After that this button works by itself.'
      );
      return;
    }
    if (!webauthnSupported()) {
      setError('This browser cannot use fingerprint sign-in. Use Chrome or Edge, or sign in with your password.');
      return;
    }
    if (!(await deviceBiometricAvailable())) {
      setError(NO_BIOMETRIC_MESSAGE);
      return;
    }
    setBusy(true);
    const abort = promptAbort();
    try {
      const start = await api('/auth/webauthn/passwordless/start', {
        method: 'POST',
        body: JSON.stringify({ tenant_id: trimmedTenant, email: trimmedEmail }),
      });
      const token = String(start.data.challenge_token || '');
      const publicKey: any = { ...start.data.options };
      publicKey.challenge = base64urlToBuffer(publicKey.challenge);
      if (Array.isArray(publicKey.allowCredentials)) {
        publicKey.allowCredentials = publicKey.allowCredentials.map((c: any) => ({
          ...c,
          id: base64urlToBuffer(c.id),
        }));
      }
      publicKey.hints = kind === 'biometric' ? ['client-device'] : [];
      setError('');
      const cred = (await navigator.credentials.get({ publicKey, signal: abort.signal })) as PublicKeyCredential | null;
      if (!cred) throw new Error('Cancelled');
      const assertion = cred.response as AuthenticatorAssertionResponse;
      const credential = {
        id: cred.id,
        rawId: bufferToBase64url(cred.rawId),
        type: cred.type,
        response: {
          clientDataJSON: bufferToBase64url(assertion.clientDataJSON),
          authenticatorData: bufferToBase64url(assertion.authenticatorData),
          signature: bufferToBase64url(assertion.signature),
          userHandle: assertion.userHandle ? bufferToBase64url(assertion.userHandle) : null,
        },
        clientExtensionResults: cred.getClientExtensionResults?.() || {},
      };
      const r = await api('/auth/webauthn/login/verify', {
        method: 'POST',
        body: JSON.stringify({ challenge_token: token, credential }),
      });
      await finishLogin(r.data);
    } catch (err: any) {
      if (err?.status === 401 || err?.status === 404) {
        setError(
          'Fingerprint sign-in is not set up for this account yet (or the company code or email is wrong). Sign in with your password, then open Security and choose "Enable fingerprint / face on this device".'
        );
      } else {
        setError(describeWebAuthnError(err, 'signin'));
      }
    } finally {
      abort.done();
      setBusy(false);
    }
  }

  async function go(e: React.FormEvent) {
    e.preventDefault();
    setError('');
    const phase = await probeApi();
    if (phase !== 'online') {
      await openPreparedTill();
      return;
    }
    setBusy(true);
    try {
      if (needs2fa && challengeToken) {
        if (!methods.includes('totp') && methods.includes('webauthn')) {
          await verifyPasskey();
          return;
        }
        const trimmedChallenge = challengeToken.trim();
        if (!trimmedChallenge) {
          setError('2FA challenge token is required');
          return;
        }
        const r = await api('/auth/2fa/verify', {
          method: 'POST',
          body: JSON.stringify({
            challenge_token: trimmedChallenge,
            code: totpCode.trim(),
          }),
        });
        await finishLogin(r.data);
        return;
      }

      const trimmedPassword = password.trim();
      if (!trimmedPassword) {
        setError('Password is required');
        return;
      }
      let r;
      if (mode === 'user') {
        const name = loginName.trim();
        if (!name) {
          setError('Enter your username or email');
          return;
        }
        r = await api('/auth/staff-login', {
          method: 'POST',
          body: JSON.stringify({ login: name, password: trimmedPassword, totp_code: totpCode.trim() || null }),
        });
      } else {
        const trimmedTenant = tenant.trim();
        if (!trimmedTenant) {
          setError('Login tenant is required');
          return;
        }
        r = await api('/auth/login', {
          method: 'POST',
          body: JSON.stringify({
            email: email.trim(),
            password: trimmedPassword,
            tenant_id: trimmedTenant,
            totp_code: totpCode.trim() || null,
            portal: 'admin',
          }),
        });
      }
      if (r.data?.requires_2fa) {
        setNeeds2fa(true);
        setChallengeToken(r.data.challenge_token);
        setMethods(r.data.methods || ['totp']);
        setTotpCode('');
        return;
      }
      await finishLogin(r.data);
    } catch (err: any) {
      const detail = err.detail;
      const code = typeof detail === 'object' && detail ? detail.code : null;
      if (err.status === 403 && (code === 'USE_USER_SIGN_IN' || code === 'USE_ADMIN_SIGN_IN')) {
        pickMode(code === 'USE_USER_SIGN_IN' ? 'user' : 'admin');
        setError(code === 'USE_USER_SIGN_IN' ? 'This is a staff account. Sign in here with your username or email.' : 'This is an owner or admin account. Sign in here with your company code.');
        return;
      }
      if (err.status === 403 && code === 'EMAIL_NOT_VERIFIED') {
        setNeedsEmailVerify(true);
        setVerifyMessage('');
        setError(detail?.message || 'Verify your email before signing in');
        return;
      }
      const raw = String(err.message || '');
      if (!raw || /failed to fetch|networkerror|load failed|did not respond|could not reach the server|you are offline/i.test(raw)) {
        const again = await probeApi();
        if (again !== 'online') await openPreparedTill();
        else setError(unreachableApiMessage('/auth/login'));
        return;
      }
      setError(raw || 'Login failed');
    } finally {
      setBusy(false);
    }
  }

  async function resendVerification() {
    setError('');
    setVerifyMessage('');
    setDebugVerifyToken('');
    const trimmedTenant = tenant.trim();
    if (!trimmedTenant) {
      setError('Login tenant is required');
      return;
    }
    setBusy(true);
    try {
      const r = await api('/auth/resend-verification', {
        method: 'POST',
        body: JSON.stringify({ email: email.trim(), tenant_id: trimmedTenant }),
      });
      setVerifyMessage(r.message || 'If verification is needed, a link was sent');
      if (r.data?.verification_token) {
        setDebugVerifyToken(String(r.data.verification_token));
      }
    } catch (err: any) {
      setError(err.message || 'Unable to resend verification');
    } finally {
      setBusy(false);
    }
  }

  const showTotp = !needs2fa || methods.includes('totp') || methods.length === 0;
  const showPasskey = needs2fa && methods.includes('webauthn');

  return (
    <div className="login-stage">
      <div className="login-stage-bg" aria-hidden>
        <span className="login-orb login-orb-a" />
        <span className="login-orb login-orb-b" />
        <span className="login-grid" />
      </div>

      <div className="login login-split">
        <div className="login-aside">
          <LoginBrandLogo />
          <p className="login-tagline">One System. Total Business Control.</p>
        </div>
        <div className="login-main">
        <h1 className="login-heading">Sign in</h1>
        <p className="login-lead">
          {mode === 'admin' ? (localCompany ? 'Owners and admins: use your email and password.' : 'Owners and admins: use your company code.') : 'Staff: use the username or email your admin gave you.'}
        </p>

        {!needs2fa ? (
          <div className="login-tabs" role="tablist" aria-label="Who is signing in">
            <button type="button" role="tab" aria-selected={mode === 'admin'} className={mode === 'admin' ? 'on' : ''} onClick={() => pickMode('admin')} disabled={busy}>
              Admin
            </button>
            <button type="button" role="tab" aria-selected={mode === 'user'} className={mode === 'user' ? 'on' : ''} onClick={() => pickMode('user')} disabled={busy}>
              User
            </button>
          </div>
        ) : null}

        {!needs2fa && mode === 'user' && offlineTill ? (
          <div className="login-offline-till" role="status" aria-label="Offline till">
            <p>
              <strong>No internet.</strong> This till is ready to keep selling for <strong>{offlineTill.name}</strong>. Sales are saved
              here and upload when the internet is back.
            </p>
            <button type="button" className="login-primary" aria-label="Open the till offline" onClick={() => router.replace('/pos')}>
              Open the till
            </button>
          </div>
        ) : null}
        {!needs2fa && mode === 'admin' && noInternet ? (
          <p className="login-hint login-offline-note" role="status">
            Admin sign-in needs internet. Staff on a till prepared for offline selling use the User tab.
          </p>
        ) : null}

        <form className="login-form" onSubmit={go}>
          {!needs2fa && mode === 'user' && (
            <>
              <label className="login-field">
                <span>Username or email</span>
                <input
                  aria-label="Login username or email"
                  value={loginName}
                  onChange={(e) => setLoginName(e.target.value)}
                  placeholder="e.g. ama.owusu"
                  autoComplete="username"
                  autoCapitalize="none"
                  spellCheck={false}
                  required
                  disabled={busy}
                />
              </label>
              <label className="login-field">
                <span>Password</span>
                <span className="login-pass">
                  <input
                    type={showPassword ? 'text' : 'password'}
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    placeholder="Enter your password"
                    autoComplete="current-password"
                    aria-label="Login password"
                    autoCapitalize="none"
                    spellCheck={false}
                    required
                    disabled={busy}
                  />
                  <button
                    type="button"
                    className="login-pass-toggle"
                    aria-label={showPassword ? 'Hide password' : 'Show password'}
                    aria-pressed={showPassword}
                    title={showPassword ? 'Hide password' : 'Show password'}
                    onClick={() => setShowPassword((v) => !v)}
                    disabled={busy}
                  >
                    {showPassword ? (
                      <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                        <path d="M3 3l18 18" />
                        <path d="M10.6 5.1A10.5 10.5 0 0 1 12 5c6.5 0 10 7 10 7a17.6 17.6 0 0 1-3.2 4.1" />
                        <path d="M6.6 6.6C3.8 8.4 2 12 2 12s3.5 7 10 7a9.7 9.7 0 0 0 5.4-1.6" />
                        <path d="M9.9 9.9a3 3 0 0 0 4.2 4.2" />
                      </svg>
                    ) : (
                      <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                        <path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12z" />
                        <circle cx="12" cy="12" r="3" />
                      </svg>
                    )}
                  </button>
                </span>
              </label>
              <p className="login-forgot login-forgot-note">Forgot your password? Ask your admin to set a new one.</p>
            </>
          )}
          {!needs2fa && mode === 'admin' && (
            <>
              {localCompany ? (
                localCompany.name ? <p className="login-hint" aria-label="Company">{localCompany.name}</p> : null
              ) : (
                <label className="login-field">
                  <span>Company code</span>
                  <input
                    aria-label="Login tenant"
                    value={tenant}
                    onChange={(e) => setTenant(e.target.value)}
                    placeholder="Your company code"
                    autoComplete="organization"
                    required
                    disabled={busy}
                  />
                </label>
              )}
              <label className="login-field">
                <span>Email</span>
                <input
                  aria-label="Login email"
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  placeholder="you@company.com"
                  type="email"
                  autoComplete="username"
                  required
                  disabled={busy}
                />
              </label>
              <label className="login-field">
                <span>Password</span>
                <span className="login-pass">
                  <input
                    type={showPassword ? 'text' : 'password'}
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    placeholder="Enter your password"
                    autoComplete="current-password"
                    aria-label="Login password"
                    autoCapitalize="none"
                    spellCheck={false}
                    required
                    disabled={busy}
                  />
                  <button
                    type="button"
                    className="login-pass-toggle"
                    aria-label={showPassword ? 'Hide password' : 'Show password'}
                    aria-pressed={showPassword}
                    title={showPassword ? 'Hide password' : 'Show password'}
                    onClick={() => setShowPassword((v) => !v)}
                    disabled={busy}
                  >
                    {showPassword ? (
                      <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                        <path d="M3 3l18 18" />
                        <path d="M10.6 5.1A10.5 10.5 0 0 1 12 5c6.5 0 10 7 10 7a17.6 17.6 0 0 1-3.2 4.1" />
                        <path d="M6.6 6.6C3.8 8.4 2 12 2 12s3.5 7 10 7a9.7 9.7 0 0 0 5.4-1.6" />
                        <path d="M9.9 9.9a3 3 0 0 0 4.2 4.2" />
                      </svg>
                    ) : (
                      <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                        <path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12z" />
                        <circle cx="12" cy="12" r="3" />
                      </svg>
                    )}
                  </button>
                </span>
              </label>
              <p className="login-forgot">
                <Link
                  href={`/forgot-password${tenant ? `?tenant=${encodeURIComponent(tenant)}` : ''}${email ? `${tenant ? '&' : '?'}email=${encodeURIComponent(email)}` : ''}`}
                >
                  Forgot password?
                </Link>
              </p>
            </>
          )}

          {needs2fa && (
            <input
              type="hidden"
              value={challengeToken}
              readOnly
              aria-label="2FA challenge token"
            />
          )}

          {needs2fa && showTotp && (
            <label className="login-field">
              <span>Authenticator code</span>
              <p className="login-hint">Enter the 6-digit code from your authenticator app, or a backup code.</p>
              <input
                aria-label="2FA code"
                value={totpCode}
                onChange={(e) => setTotpCode(e.target.value)}
                placeholder="000000"
                inputMode="numeric"
                autoComplete="one-time-code"
                required={methods.includes('totp') && !methods.includes('webauthn')}
                autoFocus
                disabled={busy}
              />
            </label>
          )}

          {showPasskey && <p className="login-hint">Or continue with a registered passkey.</p>}

          <div className={!needs2fa && mode === 'admin' ? 'login-submit-row' : undefined}>
            <button className="login-primary" type="submit" aria-label="Sign in" disabled={busy || !ready} aria-busy={busy}>
              {busy
                ? 'Signing in…'
                : needs2fa
                  ? methods.includes('totp')
                    ? 'Verify & continue'
                    : 'Continue'
                  : 'Sign in'}
            </button>
            {!needs2fa && mode === 'admin' && (
              <button
                className={bioReady ? 'login-bio is-on' : 'login-bio is-off'}
                type="button"
                onClick={() => passwordlessSignIn('biometric')}
                aria-label="Sign in with biometric"
                title={bioReady ? 'Sign in with fingerprint, face or device lock' : 'Fingerprint is not turned on for this device yet. Turn it on in Security after you sign in.'}
                disabled={busy}
              >
                <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                  <path d="M12 11v3a6 6 0 0 1-1 3.3" />
                  <path d="M8.5 14a3.5 3.5 0 0 1 7 0c0 2.2-.5 4.3-1.5 6" />
                  <path d="M5 14a7 7 0 0 1 14 0c0 1.4-.1 2.7-.4 4" />
                  <path d="M3.5 9.5A9.5 9.5 0 0 1 12 4a9.5 9.5 0 0 1 8.5 5.5" />
                  <path d="M5 18.5c.3-1 .5-2.3.5-3.5" />
                </svg>
              </button>
            )}
          </div>


          {showPasskey && (
            <button
              className="login-secondary"
              type="button"
              onClick={verifyPasskey}
              aria-label="Use passkey"
              disabled={busy}
            >
              {busy ? 'Working…' : 'Use passkey'}
            </button>
          )}

          {needs2fa && (
            <button
              className="login-ghost"
              type="button"
              aria-label="Back to sign in"
              onClick={() => {
                setNeeds2fa(false);
                setChallengeToken('');
                setTotpCode('');
                setMethods([]);
              }}
            >
              Back to sign in
            </button>
          )}

          {error && <p className="login-error" role="alert">{error}</p>}
          {needsEmailVerify && (
            <div className="login-verify-box">
              <p className="login-hint">
                Check your inbox for a verification link, or resend one below.
              </p>
              <button
                className="login-secondary"
                type="button"
                onClick={resendVerification}
                aria-label="Resend verification email"
                disabled={busy}
              >
                {busy ? 'Sending…' : 'Resend verification email'}
              </button>
              <Link className="login-ghost" href="/verify-email" style={{ display: 'block', textAlign: 'center' }}>
                Open verify page
              </Link>
              {verifyMessage && (
                <p className="login-success" role="status">
                  {verifyMessage}
                </p>
              )}
              {debugVerifyToken && (
                <p className="login-hint">
                  Dev verify link:{' '}
                  <Link href={`/verify-email?token=${encodeURIComponent(debugVerifyToken)}`}>
                    Open verify form
                  </Link>
                </p>
              )}
            </div>
          )}
        </form>

        <p className="login-foot">
          <a href="https://ribdigihouse.com" target="_blank" rel="noopener noreferrer">
            A Ribdigi House Product
          </a>
        </p>
        </div>
      </div>
      <ErrorCenter />
    </div>
  );
}
