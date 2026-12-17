/* Menus per business type. A change to shared navigation code that alters another industry's menu fails here.
 * After an intended menu change run:  UPDATE_NAV_GOLDEN=1 npm run test:offline  and review the JSON diff. */
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';
import {
  BAKERY_NAV_GROUPS,
  FMCG_NAV_GROUPS,
  GYM_NAV_GROUPS,
  HOTEL_NAV_GROUPS,
  HRM_NAV_GROUPS,
  RESTAURANT_NAV_GROUPS,
  filterNavForIndustry,
  industryNavHrefOk,
} from './tenantNav';

const GROUPS = {
  restaurant: RESTAURANT_NAV_GROUPS,
  hotel: HOTEL_NAV_GROUPS,
  bakery: BAKERY_NAV_GROUPS,
  fmcg: FMCG_NAV_GROUPS,
  gym: GYM_NAV_GROUPS,
  hrm: HRM_NAV_GROUPS,
};
const INDUSTRIES = ['retail', 'wholesale', 'pharmacy', 'restaurant', 'hotel', 'bakery', 'fmcg', 'gym', 'hrm'];
// HR is one engine shared by every business type, so /hrm is not treated as another desk.
const DESK_PREFIXES = ['restaurant', 'hotel', 'bakery', 'fmcg', 'gym'];
const ALL_ITEMS = Object.values(GROUPS).flatMap((groups) => groups.flatMap((group) => group.items));

function menus() {
  const out: Record<string, string[]> = {};
  for (const [industry, groups] of Object.entries(GROUPS)) {
    out[industry] = groups.flatMap((group) =>
      filterNavForIndustry(group.items, industry).map(([label, href, module]) => `${group.id} | ${label} | ${href} | ${module}`),
    );
  }
  return out;
}

test('no industry is shown another desk', () => {
  for (const industry of INDUSTRIES) {
    for (const [label, href] of filterNavForIndustry(ALL_ITEMS, industry)) {
      const desk = DESK_PREFIXES.find((d) => href === `/${d}` || href.startsWith(`/${d}/`) || href.startsWith(`/${d}?`));
      assert.ok(!desk || desk === industry, `${industry} menu offers ${label} (${href})`);
    }
  }
});

test('another industry cannot open a desk by address', () => {
  for (const desk of DESK_PREFIXES) {
    for (const industry of INDUSTRIES) {
      assert.equal(industryNavHrefOk(`/${desk}`, industry), industry === desk, `${industry} -> /${desk}`);
    }
  }
  assert.equal(industryNavHrefOk('/pos', 'restaurant'), false);
  assert.equal(industryNavHrefOk('/pos', 'hotel'), false);
});

test('each desk menu matches the reviewed copy', () => {
  const file = path.join(process.env.RIBDIGI_FRONTEND_ROOT || process.cwd(), 'lib', 'industryNav.golden.json');
  const now = menus();
  if (process.env.UPDATE_NAV_GOLDEN === '1') fs.writeFileSync(file, `${JSON.stringify(now, null, 2)}\n`);
  const golden = JSON.parse(fs.readFileSync(file, 'utf8')) as Record<string, string[]>;
  for (const industry of Object.keys(GROUPS)) assert.deepEqual(now[industry], golden[industry], `${industry} menu changed`);
});
