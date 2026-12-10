/**
 * One place that decides how every failure is told to the person using the ERP.
 * No React here: components/ErrorCenter.tsx subscribes and draws the pop-ups.
 * Text is ours or the already-sanitised message from `formatApiError`; never raw server internals.
 */

export type Severity = 'critical' | 'error' | 'warning' | 'info' | 'success';
export type NoticeAction = 'retry-connection' | 'reload';

export type Notice = {
  key: string;
  severity: Severity;
  title: string;
  message: string;
  advice: string;
  /** What happened to the person's work. */
  saved?: string;
  operation?: string;
  reference?: string;
  actions?: NoticeAction[];
  /** Request path, so a later success can allow the same pop-up again. */
  source?: string;
  /** A user action (a save). Shown again every time it fails; page loads and polls are shown once until they work. */
  repeatable?: boolean;
};

export type AlertState = { dialogs: Notice[]; banners: Notice[]; toasts: Notice[] };

/** What goes into the company's error log. */
export type FailureEvent = {
  kind: 'request' | 'network' | 'timeout' | 'page' | 'printer' | 'sync';
  severity: 'critical' | 'error' | 'warning';
  title: string;
  message: string;
  method?: string;
  path?: string;
  status_code?: number;
  error_code?: string;
  reference?: string;
};

let recorder: ((event: FailureEvent) => void) | null = null;
const unrecorded: FailureEvent[] = [];

export function recordFailure(event: FailureEvent) {
  if (recorder) recorder(event);
  else if (unrecorded.length < 10) unrecorded.push(event);
}

export function setFailureRecorder(fn: (event: FailureEvent) => void) {
  recorder = fn;
  unrecorded.splice(0).forEach(fn);
}

const RANK: Record<Severity, number> = { critical: 0, error: 1, warning: 2, info: 3, success: 4 };
export const CONNECTION_KEY = 'connection';

let state: AlertState = { dialogs: [], banners: [], toasts: [] };
const muted = new Map<string, string>();
const listeners = new Set<(s: AlertState) => void>();
let connection: Notice | null = null;

function emit() {
  listeners.forEach((fn) => fn(state));
}

export function subscribeAlerts(fn: (s: AlertState) => void): () => void {
  listeners.add(fn);
  fn(state);
  return () => {
    listeners.delete(fn);
  };
}

export function alertState(): AlertState {
  return state;
}

export function resetAlerts() {
  state = { dialogs: [], banners: [], toasts: [] };
  muted.clear();
  connection = null;
  emit();
}

const without = (list: Notice[], key: string) => list.filter((n) => n.key !== key);

export function raiseNotice(notice: Notice, as: 'dialog' | 'banner' | 'toast' = 'dialog') {
  if (as === 'toast') {
    state = { ...state, toasts: [...without(state.toasts, notice.key), notice] };
    emit();
    return;
  }
  if (state.dialogs.some((n) => n.key === notice.key)) return;
  if (as === 'banner') {
    if (muted.has(notice.key) || state.banners.some((n) => n.key === notice.key)) return;
    state = { ...state, banners: [...state.banners, notice] };
    emit();
    return;
  }
  // Already acknowledged and still failing: stay quiet until it works again.
  if (!notice.repeatable && muted.has(notice.key)) return;
  // The one on screen stays put; the rest wait in order of how serious they are.
  const [first, ...rest] = [...state.dialogs, notice];
  rest.sort((a, b) => RANK[a.severity] - RANK[b.severity]);
  state = { ...state, dialogs: [first, ...rest], banners: without(state.banners, notice.key) };
  emit();
}

export function dismissNotice(key: string) {
  const shown = state.dialogs.find((n) => n.key === key);
  const closed = shown || state.banners.find((n) => n.key === key);
  if (closed && !closed.repeatable) muted.set(key, closed.source || '');
  let banners = without(state.banners, key);
  // A lost connection stays visible after its pop-up is closed.
  if (key === CONNECTION_KEY && shown && connection) banners = [...banners, connection];
  state = { dialogs: without(state.dialogs, key), banners, toasts: without(state.toasts, key) };
  emit();
}

