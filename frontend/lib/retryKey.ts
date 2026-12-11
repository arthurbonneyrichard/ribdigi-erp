/**
 * One retry key per attempted action. If the answer never arrives (timeout, dropped line, server
 * error), sending the same thing again reuses the key, so the server returns the first result
 * instead of booking it twice. Once the server answers clearly, the key is dropped, so a second
 * real payment of the same amount is a new action.
 */
export const RETRY_HEADER = 'Idempotency-Key';
export const RETRY_WINDOW_MS = 15 * 60 * 1000;

// Must match the routes decorated with @idempotent in the backend.
const GUARDED: RegExp[] = [
  /^\/sales\/payments$/,
  /^\/customers\/[^/]+\/payments$/,
  /^\/suppliers\/[^/]+\/payments$/,
  /^\/expenses$/,
  /^\/expenses\/[^/]+\/approve$/,
  /^\/accounting\/(journal-entries|transfers|opening-balances)$/,
  /^\/inventory\/(stock-in|stock-out|opening-stock)$/,
  /^\/inventory\/adjust\/[^/]+$/,
  /^\/sales\/invoices(\/[^/]+\/post)?$/,
  /^\/sales\/returns(\/[^/]+\/post)?$/,
  /^\/purchasing\/grn$/,
  /^\/purchasing\/invoices(\/[^/]+\/approve)?$/,
  /^\/purchasing\/returns(\/[^/]+\/post)?$/,
  /^\/pos\/sales\/[^/]+\/returns$/,
  /^\/pos\/sales\/[^/]+\/returns\/approval-request$/,
  /^\/pos\/return-requests\/[^/]+\/give$/,
  /^\/approvals\/requests\/(stock-adjust|stock-out|journal)$/,
  /^\/pos\/layaways(\/[^/]+\/(payments|cancel))?$/,
  /^\/bakery\/sales\/[^/]+\/refund$/,
  /^\/bakery\/orders\/[^/]+\/part-payment$/,
  /^\/bakery\/(trade\/customers|suppliers)\/[^/]+\/payments$/,
  /^\/gym\/(shop\/)?sales\/[^/]+\/refund$/,
  /^\/hotel\/invoices\/[^/]+\/payments$/,
  /^\/hotel\/(shop\/)?sales\/[^/]+\/refund$/,
  /^\/restaurant\/orders\/[^/]+\/refund$/,
];

export function isGuardedWrite(method: string, path: string): boolean {
  if (method.toUpperCase() !== 'POST') return false;
  const bare = path.split('?')[0];
  return GUARDED.some((rule) => rule.test(bare));
}

type Store = Pick<Storage, 'getItem' | 'setItem' | 'removeItem'>;
const memory = new Map<string, string>();
const memoryStore: Store = {
  getItem: (k) => memory.get(k) ?? null,
  setItem: (k, v) => void memory.set(k, v),
  removeItem: (k) => void memory.delete(k),
};

function store(): Store {
  try {
    if (typeof sessionStorage !== 'undefined') return sessionStorage;
  } catch {
    /* storage blocked */
  }
  return memoryStore;
}

function hash(text: string): string {
  let a = 5381;
  let b = 52711;
  for (let i = 0; i < text.length; i += 1) {
    const c = text.charCodeAt(i);
    a = (Math.imul(a, 33) ^ c) >>> 0;
    b = (Math.imul(b, 31) + c) >>> 0;
  }
  return `${a.toString(36)}${b.toString(36)}${text.length.toString(36)}`;
}

export function slotFor(tenant: string, path: string, body: unknown): string {
  return `ribdigi:retry:${tenant || '_'}:${hash(`${path}\n${typeof body === 'string' ? body : ''}`)}`;
}

function newKey(): string {
  const uuid = typeof crypto !== 'undefined' && 'randomUUID' in crypto ? crypto.randomUUID() : null;
  return uuid || `web-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 12)}`;
}

export function keyFor(slot: string, now = Date.now()): string {
  const [saved, at] = (store().getItem(slot) || '').split('|');
  if (saved && now - Number(at) < RETRY_WINDOW_MS) return saved;
  const key = newKey();
  try {
    store().setItem(slot, `${key}|${now}`);
  } catch {
    memoryStore.setItem(slot, `${key}|${now}`);
  }
  return key;
}

/** Drop the key once the outcome is known. Unknown outcomes keep it, so a repeat cannot double up. */
export function settle(slot: string, status: number, code?: string): void {
  if (status >= 500) return;
  if (status === 409 && (code === 'IDEMPOTENCY_IN_PROGRESS' || code === 'IDEMPOTENCY_UNCONFIRMED')) return;
  store().removeItem(slot);
}
