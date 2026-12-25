import type { SyncAuth } from './engine';

const ID_RE = /^[A-Za-z0-9._:-]{1,64}$/;
const TOKEN_RE = /^[A-Za-z0-9._~+/=-]{20,4096}$/;

/** The page is not trusted: the credentials it hands over are checked for shape before the engine uses them. */
export function parseSyncAuth(input: unknown): SyncAuth | null {
  if (!input || typeof input !== 'object' || Array.isArray(input)) return null;
  const a = input as Record<string, unknown>;
  const operator = a.operatorToken === null || a.operatorToken === undefined || a.operatorToken === '' ? null : a.operatorToken;
  if (typeof a.accessToken !== 'string' || !TOKEN_RE.test(a.accessToken)) return null;
  if (typeof a.tenantId !== 'string' || !ID_RE.test(a.tenantId)) return null;
  if (typeof a.userId !== 'string' || !ID_RE.test(a.userId)) return null;
  if (operator !== null && (typeof operator !== 'string' || !TOKEN_RE.test(operator))) return null;
  return { accessToken: a.accessToken, tenantId: a.tenantId, userId: a.userId, operatorToken: operator as string | null, tillLocked: a.tillLocked === true };
}