/** Bars belong to the screen that raised them; a lost connection follows the person around. */
export function leaveScreen() {
  if (!state.banners.some((n) => n.key !== CONNECTION_KEY)) return;
  state = { ...state, banners: state.banners.filter((n) => n.key === CONNECTION_KEY) };
  emit();
}

export function connectionLost(kind: 'offline' | 'unreachable', message: string, quiet = false) {
  if (connection) return;
  connection = {
    key: CONNECTION_KEY,
    severity: 'critical',
    title: kind === 'offline' ? 'NO NETWORK CONNECTION' : 'SERVER UNREACHABLE',
    message,
    advice:
      kind === 'offline'
        ? 'Check your Wi-Fi, network cable or mobile data, then press Retry connection.'
        : 'Check your network connection. If other websites work, wait a moment and press Retry connection.',
    actions: ['retry-connection'],
  };
  muted.delete(CONNECTION_KEY);
  recordFailure({ kind: 'network', severity: 'critical', title: connection.title, message });
  raiseNotice(connection, quiet ? 'banner' : 'dialog');
}

export function isConnectionDown(): boolean {
  return connection !== null;
}

export function connectionRestored() {
  if (!connection) return;
  connection = null;
  muted.delete(CONNECTION_KEY);
  state = { ...state, dialogs: without(state.dialogs, CONNECTION_KEY), banners: without(state.banners, CONNECTION_KEY) };
  raiseNotice(
    {
      key: 'connection-restored',
      severity: 'success',
      title: 'CONNECTION RESTORED',
      message: 'Your connection has been restored. You can continue working.',
      advice: '',
    },
    'toast',
  );
}

const MODULES: Record<string, string> = {
  auth: 'Sign-in', pos: 'Point of Sale', sales: 'Sales', inventory: 'Inventory', products: 'Products', catalog: 'Products',
  purchasing: 'Purchasing', suppliers: 'Suppliers', customers: 'Customers', credit: 'Credit and payments',
  accounting: 'Accounting', expenses: 'Expenses', tax: 'Tax', reports: 'Reports', stores: 'Stores', users: 'Users',
  restaurant: 'Restaurant', hotel: 'Hotel', bakery: 'Bakery', fmcg: 'Distribution', gym: 'Gym', hrm: 'HR',
  hospital: 'Pharmacy', printers: 'Printers', backup: 'Backup', ecommerce: 'Online store', platform: 'Platform',
  settings: 'Settings', tenants: 'Company', notifications: 'Notifications', integrations: 'Integrations', ai: 'AI assistant',
};

export function moduleName(path: string): string {
  const first = path.split('?')[0].split('/').filter(Boolean)[0] || '';
  return MODULES[first] || '';
}

export type Failure = {
  path: string;
  method: string;
  /** Undefined when no answer came back from the server. */
  status?: number;
  network?: 'offline' | 'unreachable' | 'timeout';
  message: string;
  code?: string;
  reference?: string;
  /** The request carries a retry key, so the server will not book the same thing twice. */
  retryProtected?: boolean;
};

/**
 * 'queues-offline': the caller keeps the work on the device when the browser is offline.
 * 'sells-offline': a till sale that can carry on without the server, so a lost connection only shows a bar.
 */
export type DialogMode = false | 'banner' | 'queues-offline' | 'sells-offline' | undefined;

const isWrite = (method: string) => !['GET', 'HEAD', 'OPTIONS'].includes(method.toUpperCase());
export const UNCONFIRMED = 'Not confirmed as saved. Check the list before trying again.';
export const TILL_UNCONFIRMED = 'The server has not confirmed this. The till shows whether it was saved on this device.';
export const SAFE_TO_REPEAT = 'Not confirmed as saved. Pressing the same button again, with nothing changed, will not record it twice.';
const REPEAT_ADVICE = 'Check your connection, then press the same button again within 15 minutes. If you change anything or close this window, look for the record first.';

/** The server answered a repeat with the first result. */
export function savedBefore(path: string) {
  raiseNotice(
    {
      key: `saved-before:${path}`,
      severity: 'info',
      title: 'ALREADY SAVED',
      message: 'This had already been recorded. Nothing was booked twice.',
      advice: '',
      operation: moduleName(path),
    },
    'toast',
  );
}

