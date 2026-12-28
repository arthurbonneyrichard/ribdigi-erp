/**
 * Lifetime plans and prices (Ghana cedis, paid once). One table, mirrored in backend/app/lifetime_plans.py.
 * A plan is a number of devices per branch, counting the main computer. A licence without a plan (every licence issued before
 * plans existed) has no limits, exactly as before.
 */
export type PlanCode = 'starter' | 'business';

export const PLANS: Record<PlanCode, { label: string; priceGhs: number; devicesPerBranch: number }> = {
  starter: { label: 'Starter', priceGhs: 3500, devicesPerBranch: 2 },
  business: { label: 'Business', priceGhs: 6500, devicesPerBranch: 8 },
};
export const EXTRA_BRANCH_PRICE_GHS = 3000;
export const MAX_EXTRA_BRANCHES = 50;

export type PlanFields = { plan?: PlanCode; extraBranches?: number };
export type PlanLimits = {
  /** Branches (stores) this licence may have. null = no limit. */
  branches: number | null;
  /** Devices in total, counting the main computer. null = no limit. */
  devices: number | null;
  /** Other devices that may use the shop-network door at once (the main computer is not one of them). null = no limit. */
  otherDevices: number | null;
};

export function isPlanCode(x: unknown): x is PlanCode {
  return x === 'starter' || x === 'business';
}

export function limitsFor(l: PlanFields): PlanLimits {
  if (!l.plan) return { branches: null, devices: null, otherDevices: null };
  const branches = 1 + (l.extraBranches ?? 0);
  const devices = PLANS[l.plan].devicesPerBranch * branches;
  return { branches, devices, otherDevices: Math.max(1, devices - 1) };
}

export function priceOf(l: PlanFields): number | null {
  if (!l.plan) return null;
  return PLANS[l.plan].priceGhs + (l.extraBranches ?? 0) * EXTRA_BRANCH_PRICE_GHS;
}

/**
 * How many other devices may use the shop-network door at once. With a plan the licence sets it and the environment variable
 * (RIBDIGI_LAN_MAX_DEVICES, 1 to 50) can only lower it. Without a plan the variable or the default of 5 applies, as before.
 */
export function doorLimit(fromPlan: number | null | undefined, envValue: string | undefined, fallback = 5): number {
  const n = Number(envValue);
  const env = Number.isInteger(n) && n >= 1 && n <= 50 ? n : null;
  if (fromPlan !== null && fromPlan !== undefined) return env === null ? fromPlan : Math.min(env, fromPlan);
  return env ?? fallback;
}
