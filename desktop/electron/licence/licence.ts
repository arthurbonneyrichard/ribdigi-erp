/**
 * Licence for the lifetime (own-machine) edition. It is checked on this computer, with no server.
 *
 * A licence is a small JSON file the owner signs with an Ed25519 private key that never leaves the owner.
 * The app only holds the matching public key, so it can check a licence but cannot make one.
 *
 *   { "licence": { v, edition, company, slug, adminEmail, industry, machine, issuedAt, id }, "signature": "<base64>" }
 *
 * `machine` is either a machine code (the licence works on that one computer) or null (any computer).
 * Honest limit: a program that runs on someone's own computer can be changed by that person. This stops casual copying
 * and keeps licences tied to a company and (when asked) a computer. It is not copy protection against a determined cracker.
 */
import crypto from 'node:crypto';
import { MAX_EXTRA_BRANCHES, isPlanCode, type PlanCode } from './plans';

export type LicenceBody = {
  v: 1;
  edition: 'lifetime-local';
  company: string;
  slug: string;
  adminEmail: string;
  industry: string;
  machine: string | null;
  issuedAt: string;
  id: string;
  /** Optional. A licence with a plan is limited to that plan's branches and devices; one without has no limits. */
  plan?: PlanCode;
  extraBranches?: number;
};

export type LicenceCheck =
  | { ok: true; licence: LicenceBody }
  | { ok: false; reason: 'unreadable' | 'bad-signature' | 'wrong-edition' | 'invalid-fields' | 'wrong-machine' };

/** The business types the own-machine edition can be licensed for. Must match the server's VALID_INDUSTRIES. */
export const INDUSTRIES: readonly string[] = ['retail', 'wholesale', 'hotel', 'restaurant', 'fmcg', 'bakery', 'gym', 'hrm', 'pharmacy'];
const SLUG = /^[a-z0-9][a-z0-9-]{1,79}$/;
const EMAIL = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

/** Same bytes on the signing and checking side: keys in a fixed order, no spaces. */
export function canonical(body: LicenceBody): string {
  const base = {
    v: body.v,
    edition: body.edition,
    company: body.company,
    slug: body.slug,
    adminEmail: body.adminEmail,
    industry: body.industry,
    machine: body.machine,
    issuedAt: body.issuedAt,
    id: body.id,
  };
  // The plan is signed too, so it cannot be added, removed or changed after the licence was issued. Old licences have no plan keys.
  return JSON.stringify(body.plan === undefined ? base : { ...base, plan: body.plan, extraBranches: body.extraBranches ?? 0 });
}

export function validFields(b: unknown): b is LicenceBody {
  if (!b || typeof b !== 'object') return false;
  const x = b as Record<string, unknown>;
  return (
    x.v === 1 &&
    x.edition === 'lifetime-local' &&
    typeof x.company === 'string' && x.company.trim().length >= 2 && x.company.length <= 200 &&
    typeof x.slug === 'string' && SLUG.test(x.slug) &&
    typeof x.adminEmail === 'string' && EMAIL.test(x.adminEmail) && x.adminEmail.length <= 200 &&
    typeof x.industry === 'string' && INDUSTRIES.includes(x.industry) &&
    (x.machine === null || (typeof x.machine === 'string' && /^[0-9A-F]{4}(-[0-9A-F]{4}){4}$/.test(x.machine))) &&
    typeof x.issuedAt === 'string' && !Number.isNaN(Date.parse(x.issuedAt)) &&
    typeof x.id === 'string' && /^[A-Za-z0-9-]{8,64}$/.test(x.id) &&
    (x.plan === undefined
      ? x.extraBranches === undefined
      : isPlanCode(x.plan) && Number.isInteger(x.extraBranches) && (x.extraBranches as number) >= 0 && (x.extraBranches as number) <= MAX_EXTRA_BRANCHES)
  );
}

export function signLicence(body: LicenceBody, privateKeyPem: string): string {
  return JSON.stringify(
    { licence: body, signature: crypto.sign(null, Buffer.from(canonical(body)), crypto.createPrivateKey(privateKeyPem)).toString('base64') },
    null,
    2,
  );
}

export function checkLicence(fileText: string, publicKeyPem: string, thisMachine: string): LicenceCheck {
  let parsed: { licence?: unknown; signature?: unknown };
  try {
    parsed = JSON.parse(fileText);
  } catch {
    return { ok: false, reason: 'unreadable' };
  }
  if (!parsed || typeof parsed !== 'object' || typeof parsed.signature !== 'string') return { ok: false, reason: 'unreadable' };
  if (!validFields(parsed.licence)) {
    const e = (parsed.licence as { edition?: unknown } | undefined)?.edition;
    return { ok: false, reason: e !== undefined && e !== 'lifetime-local' ? 'wrong-edition' : 'invalid-fields' };
  }
  const body = parsed.licence;
  let good = false;
  try {
    good = crypto.verify(null, Buffer.from(canonical(body)), crypto.createPublicKey(publicKeyPem), Buffer.from(parsed.signature, 'base64'));
  } catch {
    good = false;
  }
  if (!good) return { ok: false, reason: 'bad-signature' };
  if (body.machine !== null && body.machine !== thisMachine) return { ok: false, reason: 'wrong-machine' };
  return { ok: true, licence: body };
}

/** Turns the computer's own id into a short code a customer can read out. The raw id never leaves the computer. */
export function machineCodeFrom(rawId: string): string {
  const h = crypto.createHash('sha256').update(`ribdigi-local-edition:${rawId.trim().toLowerCase()}`).digest('hex').toUpperCase();
  return [0, 4, 8, 12, 16].map((i) => h.slice(i, i + 4)).join('-');
}

export const REASON_TEXT: Record<Exclude<LicenceCheck, { ok: true }>['reason'], string> = {
  unreadable: 'This file is not a Ribdigi licence.',
  'bad-signature': 'This licence is not genuine, or it was changed after it was issued.',
  'wrong-edition': 'This licence is for a different edition of Ribdigi.',
  'invalid-fields': 'This licence is incomplete.',
  'wrong-machine': 'This licence was issued for a different computer.',
};