/** Answers from the retry protection, which say more than a plain conflict. */
function retryAnswer(code?: string): Pick<Notice, 'severity' | 'title' | 'advice' | 'saved'> | null {
  if (code === 'IDEMPOTENCY_UNCONFIRMED') {
    return { severity: 'error', title: 'MAY ALREADY BE SAVED', saved: UNCONFIRMED, advice: 'Do not enter it again until you have checked the related list or record.' };
  }
  if (code === 'IDEMPOTENCY_IN_PROGRESS') {
    return { severity: 'warning', title: 'STILL SAVING', saved: 'The first attempt is still being saved.', advice: 'Wait a few seconds, then press the same button once more.' };
  }
  if (code === 'IDEMPOTENCY_KEY_REUSED') {
    return { severity: 'error', title: 'CHECK BEFORE RETRYING', saved: 'This attempt saved nothing.', advice: 'See whether the earlier entry is in the list. If it is not, press the button again.' };
  }
  return null;
}

// Only the screens that keep unsent sales on the device. Other desk screens are ordinary pages.
const TILL_SCREENS = ['/pos', '/restaurant/till', '/bakery'];

export function isTillScreen(pathname: string): boolean {
  return TILL_SCREENS.includes(pathname.replace(/\/+$/, ''));
}

/** Failures that are not errors to the person, or that already have their own pop-up. */
export function isHandledElsewhere(f: Failure): boolean {
  if (f.path.startsWith('/printers/receipts')) return true; // the receipt printer overlay has its own Retry printing
  if (f.path === '/error-reports' && isWrite(f.method)) return true; // a report that fails must not make another
  if (f.status === 423 && !f.path.startsWith('/auth/')) return true; // till passcode screen
  if (f.status === 403 && (f.code === 'TILL_ONLY' || /2fa enrollment/i.test(f.message))) return true;
  if (f.status === 403 && f.code === 'PACKAGE_UPGRADE_REQUIRED') return true; // the upgrade pop-up, or the locked-page screen
  if (f.status === 401 && !f.path.startsWith('/auth/')) return true; // refreshed, or the session-expired notice
  return false;
}

function describe(f: Failure): Pick<Notice, 'severity' | 'title' | 'advice' | 'actions'> {
  const signIn = f.path.startsWith('/auth/');
  const s = f.status;
  if (f.network === 'timeout') return { severity: 'error', title: 'REQUEST TIMED OUT', advice: 'Check your connection, then try again.' };
  if (s === undefined) return { severity: 'error', title: 'COULD NOT REACH THE SERVER', advice: 'Check your connection, then try again.' };
  if (s === 401) return { severity: 'error', title: 'SIGN-IN FAILED', advice: 'Check your username or email and your password, then try again.' };
  if (s === 403) {
    return signIn
      ? { severity: 'error', title: 'SIGN-IN NOT ALLOWED', advice: 'Follow the message above, or ask your administrator.' }
      : { severity: 'error', title: 'ACCESS DENIED', advice: 'Ask your administrator to give you this permission.' };
  }
  if (s === 404) return { severity: 'warning', title: 'NOT FOUND', advice: 'Reload the page. The record may have been moved or removed.', actions: ['reload'] };
  if (/insufficient.*stock|not enough stock|out of stock/i.test(`${f.code || ''} ${f.message}`)) {
    return { severity: 'error', title: 'NOT ENOUGH STOCK', advice: 'Reduce the quantity or receive more stock, then try again.' };
  }
  if (s === 409) {
    return { severity: 'error', title: 'ACTION NOT COMPLETED', advice: 'Read the message above. Reload the page if someone else may have changed this record.', actions: ['reload'] };
  }
  if (s === 423) return { severity: 'error', title: 'ACCOUNT LOCKED', advice: 'Wait, then try again, or ask your administrator to unlock the account.' };
  if (s === 429) return { severity: 'warning', title: 'TOO MANY ATTEMPTS', advice: 'Wait a minute, then try again.' };
  if (s === 413) return { severity: 'error', title: 'FILE TOO LARGE', advice: 'Choose a smaller file and try again.' };
  if (s >= 500) {
    return { severity: 'error', title: 'SERVER PROBLEM', advice: 'Wait a moment, then try again. If it keeps happening, give your administrator the reference number.' };
  }
  return { severity: 'error', title: 'CHECK THE DETAILS', advice: 'Correct what the message describes, then try again.' };
}

/** Tell the person about a failed request. `screen` is the page they are on. */
export function reportFailure(f: Failure, mode: DialogMode = undefined, screen = '') {
  if (isHandledElsewhere(f)) return;
  const signIn = f.path.startsWith('/auth/');
  const write = isWrite(f.method) && !signIn;

  if (f.network === 'offline' || f.network === 'unreachable') {
    // A save that may or may not have arrived needs its own pop-up. Tills keep unsent sales on the
    // device and say so themselves, so there the connection notice is enough.
    const queued = mode === 'queues-offline' && f.network === 'offline';
    const unconfirmed = write && !isTillScreen(screen) && !queued && (mode === undefined || mode === 'queues-offline');
    connectionLost(f.network, f.message, unconfirmed || mode === false || mode === 'banner' || mode === 'sells-offline');
    if (!unconfirmed) return;
  }
  if (mode === false) return;
  // Pages load optional things a role may not see. One quiet bar says so; a refused save still pops up.
  if (!write && !signIn && f.status === 403 && /^missing permission/i.test(f.message)) {
    raiseNotice(
      {
        key: 'hidden-by-role',
        severity: 'warning',
        title: 'SOME ITEMS ARE HIDDEN',
        message: 'Your role does not include part of this screen. Ask your administrator if you need it.',
        advice: '',
        source: f.path,
      },
      'banner',
    );
    return;
  }
  const onTill = isTillScreen(screen);

  const kind = describe(f);
  const uncertain = write && (f.status === undefined || f.status >= 500);
  // A till may have kept the sale on the device, so point at what the till says instead of the server list.
  const tillTimeout = uncertain && onTill && f.network === 'timeout';
  const repeatSafe = uncertain && !tillTimeout && Boolean(f.retryProtected);
  const answered = retryAnswer(f.code);
  const saved = signIn ? undefined : tillTimeout ? TILL_UNCONFIRMED : uncertain ? UNCONFIRMED : write ? 'This action was not completed.' : 'Nothing was changed.';
  if (!signIn) {
    recordFailure({
      kind: f.network === 'timeout' ? 'timeout' : f.network ? 'network' : 'request',
      severity: kind.severity === 'warning' ? 'warning' : kind.severity === 'critical' ? 'critical' : 'error',
      title: kind.title,
      message: f.message,
      method: f.method.toUpperCase(),
      path: f.path,
      status_code: f.status,
      error_code: f.code,
      reference: f.reference,
    });
  }
  raiseNotice(
    {
      key: `${f.status ?? f.network}:${f.message}`,
      ...kind,
      message: repeatSafe ? f.message.replace(/ Check before trying again\.$/, '') : f.message,
      advice: tillTimeout
        ? 'Look at the till status before ringing the sale again.'
        : repeatSafe
          ? REPEAT_ADVICE
          : uncertain
            ? 'Open the related list or record and see whether it is there. Try again only if it is not.'
            : kind.advice,
      saved: repeatSafe ? SAFE_TO_REPEAT : saved,
      ...(answered ? { ...answered, actions: undefined } : {}),
      operation: moduleName(f.path),
      reference: f.reference,
      source: f.path,
      repeatable: write || signIn,
    },
    mode === 'banner' ? 'banner' : 'dialog',
  );
}

/** A request worked: allow its pop-up again if it fails later, and clear a lost connection. */
export function reportSuccess(path: string) {
  muted.forEach((source, key) => {
    if (source === path) muted.delete(key);
  });
  if (state.banners.some((n) => n.source === path)) {
    state = { ...state, banners: state.banners.filter((n) => n.source !== path) };
    emit();
  }
  connectionRestored();
}

export function sessionEndNotice(reason: string | null): Notice | null {
  if (reason !== 'session_expired' && reason !== 'idle') return null;
  return {
    key: 'session-ended',
    severity: 'warning',
    title: 'SESSION EXPIRED',
    message:
      reason === 'idle'
        ? 'You were signed out because the ERP was not used for a while.'
        : 'Your session has expired for security reasons.',
    advice: 'Please sign in again to continue.',
    repeatable: true,
  };
}
