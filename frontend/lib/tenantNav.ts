import { dashboardLayout, industryHomePath } from './industryDashboard';
import { industryAllowsModule, INDUSTRY_SPECIFIC_MODULES, moduleEnabledForTenant } from './industryModules';
import { normalizeIndustry } from './industries';

export type NavItem = [label: string, href: string, module: string];
export type NavGroup = { id: string; label: string; items: NavItem[] };

/** Org structure under User Management. Hrefs match stores page section ids
 * (`#branches`, `#stores`) and dedicated `/users` / `/departments` routes.
 * Group id is `people` (label "User Management") — not `user-management`. */
export const PEOPLE_NAV_ITEMS: NavItem[] = [
  ['Users', '/users', 'users'],
  ['Branch', '/stores#branches', 'stores'],
  ['Store', '/stores#stores', 'stores'],
  ['Departments', '/departments', 'users'],
];

/** These groups always render children in the sidebar (no collapsed <details>). */
export const ALWAYS_LIST_NAV_GROUP_IDS = new Set<string>();

/** Hotel hides the generic retail groups so pages are not listed twice.
 * Hotel-labeled mothers (Hotel, Sales and POS, Finance, Inventory, Users,
 * Reports, Settings) hold the children as sidebar dropdowns. */
export const HOTEL_OMIT_NAV_GROUP_IDS = new Set([
  'dashboard',
  'company',
  'inventory',
  'sales',
  'purchases',
  'finance',
  'stores',
  'reports',
  'people',
  'notifications',
  'settings',
  'industry',
]);

export const HOTEL_INVENTORY_PARENT_HREF = '/hotel?tab=supplies';

/** Shared ERP inventory/purchasing destinations, hotel-labeled. No second stock ledger. */
export const HOTEL_INVENTORY_PROCUREMENT_CHILDREN: NavItem[] = [
  ['Supplies', '/inventory?tab=products', 'inventory'],
  ['Low supplies', '/inventory?tab=lowstock', 'inventory'],
  ['Stock adjustments', '/inventory?tab=adjust', 'inventory'],
  ['Lots', '/inventory?tab=batches', 'inventory'],
  ['Purchase orders', '/purchasing?tab=orders', 'purchasing'],
  ['Receive supplies', '/purchasing?tab=grn', 'purchasing'],
  ['Supplier bills', '/purchasing?tab=invoices', 'purchasing'],
  ['Purchase returns', '/purchasing?tab=returns', 'purchasing'],
  ['Suppliers', '/purchasing?tab=suppliers', 'purchasing'],
  ['Purchase history', '/purchasing?tab=history', 'purchasing'],
];

export const HOTEL_NAV_ITEMS: NavItem[] = [
  ['Dashboard', '/hotel', 'hotel'],
  ['Reservations', '/hotel?tab=reservations', 'hotel'],
  ['Group stays', '/hotel?tab=reservations#group-stay', 'hotel'],
  ['Online booking', '/hotel?tab=reservations#online-booking', 'hotel'],
  ['Front Desk', '/hotel?tab=front-desk', 'hotel'],
  ['Guest requests', '/hotel?tab=front-desk#guest-requests', 'hotel'],
  ['Rooms and Rates', '/hotel?tab=rooms', 'hotel'],
  ['Rate plans', '/hotel?tab=rooms#rate-plans', 'hotel'],
  ['Booking sites', '/hotel/channels', 'hotel'],
  ['Housekeeping', '/hotel?tab=housekeeping', 'hotel'],
  ['Lost and found', '/hotel?tab=housekeeping#lost-found', 'hotel'],
  ['Maintenance', '/hotel?tab=maintenance', 'hotel'],
  ['Guests and CRM', '/hotel?tab=guests', 'hotel'],
  ['Hotel Services', '/hotel?tab=services', 'hotel'],
  ['Hotel restaurant', '/hotel?tab=restaurant', 'hotel'],
  ['Hotel bar', '/hotel?tab=bar', 'hotel'],
  ['Guest invoices', '/hotel/invoices', 'hotel'],
  ['Shop till', '/hotel/shop', 'hotel'],
  ['Guest bills', '/hotel?tab=billing', 'hotel'],
  ['Cash and night audit', '/hotel?tab=cashier', 'hotel'],
  ['Night audit', '/hotel?tab=cashier#night-audit', 'hotel'],
  ['Expenses', '/expenses', 'expenses'],
  ['Accounting', '/accounting', 'accounting'],
  ['Payment notice', '/billing', 'accounting'],
  ['Tax', '/tax', 'tax'],
  ['Inventory and Procurement', HOTEL_INVENTORY_PARENT_HREF, 'inventory'],
  ['Staff and Permissions', '/users', 'users'],
  ['Departments', '/departments', 'users'],
  ['Hotel Reports', '/hotel?tab=reports', 'hotel'],
  ['Audit', '/audit', 'audit'],
  ['Events and Banquets', '/hotel?tab=events', 'hotel'],
  ['Notifications', '/notifications', 'notifications'],
  ['Hotel settings', '/hotel?tab=settings', 'hotel'],
  ['Company profile', '/company', 'company'],
  ['Subscription billing', '/company/billing', 'company'],
  ['Integrations', '/integrations', 'company'],
  ['Security', '/security', 'security'],
  ['Printers', '/printers', 'printers'],
  ['Backup', '/backup', 'backup'],
  ['AI Assistant', '/ai', 'ai'],
];

/** Hotel sidebar mothers. Children sit under these labels as dropdowns.
 * The hotel Dashboard stays a standalone home link (`id: 'hotel'`). */
export const HOTEL_NAV_GROUPS: NavGroup[] = [
  { id: 'hotel', label: '', items: [['Dashboard', '/hotel', 'hotel']] },
  {
    id: 'hotel-ops',
    label: 'Hotel',
    items: [
      ['Reservations', '/hotel?tab=reservations', 'hotel'],
      ['Group stays', '/hotel?tab=reservations#group-stay', 'hotel'],
  ['Online booking', '/hotel?tab=reservations#online-booking', 'hotel'],
      ['Front Desk', '/hotel?tab=front-desk', 'hotel'],
      ['Guest requests', '/hotel?tab=front-desk#guest-requests', 'hotel'],
      ['Rooms and Rates', '/hotel?tab=rooms', 'hotel'],
      ['Rate plans', '/hotel?tab=rooms#rate-plans', 'hotel'],
      ['Booking sites', '/hotel/channels', 'hotel'],
      ['Housekeeping', '/hotel?tab=housekeeping', 'hotel'],
      ['Lost and found', '/hotel?tab=housekeeping#lost-found', 'hotel'],
      ['Maintenance', '/hotel?tab=maintenance', 'hotel'],
      ['Guests and CRM', '/hotel?tab=guests', 'hotel'],
      ['Hotel Services', '/hotel?tab=services', 'hotel'],
      ['Hotel restaurant', '/hotel?tab=restaurant', 'hotel'],
      ['Hotel bar', '/hotel?tab=bar', 'hotel'],
      ['Events and Banquets', '/hotel?tab=events', 'hotel'],
    ],
  },
  {
    id: 'hotel-sales',
    label: 'Guest billing and shop',
    items: [
      ['Guest invoices', '/hotel/invoices', 'hotel'],
      ['Shop till', '/hotel/shop', 'hotel'],
    ],
  },
  {
    id: 'hotel-finance',
    label: 'Finance and Accounts',
    items: [
      ['Guest bills', '/hotel?tab=billing', 'hotel'],
      ['Cash and night audit', '/hotel?tab=cashier', 'hotel'],
      ['Night audit', '/hotel?tab=cashier#night-audit', 'hotel'],
      ['Expenses', '/expenses', 'expenses'],
      ['Accounting', '/accounting', 'accounting'],
      ['Payment notice', '/billing', 'accounting'],
      ['Tax', '/tax', 'tax'],
    ],
  },
  {
    id: 'hotel-inventory',
    label: 'Inventory and Procurement',
    items: [...HOTEL_INVENTORY_PROCUREMENT_CHILDREN],
  },
  {
    id: 'hotel-people',
    label: 'User Management',
    items: [
      ['Staff and Permissions', '/users', 'users'],
      ['Departments', '/departments', 'users'],
    ],
  },
  {
    id: 'hotel-reports',
    label: 'Hotel Reports',
    items: [
      ['Hotel Reports', '/hotel?tab=reports', 'hotel'],
      ['Audit', '/audit', 'audit'],
    ],
  },
  { id: 'hotel-notifications', label: '', items: [['Notifications', '/notifications', 'notifications']] },
  {
    id: 'hotel-settings',
    label: 'Settings',
    items: [
      ['Hotel settings', '/hotel?tab=settings', 'hotel'],
      ['Company profile', '/company', 'company'],
      ['Subscription billing', '/company/billing', 'company'],
      ['Integrations', '/integrations', 'company'],
      ['Security', '/security', 'security'],
      ['Printers', '/printers', 'printers'],
      ['Backup', '/backup', 'backup'],
      ['AI Assistant', '/ai', 'ai'],
    ],
  },
];

export const RESTAURANT_NAV_ITEMS: NavItem[] = [
  ['Dashboard', '/restaurant', 'restaurant'],
  ['Tables and floor', '/restaurant?tab=tables', 'restaurant'],
  ['Website and booking', '/restaurant?tab=booking', 'restaurant'],
  ['Orders', '/restaurant/orders', 'restaurant'],
  ['Kitchen', '/restaurant?tab=kitchen', 'restaurant'],
  ['Bar', '/restaurant?tab=bar', 'restaurant'],
  ['Recipes', '/restaurant?tab=recipes', 'restaurant'],
  ['Waste', '/restaurant?tab=waste', 'restaurant'],
  ['Bills', '/restaurant/bills', 'restaurant'],
  ['Guests', '/restaurant/guests', 'restaurant'],
  ['End of day', '/restaurant/day-close', 'restaurant'],
  ['Tips', '/restaurant/tips', 'restaurant'],
  ['Pay suppliers', '/restaurant/payables', 'credit'],
  ['Restaurant till', '/restaurant/till', 'restaurant'],
  ['Ingredients', '/restaurant/ingredients', 'inventory'],
  ['Menu items', '/restaurant/ingredients?tab=menu', 'inventory'],
  ['Digital menu', '/restaurant/menu', 'inventory'],
  ['Purchasing', '/restaurant/purchasing', 'purchasing'],
  ['Suppliers', '/restaurant/purchasing?tab=suppliers', 'purchasing'],
  ['Expenses', '/restaurant/expenses', 'expenses'],
  ['Money', '/restaurant/money', 'accounting'],
  ['Tax', '/restaurant/tax', 'tax'],
  ['Reports', '/restaurant/reports', 'reports'],
  ['Profit and loss', '/restaurant/profit', 'accounting'],
  ['Staff', '/restaurant/staff', 'users'],
  ['Departments', '/restaurant/staff?tab=departments', 'users'],
  ['Audit', '/audit', 'audit'],
  ['Notifications', '/notifications', 'notifications'],
  ['Help', '/restaurant/help', 'support'],
  ['Company profile', '/company', 'company'],
  ['Security', '/security', 'security'],
  ['Printers', '/printers', 'printers'],
  ['Backup', '/backup', 'backup'],
];

/** Restaurant sidebar. Retail POS, Batches, and hotel rooms stay off this list. */
export const RESTAURANT_NAV_GROUPS: NavGroup[] = [
  { id: 'restaurant', label: '', items: [['Dashboard', '/restaurant', 'restaurant']] },
  {
    id: 'restaurant-floor',
    label: 'Restaurant',
    items: [
      ['Tables and floor', '/restaurant?tab=tables', 'restaurant'],
      ['Website and booking', '/restaurant?tab=booking', 'restaurant'],
      ['Orders', '/restaurant/orders', 'restaurant'],
      ['Kitchen', '/restaurant?tab=kitchen', 'restaurant'],
      ['Bar', '/restaurant?tab=bar', 'restaurant'],
      ['Recipes', '/restaurant?tab=recipes', 'restaurant'],
      ['Waste', '/restaurant?tab=waste', 'restaurant'],
    ],
  },
  {
    id: 'restaurant-service',
    label: 'Service',
    items: [
      ['Restaurant till', '/restaurant/till', 'restaurant'],
      ['Bills', '/restaurant/bills', 'restaurant'],
      ['Guests', '/restaurant/guests', 'restaurant'],
      ['End of day', '/restaurant/day-close', 'restaurant'],
      ['Tips', '/restaurant/tips', 'restaurant'],
    ],
  },
  {
    id: 'restaurant-places',
    label: 'Branches',
    items: [
      ['Branch', '/stores#branches', 'stores'],
      ['Store', '/stores#stores', 'stores'],
    ],
  },
  {
    id: 'restaurant-stock',
    label: 'Ingredients and purchasing',
    items: [
      ['Ingredients', '/restaurant/ingredients', 'inventory'],
      ['Menu items', '/restaurant/ingredients?tab=menu', 'inventory'],
      ['Digital menu', '/restaurant/menu', 'inventory'],
      ['Purchasing', '/restaurant/purchasing', 'purchasing'],
      ['Suppliers', '/restaurant/purchasing?tab=suppliers', 'purchasing'],
    ],
  },
  {
    id: 'restaurant-finance',
    label: 'Finance',
    items: [
      ['Expenses', '/restaurant/expenses', 'expenses'],
      ['Pay suppliers', '/restaurant/payables', 'credit'],
      ['Money', '/restaurant/money', 'accounting'],
      ['Tax', '/restaurant/tax', 'tax'],
      ['Reports', '/restaurant/reports', 'reports'],
      ['Profit and loss', '/restaurant/profit', 'accounting'],
    ],
  },
  {
    id: 'restaurant-people',
    label: 'User Management',
    items: [
      ['Staff', '/restaurant/staff', 'users'],
      ['Departments', '/restaurant/staff?tab=departments', 'users'],
    ],
  },
  { id: 'restaurant-notifications', label: '', items: [['Notifications', '/notifications', 'notifications']] },
  { id: 'restaurant-help', label: '', items: [['Help', '/restaurant/help', 'support']] },
  {
    id: 'restaurant-settings',
    label: 'Settings',
    items: [
      ['Company profile', '/company', 'company'],
      ['Subscription billing', '/company/billing', 'company'],
      ['Security', '/security', 'security'],
      ['Printers', '/printers', 'printers'],
      ['Backup', '/backup', 'backup'],
      ['AI Assistant', '/ai', 'ai'],
      ['Audit', '/audit', 'audit'],
    ],
  },
];

export const BAKERY_NAV_GROUPS: NavGroup[] = [
  { id: 'bakery', label: '', items: [['Dashboard', '/bakery', 'bakery']] },
  {
    id: 'bakery-selling',
    label: 'Selling',
    items: [
      ['Counter', '/bakery?tab=counter', 'bakery'],
      ['Orders', '/bakery?tab=orders', 'bakery'],
      ['Deliveries', '/bakery?tab=deliveries', 'bakery'],
      ['Trade customers', '/bakery?tab=trade', 'bakery'],
      ['Regulars', '/bakery?tab=regulars', 'bakery'],
    ],
  },
  {
    id: 'bakery-kitchen',
    label: 'Kitchen',
    items: [
      ['Baking', '/bakery?tab=baking', 'bakery'],
      ['Production', '/bakery?tab=production', 'bakery'],
      ['Waste', '/bakery?tab=waste', 'bakery'],
      ['Food safety', '/bakery?tab=safety', 'bakery'],
    ],
  },
  {
    id: 'bakery-money',
    label: 'Stock and money',
    items: [
      ['Stock', '/bakery?tab=stock', 'bakery'],
      ['Expenses', '/bakery?tab=expenses', 'bakery'],
      ['Reports', '/bakery?tab=reports', 'bakery'],
    ],
  },
  { id: 'bakery-staff', label: '', items: [['Staff', '/users', 'users']] },
  { id: 'bakery-notifications', label: '', items: [['Notifications', '/notifications', 'notifications']] },
  { id: 'bakery-help', label: '', items: [['Help & Support', '/support', 'support']] },
  {
    id: 'bakery-settings',
    label: 'Settings',
    items: [
      ['Company profile', '/company', 'company'],
      ['Subscription billing', '/company/billing', 'company'],
      ['Security', '/security', 'security'],
      ['Printers', '/printers', 'printers'],
      ['Backup', '/backup', 'backup'],
      ['Audit', '/audit', 'audit'],
    ],
  },
];

export const BAKERY_NAV_ITEMS: NavItem[] = BAKERY_NAV_GROUPS.flatMap((group) => group.items).filter(
  ([, , module]) => module === 'bakery',
);

function deskTail(desk: string, extraSettings: NavItem[] = []): NavGroup[] {
  return [
    { id: `${desk}-notifications`, label: '', items: [['Notifications', '/notifications', 'notifications']] },
    { id: `${desk}-help`, label: '', items: [['Help & Support', '/support', 'support']] },
    {
      id: `${desk}-settings`,
      label: 'Settings',
      items: [
        ['Company profile', '/company', 'company'],
        ['Subscription billing', '/company/billing', 'company'],
        ['Security', '/security', 'security'],
        ...extraSettings,
        ['Backup', '/backup', 'backup'],
        ['Audit', '/audit', 'audit'],
      ],
    },
  ];
}

/** FMCG distributor: selling to outlets, trade, its own stock and buying. No shop menus. */
export const FMCG_NAV_GROUPS: NavGroup[] = [
  { id: 'fmcg', label: '', items: [['Dashboard', '/fmcg', 'fmcg'], ['Business overview', '/fmcg?tab=command', 'fmcg'], ['Ask the assistant', '/fmcg?tab=assistant', 'fmcg']] },
  {
    id: 'fmcg-selling',
    label: 'Selling',
    items: [
      ['Outlets', '/fmcg?tab=outlets', 'fmcg'],
      ['Distributors', '/fmcg?tab=distributors', 'fmcg'],
      ['Visits', '/fmcg?tab=visits', 'fmcg'],
      ['Live staff map', '/fmcg?tab=livemap', 'fmcg'],
      ['Shelf checks', '/fmcg?tab=merch', 'fmcg'],
      ['Orders', '/fmcg?tab=orders', 'fmcg'],
      ['Van sales', '/fmcg?tab=van', 'fmcg'],
      ['Fleet', '/fmcg?tab=fleet', 'fmcg'],
      ['Deliveries', '/fmcg?tab=deliveries', 'fmcg'],
      ['Proof of delivery', '/fmcg?tab=pod', 'fmcg'],
      ['Complaints', '/fmcg?tab=complaints', 'fmcg'],
      ['Collections', '/fmcg?tab=collections', 'fmcg'],
    ],
  },
  {
    id: 'fmcg-trade',
    label: 'Trade',
    items: [
      ['Routes', '/fmcg?tab=routes', 'fmcg'],
      ['Territories', '/fmcg?tab=territories', 'fmcg'],
      ['Promotions', '/fmcg?tab=promotions', 'fmcg'],
      ['Report centre', '/fmcg?tab=centre', 'fmcg'],
      ['Pack convert', '/fmcg?tab=packs', 'fmcg'],
    ],
  },
  {
    id: 'fmcg-stock',
    label: 'Stock',
    items: [
      ['Products', '/inventory?tab=products', 'inventory'],
      ['Manufacturing', '/fmcg?tab=manufacturing', 'fmcg'],
      ['Stock levels', '/inventory?tab=whstock', 'inventory'],
      ['Warehouse layout', '/fmcg?tab=warehouse', 'fmcg'],
      ['Demand forecast', '/fmcg?tab=forecast', 'fmcg'],
      ['Adjust stock', '/inventory?tab=adjust', 'inventory'],
      ['Stock count', '/inventory?tab=counts', 'inventory'],
      ['Batches and expiry', '/fmcg?tab=batches', 'fmcg'],
      ['Quality control', '/fmcg?tab=quality', 'fmcg'],
      ['Recalls', '/fmcg?tab=recalls', 'fmcg'],
    ],
  },
  {
    id: 'fmcg-buying',
    label: 'Buying',
    items: [
      ['Suppliers', '/purchasing?tab=suppliers', 'purchasing'],
      ['Import shipments', '/fmcg?tab=imports', 'fmcg'],
      ['Purchase orders', '/purchasing?tab=orders', 'purchasing'],
      ['Receive goods', '/purchasing?tab=grn', 'purchasing'],
      ['Supplier bills', '/purchasing?tab=invoices', 'purchasing'],
      ['Pay suppliers', '/credit?kind=payable&panel=pay', 'credit'],
    ],
  },
  {
    id: 'fmcg-money',
    label: 'Money',
    items: [
      ['Expenses', '/expenses', 'expenses'],
      ['Reports', '/fmcg?tab=reports', 'fmcg'],
    ],
  },
  { id: 'fmcg-staff', label: '', items: [['Staff', '/users', 'users']] },
  ...deskTail('fmcg', [['Printers', '/printers', 'printers']]),
];

/** Gym: the door, members, classes and plans. */
export const GYM_NAV_GROUPS: NavGroup[] = [
  { id: 'gym', label: '', items: [['Dashboard', '/gym', 'gym']] },
  {
    id: 'gym-desk',
    label: 'Front desk',
    items: [
      ['Door', '/gym?tab=door', 'gym'],
      ['Members', '/gym?tab=members', 'gym'],
      ['Classes', '/gym?tab=classes', 'gym'],
      ['Gym floor', '/gym?tab=floor', 'gym'],
      ['Shop', '/gym?tab=shop', 'gym'],
      ['Fitness', '/gym?tab=fitness', 'gym'],
      ['My work', '/gym?tab=mywork', 'gym'],
    ],
  },
  {
    id: 'gym-money',
    label: 'Plans and money',
    items: [
      ['Growth', '/gym?tab=growth', 'gym'],
      ['Plans', '/gym?tab=plans', 'gym'],
      ['Insights', '/gym?tab=insights', 'gym'],
      ['Setup', '/gym?tab=setup', 'gym'],
      ['Reports', '/gym?tab=reports', 'gym'],
    ],
  },
  { id: 'gym-staff', label: '', items: [['Staff', '/users', 'users']] },
  ...deskTail('gym', [['Printers', '/printers', 'printers']]),
];

/** HRM: people, time off, attendance and payroll. */
export const HRM_NAV_GROUPS: NavGroup[] = [
  { id: 'hrm', label: '', items: [['Dashboard', '/hrm', 'hrm']] },
  {
    id: 'hrm-people',
    label: 'People',
    items: [
      ['Employees', '/hrm?tab=people', 'hrm'],
      ['Staff journey', '/hrm?tab=journey', 'hrm'],
      ['Field workforce', '/hrm?tab=field', 'hrm'],
      ['Leave', '/hrm?tab=leave', 'hrm'],
      ['Attendance', '/hrm?tab=attendance', 'hrm'],
    ],
  },
  {
    id: 'hrm-time',
    label: 'Time',
    items: [
      ['Clock board', '/hrm?tab=clock', 'hrm'],
      ['Shifts and roster', '/hrm?tab=shifts', 'hrm'],
      ['Sites and terminals', '/hrm?tab=devices', 'hrm'],
    ],
  },
  {
    id: 'hrm-work',
    label: 'People work',
    items: [
      ['Hiring', '/hrm?tab=hiring', 'hrm'],
      ['Reviews', '/hrm?tab=reviews', 'hrm'],
      ['Training', '/hrm?tab=training', 'hrm'],
      ['Contracts', '/hrm?tab=contracts', 'hrm'],
      ['Cases', '/hrm?tab=cases', 'hrm'],
      ['Staff kit', '/hrm?tab=kit', 'hrm'],
      ['Expense claims', '/hrm?tab=claims', 'hrm'],
      ['Notices', '/hrm?tab=notices', 'hrm'],
    ],
  },
  {
    id: 'hrm-pay',
    label: 'Pay',
    items: [
      ['Payroll', '/hrm?tab=payroll', 'hrm'],
      ['Loans and advances', '/hrm?tab=loans', 'hrm'],
      ['Reports', '/hrm?tab=reports', 'hrm'],
      ['Pay rates', '/hrm?tab=settings', 'hrm'],
    ],
  },
  { id: 'hrm-me', label: '', items: [['My pay and leave', '/hrm?tab=me', 'hrm']] },
  { id: 'hrm-staff', label: '', items: [['Sign-in accounts', '/users', 'users']] },
  ...deskTail('hrm', [['Printers', '/printers', 'printers']]),
];

const deskItems = (groups: NavGroup[], module: string): NavItem[] =>
  groups.flatMap((group) => group.items).filter(([, , mod]) => mod === module);

export const FMCG_NAV_ITEMS: NavItem[] = deskItems(FMCG_NAV_GROUPS, 'fmcg');
export const GYM_NAV_ITEMS: NavItem[] = deskItems(GYM_NAV_GROUPS, 'gym');
export const HRM_NAV_ITEMS: NavItem[] = deskItems(HRM_NAV_GROUPS, 'hrm');

/** HRM screen (tab) -> HR area. Mirrors backend hrm.HR_AREAS_BY_INDUSTRY and hrm.job. */
export const HR_TAB_AREA: Record<string, string> = {
  today: 'people',
  people: 'people',
  journey: 'people',
  field: 'people',
  leave: 'leave',
  attendance: 'attendance',
  clock: 'attendance',
  shifts: 'attendance',
  devices: 'attendance',
  payroll: 'payroll',
  loans: 'payroll',
  reports: 'payroll',
  settings: 'payroll',
  hiring: 'recruitment',
  reviews: 'reviews',
  training: 'training',
  contracts: 'contracts',
  cases: 'cases',
  kit: 'assets',
  claims: 'claims',
  notices: 'notices',
  me: 'self',
};

const ALL_HR_AREAS = ['people', 'leave', 'attendance', 'payroll', 'recruitment', 'reviews', 'training', 'contracts', 'cases', 'assets', 'claims', 'notices', 'self'];

/** The HR each business type gets, one engine for all (backend hrm.HR_AREAS_BY_INDUSTRY). */
// Retail, wholesale and restaurant run the same HR (mirrors backend _SHOP_AND_RESTAURANT_HR).
const SHOP_AND_RESTAURANT_HR = ['people', 'leave', 'attendance', 'payroll', 'reviews', 'claims', 'notices', 'self'];

export const HR_AREAS_BY_INDUSTRY: Record<string, string[]> = {
  hrm: ALL_HR_AREAS,
  fmcg: ALL_HR_AREAS,
  retail: SHOP_AND_RESTAURANT_HR,
  wholesale: SHOP_AND_RESTAURANT_HR,
  pharmacy: ['people', 'leave', 'attendance', 'payroll', 'training', 'contracts', 'reviews', 'notices', 'self'],
  restaurant: SHOP_AND_RESTAURANT_HR,
  hotel: ['people', 'leave', 'attendance', 'payroll', 'training', 'contracts', 'reviews', 'notices', 'self'],
  bakery: ['people', 'leave', 'attendance', 'payroll', 'notices', 'self'],
  gym: ['people', 'leave', 'attendance', 'payroll', 'training', 'notices', 'self'],
};

/** Whether an HRM screen is part of this business type's HR. */
export function hrTabAllowed(tab: string | null | undefined, industry: string | null | undefined): boolean {
  const area = HR_TAB_AREA[(tab || 'today').trim()] || '';
  // The field workforce view reads FMCG visits and orders, so only FMCG has it.
  if ((tab || '').trim() === 'field' && normalizeIndustry(industry) !== 'fmcg') return false;
  const areas = HR_AREAS_BY_INDUSTRY[normalizeIndustry(industry) || ''] || ['self'];
  return Boolean(area) && areas.includes(area);
}

function hrTabOf(href: string): string {
  const query = href.split('?')[1] || '';
  return new URLSearchParams(query).get('tab') || 'today';
}

/** The HR group added to every other desk's sidebar: only that business type's HR screens. */
export function hrNavGroupFor(industry: string | null | undefined): NavGroup | null {
  const ind = normalizeIndustry(industry);
  if (!ind || ind === 'hrm') return null;
  const items = HRM_NAV_ITEMS.filter(([, href]) => hrTabAllowed(hrTabOf(href), ind)).map(
    ([label, href, mod]) => [label === 'Dashboard' ? 'HR dashboard' : label, href, mod] as NavItem,
  );
  return items.length ? { id: 'hr', label: 'HR', items } : null;
}

/** Desks with a sidebar of their own: only their work and their account settings. */
const DESK_NAV_GROUPS: Record<string, NavGroup[]> = {
  bakery: BAKERY_NAV_GROUPS,
  fmcg: FMCG_NAV_GROUPS,
  gym: GYM_NAV_GROUPS,
  hrm: HRM_NAV_GROUPS,
};

export const HOSPITAL_NAV_ITEMS: NavItem[] = [
  ['Patients and visits', '/hospital', 'hospital'],
];

/** Wholesale extras: B2B quotes/orders. Shared stock stays on Inventory. */
export const WHOLESALE_NAV_ITEMS: NavItem[] = [
  ['Quotations', '/sales?tab=quotations', 'sales'],
  ['Sales orders', '/sales?tab=orders', 'sales'],
  ['B2B credit', '/credit', 'credit'],
];

export const RETAIL_WHOLESALE_NAV_ITEMS: NavItem[] = [
  ['Retail POS', '/pos', 'pos'],
  ...WHOLESALE_NAV_ITEMS,
];

export function isHotelIndustry(industry: string | null | undefined): boolean {
  return normalizeIndustry(industry) === 'hotel';
}

export function hotelNavLabels(items: NavItem[] = HOTEL_NAV_ITEMS): string[] {
  return items.map(([label]) => label);
}

export type StoreEntitlementMe = {
  multi_store?: boolean;
  max_stores?: number | null;
  subscription?: {
    multi_store?: boolean;
    max_stores?: number | null;
    subscription_store_entitlement?: number | null;
    effective_store_limit?: number | null;
  };
};

/** /me flags are UI-only; APIs still enforce store entitlements. */
export function tenantIsMultiStore(me?: StoreEntitlementMe | null): boolean {
  if (typeof me?.multi_store === 'boolean') return me.multi_store;
  if (typeof me?.subscription?.multi_store === 'boolean') return me.subscription.multi_store;
  const cap =
    me?.max_stores ??
    me?.subscription?.max_stores ??
    me?.subscription?.subscription_store_entitlement ??
    me?.subscription?.effective_store_limit;
  if (cap === null || cap === undefined) return true;
  return Number(cap) > 1;
}

/** Hotel always hides store-network UX. Single-store tenants hide Branch/Store pickers too. */
export function hideStoreUx(
  me?: (StoreEntitlementMe & { industry?: string | null }) | null,
): boolean {
  return isHotelIndustry(me?.industry) || !tenantIsMultiStore(me);
}

export function isStoreNetworkNavItem(href: string, module?: string): boolean {
  const path = (href.split('?')[0] || '').split('#')[0];
  if (module === 'stores') return true;
  if (path === '/stores' || path.startsWith('/stores/')) return true;
  if (href.includes('tab=transfers')) return true;
  return false;
}

/** Drop Branch/Store and store-transfer items for single-store tenants.
 * Users/Departments stay. Default multiStore=true so retail people children remain. */
export function filterNavForStoreMode(items: NavItem[], multiStore = true): NavItem[] {
  if (multiStore) return items;
  return items.filter(([, href, module]) => !isStoreNetworkNavItem(href, module));
}

/** Gift cards stay on retail. POS and the sales ledger follow the industries that use them.
 * Online store (`/ecommerce`) is a Settings item, not a Sales/POS sibling. */
export function industryNavHrefOk(href: string, industry: string | null | undefined): boolean {
  const path = (href.split('?')[0] || '').split('#')[0];
  const ind = normalizeIndustry(industry);
  if (path === '/hotel' || path.startsWith('/hotel/')) return ind === 'hotel';
  if (path === '/restaurant' || path.startsWith('/restaurant/')) return ind === 'restaurant';
  if (path === '/bakery' || path.startsWith('/bakery/')) return ind === 'bakery';
  if (path === '/fmcg' || path.startsWith('/fmcg/')) return ind === 'fmcg';
  if (path === '/gym' || path.startsWith('/gym/')) return ind === 'gym';
  if (path === '/hrm' || path.startsWith('/hrm/')) {
    // One HR engine for every business type; each gets its own set of HR screens.
    return (ind === 'hrm' && hrTabOf(href) !== 'field') || hrTabAllowed(hrTabOf(href), ind);
  }
  if (path === '/gift-cards') return ind === 'retail';
  if (path === '/ecommerce' || path.startsWith('/ecommerce/')) {
    return ind === 'retail' || ind === 'pharmacy';
  }
  // Restaurant rings on its own till (/restaurant/till); the retail POS stays off its menus.
  if (path === '/pos') {
    // Restaurant and hotel ring on their own tills (/restaurant/till, /hotel/shop).
    return ind === 'retail' || ind === 'wholesale';
  }
  // A restaurant keeps its bills and guests on its own screens (/restaurant/bills, /restaurant/guests).
  // Restaurant and hotel keep bills and guests on their own screens
  // (/restaurant/bills, /restaurant/guests; /hotel/invoices, Guests and CRM).
  // Leads and follow-ups are for businesses that sell to other businesses by quotation.
  if (path === '/sales/crm') return ind === 'wholesale';
  if (path.startsWith('/sales/')) return ind === 'retail' || ind === 'pharmacy' || ind === 'wholesale';
  if (path === '/sales' || path === '/customers') {
    return ind === 'retail' || ind === 'pharmacy' || ind === 'wholesale';
  }
  return true;
}

const BACK_OFFICE_MODULES = new Set(['inventory', 'purchasing', 'expenses', 'accounting', 'credit', 'tax', 'reports', 'stores']);

const HRM_HIDDEN_MODULES = new Set(['inventory', 'purchasing', 'credit', 'tax', 'stores']);

const SHARED_ACCOUNT_MODULES = new Set([
  'dashboard',
  'company',
  'users',
  'notifications',
  'security',
  'backup',
  'audit',
  'reports',
  'expenses',
  'accounting',
  'tax',
  'credit',
  'integrations',
  'ai',
  'support',
]);

/** Platform console modules. The software industry layout must not drop these. */
export const PLATFORM_CONSOLE_MODULES = new Set([
  'platform',
  'platform_tenants',
  'platform_staff',
  'platform_reports',
  'platform_packages',
  'jobs',
  'notifications',
  'audit',
  'security',
  'support',
]);

/** Existing platform destinations. Jobs uses platform:read; run stays owner-only on the page. */
export const PLATFORM_NAV_ITEMS: NavItem[] = [
  ['Platform', '/platform', 'platform'],
  ['Tenants', '/platform/tenants', 'platform_tenants'],
  ['Field marketing', '/platform/field-marketing', 'platform'],
  ['CRM & WhatsApp', '/crm', 'platform'],
  ['Billing', '/platform/billing', 'platform'],
  ['Packages', '/platform/packages', 'platform_packages'],
  ['Staff', '/platform/staff', 'platform_staff'],
  ['Reports', '/platform/reports', 'platform_reports'],
  ['Settings', '/platform/settings', 'platform'],
  ['Jobs', '/jobs', 'jobs'],
  ['Server health', '/platform/monitor', 'platform'],
  ['Security centre', '/platform/security', 'platform'],
  ['Notifications', '/notifications', 'notifications'],
  ['Audit', '/audit', 'audit'],
  ['Security', '/security', 'security'],
  ['Support Desk', '/platform/support', 'support'],
  ['Email center', '/platform/email', 'platform'],
  ['Privacy requests', '/platform/privacy', 'platform'],
  ['Legal documents', '/platform/legal', 'platform'],
  ['Lifetime licences', '/platform/licences', 'platform'],
];

const PLATFORM_NAV_SECTIONS: { id: string; label: string; hrefs: string[] }[] = [
  { id: 'plat-business', label: 'Business', hrefs: ['/platform', '/platform/tenants', '/platform/billing', '/platform/packages', '/platform/reports', '/platform/staff'] },
  { id: 'plat-care', label: 'Customer care', hrefs: ['/crm', '/platform/field-marketing', '/platform/support', '/platform/email', '/platform/privacy', '/platform/legal', '/platform/licences'] },
  { id: 'plat-system', label: 'System', hrefs: ['/platform/monitor', '/platform/security', '/jobs', '/platform/settings', '/audit'] },
  { id: 'plat-account', label: 'My account', hrefs: ['/notifications', '/security'] },
];

/** The owner sidebar under headings. A link no section names stays listed under the last one. */
export function platformNavSections(items: NavItem[]): { id: string; label: string; items: NavItem[] }[] {
  const named = new Set(PLATFORM_NAV_SECTIONS.flatMap((section) => section.hrefs));
  return PLATFORM_NAV_SECTIONS.map((section, index) => {
    const picked = section.hrefs.flatMap((href) => items.filter((item) => item[1] === href));
    if (index === PLATFORM_NAV_SECTIONS.length - 1) picked.push(...items.filter((item) => !named.has(item[1])));
    return { id: section.id, label: section.label, items: picked };
  }).filter((section) => section.items.length > 0);
}

const PLATFORM_OWNER_NAV_ROLES = new Set(['super_admin', 'platform_owner']);

const PLATFORM_SUPPORT_NAV_ROLES = new Set([
  'super_admin',
  'platform_owner',
  'platform_admin',
  'platform_support',
]);

/** Sidebar for platform staff. Support/finance stay on the permissions they already have. */
export function platformNavItemsForRole(
  role: string,
  permissions: Record<string, string[]> | null | undefined,
): NavItem[] {
  const allowed = navAllowlistFromPermissions(permissions);
  return PLATFORM_NAV_ITEMS.filter(([, href, module]) => {
    // Operational settings are for the software owner only (API also enforces this).
    if (href === '/platform/settings') return PLATFORM_OWNER_NAV_ROLES.has(role);
    // Bulk email speaks for Ribdigi House: owner and platform admins only (API also enforces this).
    if (href === '/platform/email') return PLATFORM_OWNER_NAV_ROLES.has(role) || role === 'platform_admin';
    // Deletion requests: the same people who can decide them (API also enforces this).
    if (href === '/platform/privacy') return PLATFORM_OWNER_NAV_ROLES.has(role) || role === 'platform_admin';
    // The field team's records and locations: owner and platform admins only (API also enforces this).
    if (href === '/platform/field-marketing') return PLATFORM_OWNER_NAV_ROLES.has(role) || role === 'platform_admin';
    // Ribdigi House CRM: owner, platform admins and platform support (API also enforces this).
    if (href === '/crm') return PLATFORM_SUPPORT_NAV_ROLES.has(role);
    // Public policy pages are edited by the same people (API also enforces this).
    if (href === '/platform/legal') return PLATFORM_OWNER_NAV_ROLES.has(role) || role === 'platform_admin';
    if (href === '/platform/licences') return PLATFORM_OWNER_NAV_ROLES.has(role) || role === 'platform_admin';
    if (module === 'support') return PLATFORM_SUPPORT_NAV_ROLES.has(role);
    if (module === 'platform' || module === 'platform_tenants' || module === 'jobs') return true;
    if (allowed === '*') return true;
    return allowed.includes(module);
  });
}

/** Live sidebar filter. groupedTenantNav still renders whatever hrefs a test passes in. */
export function filterNavForIndustry(items: NavItem[], industry: string | null | undefined): NavItem[] {
  const layout = dashboardLayout(industry);
  return items.filter((item) => {
    const [, href, module] = item;
    if (!industryNavHrefOk(href, industry)) return false;
    if (layout === 'platform') {
      return PLATFORM_CONSOLE_MODULES.has(module) || SHARED_ACCOUNT_MODULES.has(module);
    }
    if (layout === 'hotel' || layout === 'retail' || layout === 'pharmacy') {
      return true;
    }
    if (layout === 'restaurant') {
      return (
        module === 'restaurant' ||
        module === 'inventory' ||
        module === 'purchasing' ||
        module === 'printers' ||
        module === 'pos' ||
        module === 'sales' ||
        module === 'stores' ||
        SHARED_ACCOUNT_MODULES.has(module)
      );
    }
    if (layout === 'fmcg' || layout === 'bakery' || layout === 'gym' || layout === 'hrm') {
      // Their own desk plus the shared back office. Each company keeps it on its own database.
      if (layout === 'hrm' && HRM_HIDDEN_MODULES.has(module)) return false;
      // Every desk prints (receipts, order slips, payslips), so Printers sits in each desk's Settings.
      return module === layout || module === 'printers' || BACK_OFFICE_MODULES.has(module) || SHARED_ACCOUNT_MODULES.has(module);
    }
    return SHARED_ACCOUNT_MODULES.has(module);
  });
}

export function industryFeatureBlock(
  pathname: string,
  industry: string | null | undefined,
  enabledModules: string[] | null | undefined,
): string | null {
  if (!enabledModules) return null;
  const path = navPathname(pathname);
  const verticals: { prefix: string; module: string; label: string }[] = [
    { prefix: '/hotel', module: 'hotel', label: 'Hotel' },
    { prefix: '/fmcg', module: 'fmcg', label: 'FMCG' },
    { prefix: '/hospital', module: 'hospital', label: 'Hospital' },
    { prefix: '/restaurant', module: 'restaurant', label: 'Restaurant' },
  ];
  for (const row of verticals) {
    if (path === row.prefix || path.startsWith(`${row.prefix}/`)) {
      if (!moduleEnabledForTenant(enabledModules, industry, row.module)) {
        return `${row.label} is not available for this company.`;
      }
    }
  }
  if (path === '/prescriptions' || path.startsWith('/prescriptions/')) {
    if (normalizeIndustry(industry) !== 'pharmacy') {
      return 'This feature is not available for this company.';
    }
  }
  if (path === '/ecommerce' || path.startsWith('/ecommerce/')) {
    if (!moduleEnabledForTenant(enabledModules, industry, 'ecommerce')) {
      return 'Online store is not available for this company.';
    }
  }
  if (path === '/gift-cards' || path.startsWith('/gift-cards/')) {
    if (!industryNavHrefOk(path, industry)) {
      return 'This feature is not available for this company.';
    }
  }
  if ((path === '/pos' || path.startsWith('/pos/')) && !industryNavHrefOk('/pos', industry)) {
    return 'Point of sale is not available for this company.';
  }
  if (path === '/sales/crm' && !industryNavHrefOk(path, industry)) {
    return 'Leads and follow-ups are not part of this business type.';
  }
  const salesPath = path === '/sales' || path.startsWith('/sales/') ? '/sales' : path === '/customers' || path.startsWith('/customers/') ? '/customers' : null;
  if (salesPath && !industryNavHrefOk(salesPath, industry)) {
    const ind = normalizeIndustry(industry);
    if (ind === 'hotel') return 'Hotel bills are under Guest billing → Guest invoices, and guests under Guests and CRM.';
    if (ind === 'restaurant') return 'Restaurant bills are under Service → Bills, and guests under Service → Guests.';
    return 'This feature is not available for this company.';
  }
  return null;
}

export function groupedTenantNav(
  groups: NavGroup[],
  visible: NavItem[],
  industry: string | null,
  multiStore = true
): NavGroup[] {
  const scoped = filterNavForStoreMode(visible, multiStore);
  const allowed = new Set(scoped.map(([, href]) => href));
  const ind = normalizeIndustry(industry);
  const hrefVisible = (href: string) => allowed.has(href) && industryNavHrefOk(href, ind);
  const mapped = groups
    .map((group) => {
      if (ind === 'hotel' && HOTEL_OMIT_NAV_GROUP_IDS.has(group.id)) {
        return { ...group, items: [] as NavItem[] };
      }
      if (group.id === 'inventory') {
        return {
          ...group,
          label: 'Inventory',
          items: group.items.filter(([, href]) => hrefVisible(href)),
        };
      }
      if (group.id === 'industry') {
        if (ind === 'restaurant') {
          return {
            id: 'industry',
            label: 'Restaurant',
            items: RESTAURANT_NAV_ITEMS.filter(([, href]) => hrefVisible(href)),
          };
        }
        if (ind === 'bakery') {
          return { id: 'industry', label: 'Bakery', items: BAKERY_NAV_ITEMS.filter(([, href]) => hrefVisible(href)) };
        }
        if (ind === 'gym') {
          return { id: 'industry', label: 'Gym', items: GYM_NAV_ITEMS.filter(([, href]) => hrefVisible(href)) };
        }
        if (ind === 'hrm') {
          return { id: 'industry', label: 'HRM', items: HRM_NAV_ITEMS.filter(([, href]) => hrefVisible(href)) };
        }
        if (ind === 'fmcg') {
          return { id: 'industry', label: 'FMCG', items: FMCG_NAV_ITEMS.filter(([, href]) => hrefVisible(href)) };
        }
        return { ...group, items: [] };
      }
      return {
        ...group,
        items: group.items.filter(([, href]) => hrefVisible(href)),
      };
    })
    .filter((group) => group.items.length > 0);

  const home = industryHomePath(ind);
  const pointed =
    home === '/dashboard'
      ? mapped
      : mapped.map((group) => ({
          ...group,
          items: group.items.map((item) =>
            item[1] === '/dashboard' ? ([item[0], home, item[2]] as NavItem) : item,
          ),
        }));

  const hrGroup = hrNavGroupFor(ind);
  const withHr = (list: NavGroup[]): NavGroup[] => {
    if (!hrGroup) return list;
    const items = hrGroup.items.filter(([, href]) => hrefVisible(href));
    if (!items.length) return list;
    // HR sits just above the account / settings groups at the bottom.
    const at = Math.max(list.length - 1, 0);
    return [...list.slice(0, at), { ...hrGroup, items }, ...list.slice(at)];
  };

  if (ind && DESK_NAV_GROUPS[ind]) {
    // Bakery, FMCG, gym and HRM see only their own work and account settings: no retail menus.
    return withHr(
      DESK_NAV_GROUPS[ind].map((group) => ({
        ...group,
        items: group.items.filter(([, href]) => hrefVisible(href)),
      })).filter((group) => group.items.length > 0),
    );
  }

  if (ind === 'restaurant') {
    return withHr(
      RESTAURANT_NAV_GROUPS.map((group) => ({
        ...group,
        items: group.items.filter(([, href]) => hrefVisible(href)),
      })).filter((group) => group.items.length > 0),
    );
  }

  if (ind !== 'hotel') return withHr(pointed);

  const hotelItems = HOTEL_NAV_ITEMS.filter(([, href, module]) => {
    if (module === 'hotel' && !industryAllowsModule(ind, 'hotel')) return false;
    return hrefVisible(href);
  });
  if (!hotelItems.length) return mapped;

  const allowedHotel = new Set(hotelItems.map(([, href]) => href));
  const hotelGroups = HOTEL_NAV_GROUPS.map((group) => {
    if (group.id === 'hotel-inventory') {
      const invChildren = HOTEL_INVENTORY_PROCUREMENT_CHILDREN.filter(([, href]) => hrefVisible(href));
      const showInvParent = hotelItems.some(([, href]) => href === HOTEL_INVENTORY_PARENT_HREF);
      if (showInvParent && invChildren.length) {
        return { ...group, items: invChildren };
      }
      if (showInvParent) {
        return {
          ...group,
          items: hotelItems.filter(([, href]) => href === HOTEL_INVENTORY_PARENT_HREF),
        };
      }
      return { ...group, items: invChildren };
    }
    return { ...group, items: group.items.filter(([, href]) => allowedHotel.has(href)) };
  }).filter((group) => group.items.length > 0);
  if (!hotelGroups.length) return mapped;

  return withHr([...hotelGroups, ...pointed]);
}

/** Cashier sidebar: Sales, POS (or the restaurant till at a restaurant), and Help & Support.
 * Restaurant screens only show for restaurant companies (industry filter). */
export const CASHIER_NAV_MODULES: string[] = ['sales', 'pos', 'restaurant', 'support'];

/** Gift cards share the POS module. Cashiers stay on the till; other roles keep the page. */
/** Restaurant staff see only their job's screens (the server enforces the same jobs). */
export const FMCG_ROLE_HREFS: Record<string, string[]> = {
  fmcg_rep: ['/hrm?tab=me', '/fmcg', '/fmcg?tab=outlets', '/fmcg?tab=visits', '/fmcg?tab=orders', '/fmcg?tab=collections', '/fmcg?tab=van', '/fmcg?tab=complaints', '/fmcg?tab=merch', '/notifications', '/security', '/support'],
  fmcg_driver: ['/hrm?tab=me', '/fmcg', '/fmcg?tab=orders', '/fmcg?tab=collections', '/fmcg?tab=deliveries', '/fmcg?tab=van', '/fmcg?tab=pod', '/fmcg?tab=complaints', '/notifications', '/security', '/support'],
};

FMCG_ROLE_HREFS.fmcg_storekeeper = ['/hrm?tab=me', '/fmcg', '/fmcg?tab=livemap', '/fmcg?tab=warehouse', '/fmcg?tab=batches', '/inventory?tab=whstock', '/inventory?tab=adjust', '/inventory?tab=counts', '/notifications', '/security', '/support'];
FMCG_ROLE_HREFS.fmcg_quality = ['/hrm?tab=me', '/fmcg', '/fmcg?tab=livemap', '/fmcg?tab=quality', '/fmcg?tab=complaints', '/fmcg?tab=batches', '/fmcg?tab=pod', '/notifications', '/security', '/support'];
FMCG_ROLE_HREFS.fmcg_fleet = ['/hrm?tab=me', '/fmcg', '/fmcg?tab=livemap', '/fmcg?tab=fleet', '/fmcg?tab=deliveries', '/notifications', '/security', '/support'];

export const GYM_ROLE_HREFS: Record<string, string[]> = {
  gym_frontdesk: ['/hrm?tab=me', '/gym', '/gym?tab=door', '/gym?tab=members', '/gym?tab=classes', '/gym?tab=floor', '/gym?tab=shop', '/gym?tab=growth', '/gym?tab=setup', '/notifications', '/security', '/support'],
  gym_trainer: ['/hrm?tab=me', '/gym', '/gym?tab=door', '/gym?tab=classes', '/gym?tab=floor', '/gym?tab=fitness', '/gym?tab=mywork', '/notifications', '/security', '/support'],
};

export const HRM_ROLE_HREFS: Record<string, string[]> = {
  hrm_officer: [
    '/hrm', '/hrm?tab=people', '/hrm?tab=leave', '/hrm?tab=attendance', '/hrm?tab=clock', '/hrm?tab=shifts',
    '/hrm?tab=devices', '/hrm?tab=hiring', '/hrm?tab=training',
    '/hrm?tab=contracts', '/hrm?tab=kit', '/hrm?tab=notices', '/hrm?tab=me', '/notifications', '/security', '/support',
  ],
  hrm_payroll_officer: [
    '/hrm', '/hrm?tab=people', '/hrm?tab=leave', '/hrm?tab=attendance', '/hrm?tab=payroll', '/hrm?tab=loans', '/hrm?tab=reports',
    '/hrm?tab=me', '/notifications', '/security', '/support',
  ],
  hrm_recruiter: ['/hrm', '/hrm?tab=hiring', '/hrm?tab=me', '/notifications', '/security', '/support'],
  hrm_auditor: [
    '/hrm', '/hrm?tab=people', '/hrm?tab=leave', '/hrm?tab=attendance', '/hrm?tab=payroll', '/hrm?tab=loans', '/hrm?tab=reports',
    '/hrm?tab=hiring', '/hrm?tab=reviews', '/hrm?tab=training', '/hrm?tab=contracts', '/hrm?tab=kit', '/hrm?tab=claims', '/hrm?tab=notices',
    '/hrm?tab=me', '/notifications', '/security', '/support',
  ],
  hrm_employee: ['/hrm?tab=me', '/notifications', '/security', '/support'],
};

export const BAKERY_ROLE_HREFS: Record<string, string[]> = {
  bakery_baker: ['/hrm?tab=me', '/bakery', '/bakery?tab=baking', '/bakery?tab=production', '/bakery?tab=waste', '/bakery?tab=safety', '/bakery?tab=orders', '/notifications', '/security', '/support'],
  bakery_cashier: ['/hrm?tab=me', '/bakery', '/bakery?tab=counter', '/bakery?tab=orders', '/bakery?tab=deliveries', '/bakery?tab=trade', '/bakery?tab=regulars', '/bakery?tab=waste', '/bakery?tab=safety', '/notifications', '/security', '/support'],
  bakery_driver: ['/hrm?tab=me', '/bakery', '/bakery?tab=deliveries', '/bakery?tab=counter', '/notifications', '/security', '/support'],
};

export const RESTAURANT_ROLE_HREFS: Record<string, string[]> = {
  restaurant_waiter: ['/hrm?tab=me', '/restaurant/tips', '/restaurant/till', '/restaurant/orders', '/restaurant?tab=tables', '/restaurant?tab=kitchen', '/restaurant?tab=bar', '/restaurant/help', '/notifications', '/security'],
  restaurant_cashier: ['/hrm?tab=me', '/restaurant/tips',
    '/restaurant/till',
    '/restaurant/orders',
    '/restaurant/bills',
    '/restaurant/guests',
    '/restaurant/day-close',
    '/restaurant?tab=tables',
    '/restaurant?tab=kitchen',
    '/restaurant?tab=bar',
    '/restaurant/help',
    '/notifications',
    '/security',
  ],
  restaurant_kitchen: ['/hrm?tab=me', '/restaurant/tips', '/restaurant?tab=kitchen', '/restaurant?tab=bar', '/restaurant?tab=waste', '/restaurant/ingredients?tab=menu', '/restaurant/help', '/notifications', '/security'],
};

const HOTEL_STAFF_LINKS = ['/notifications', '/security', '/support'];
const HOTEL_ROOM_CARE_HREFS = [
  '/hotel?tab=housekeeping',
  '/hotel?tab=housekeeping#lost-found',
  '/hotel?tab=maintenance',
  '/inventory?tab=products',
  ...HOTEL_STAFF_LINKS,
];
const HOTEL_BOOKING_HREFS = [
  '/hotel',
  '/hotel?tab=reservations',
  '/hotel?tab=reservations#group-stay',
  '/hotel?tab=front-desk',
  '/hotel?tab=front-desk#guest-requests',
  '/hotel?tab=guests',
  '/hotel?tab=events',
];
const HOTEL_BILLING_HREFS = ['/hotel?tab=billing', '/hotel/invoices', '/hotel/shop', '/hotel?tab=cashier'];

/** Hotel staff menus. The server enforces the same jobs in `hotel_jobs.py`. */
export const HOTEL_ROLE_HREFS: Record<string, string[]> = {
  hotel_housekeeping: HOTEL_ROOM_CARE_HREFS,
  hotel_maintenance: HOTEL_ROOM_CARE_HREFS,
  hotel_reservations: ['/hrm?tab=me', ...HOTEL_BOOKING_HREFS, '/hotel?tab=rooms', ...HOTEL_STAFF_LINKS],
  hotel_front_desk: ['/hrm?tab=me', 
    ...HOTEL_BOOKING_HREFS,
    ...HOTEL_BILLING_HREFS,
    '/hotel?tab=rooms',
    '/hotel?tab=housekeeping',
    '/hotel?tab=housekeeping#lost-found',
    '/hotel?tab=maintenance',
    '/hotel?tab=services',
    '/hotel?tab=restaurant',
    '/hotel?tab=bar',
    '/printers',
    ...HOTEL_STAFF_LINKS,
  ],
  hotel_cashier: ['/hrm?tab=me', 
    '/hotel',
    '/hotel?tab=front-desk',
    '/hotel?tab=cashier#night-audit',
    '/accounting',
    ...HOTEL_BILLING_HREFS,
    ...HOTEL_STAFF_LINKS,
  ],
};

export function navItemVisibleForRole(role: string, href: string, menu = false): boolean {
  const jobs = RESTAURANT_ROLE_HREFS[role] || HOTEL_ROLE_HREFS[role] || BAKERY_ROLE_HREFS[role] || FMCG_ROLE_HREFS[role] || GYM_ROLE_HREFS[role] || HRM_ROLE_HREFS[role];
  if (jobs) {
    // A menu link must be on the list exactly. A page path (from the address bar) is allowed
    // when one of the role's links lives on it (the kitchen tab lives on /restaurant).
    if (menu || href.includes('?')) return jobs.includes(href);
    const path = (href.split('#')[0] || '').replace(/\/$/, '') || '/';
    return jobs.some((job) => job.split('?')[0] === path);
  }
  if (role !== 'cashier') return true;
  const path = (href.split('?')[0] || '').split('#')[0];
  if (path === '/gift-cards' || path.startsWith('/gift-cards/')) return false;
  if (path === '/customers' || path.startsWith('/customers/')) return false;
  if (path === '/sales/crm') return false;
  return true;
}

export const HOTEL_CASHIER_NAV_MODULES: string[] = [
  'hotel',
  'pos',
  'accounting',
  'notifications',
  'security',
  'support',
];

/** Path prefix → nav module. Longest prefix wins. Aligns with backend MENU_MODULE_BY_PATH. */
export const NAV_MODULE_BY_PATH: Record<string, string> = {
  '/platform/staff': 'platform_staff',
  '/platform/reports': 'platform_reports',
  '/platform/support': 'support',
  '/platform/packages': 'platform_packages',
  '/platform': 'platform',
  '/dashboard': 'dashboard',
  '/company': 'company',
  '/inventory': 'inventory',
  '/prescriptions': 'inventory',
  '/sales': 'sales',
  '/customers': 'sales',
  '/pos': 'pos',
  '/gift-cards': 'pos',
  '/ecommerce': 'ecommerce',
  '/purchasing': 'purchasing',
  '/expenses': 'expenses',
  '/accounting': 'accounting',
  '/billing': 'accounting',
  '/hospital': 'hospital',
  '/credit': 'credit',
  '/tax': 'tax',
  '/stores': 'stores',
  '/hotel': 'hotel',
  '/fmcg': 'fmcg',
  '/restaurant': 'restaurant',
  '/bakery': 'bakery',
  '/gym': 'gym',
  '/hrm': 'hrm',
  '/reports': 'reports',
  '/notifications': 'notifications',
  '/audit': 'audit',
  '/backup': 'backup',
  '/jobs': 'platform',
  '/integrations': 'company',
  '/security': 'security',
  '/ai': 'ai',
  '/users': 'users',
  '/departments': 'users',
  '/admin': 'users',
  '/printers': 'printers',
  '/support': 'support',
};

const NAV_PATH_PREFIXES = Object.keys(NAV_MODULE_BY_PATH).sort((a, b) => b.length - a.length);

export function navPathname(pathname: string): string {
  const noHash = pathname.split('#')[0] || '/';
  return (noHash.split('?')[0] || '/').replace(/\/$/, '') || '/';
}

export function navModuleForPath(pathname: string): string | null {
  const path = navPathname(pathname);
  for (const prefix of NAV_PATH_PREFIXES) {
    if (path === prefix || path.startsWith(`${prefix}/`)) return NAV_MODULE_BY_PATH[prefix];
  }
  return null;
}

export function roleHomePath(role: string, industry?: string | null): string {
  const ind = normalizeIndustry(industry);
  // Ribdigi House field marketers have their own app, outside the company workspace.
  if (role === 'field_marketer') return '/field';
  // Ribdigi House CRM staff work only in the CRM.
  if (role.startsWith('crm_')) return '/crm';
  // A restaurant rings on its own till; the retail POS refuses restaurant companies.
  if (role === 'cashier') return ind === 'restaurant' ? '/restaurant/till' : '/pos';
  if (role === 'restaurant_waiter' || role === 'restaurant_cashier') return '/restaurant/till';
  if (role === 'restaurant_kitchen') return '/restaurant?tab=kitchen';
  if (role === 'restaurant_manager') return '/restaurant';
  if (
    ind === 'restaurant' &&
    (role === 'store_manager' || role === 'sales_officer' || role === 'inventory_officer')
  ) {
    return '/restaurant';
  }
  if (role === 'hotel_housekeeping') return '/hotel?tab=housekeeping';
  if (role === 'hotel_maintenance') return '/hotel?tab=maintenance';
  if (role === 'hotel_front_desk') return '/hotel?tab=front-desk';
  if (role === 'hotel_reservations') return '/hotel?tab=reservations';
  if (role.startsWith('hotel_')) return '/hotel';
  if (role === 'super_admin' || role.startsWith('platform_')) return '/platform';
  return '/dashboard';
}

const RECORD_SCOPE_KEY = '_record_scope';

/** Modules a custom role may open in nav. `*` = all (company-admin-style map). */
export function navAllowlistFromPermissions(
  permissions: Record<string, string[]> | null | undefined,
): string[] | '*' {
  if (!permissions) return [];
  if (permissions['*']?.includes('*')) return '*';
  const out: string[] = [];
  for (const [mod, actions] of Object.entries(permissions)) {
    if (mod === RECORD_SCOPE_KEY || mod === '*') continue;
    if (!Array.isArray(actions)) continue;
    // Help & Support is granted as ticket actions (create, view_own…), not read/write.
    const helpDesk = mod === 'support' && actions.length > 0;
    if (helpDesk || actions.includes('*') || actions.includes('read') || actions.includes('write')) {
      out.push(mod);
    }
  }
  return out;
}

/** Return a replace target when the current path is outside the role's nav allowlist. */
export function unauthorizedNavRedirect(
  pathname: string,
  role: string,
  allowed: string[] | '*',
  industry?: string | null,
): string | null {
  if (!role) return null;
  const path = navPathname(pathname);
  const home = roleHomePath(role, industry);
  // Role path blocks (cashier /customers, /gift-cards) apply even when the module is allowed.
  if (!navItemVisibleForRole(role, path)) {
    if (path === navPathname(home)) return null;
    return home;
  }
  if (allowed === '*') return null;
  const mod = navModuleForPath(path);
  if (!mod) return null;
  if (allowed.includes(mod)) return null;
  if (path === navPathname(home)) return null;
  return home;
}

export function industrySpecificHrefAllowed(
  href: string,
  industry: string | null,
  enabledModules: string[] | null
): boolean {
  const path = href.split('?')[0];
  const packageSet =
    enabledModules && enabledModules.length > 0
      ? new Set(enabledModules.map((m) => m.toLowerCase()))
      : null;
  for (const mod of INDUSTRY_SPECIFIC_MODULES) {
    if (path === `/${mod}` || path.startsWith(`/${mod}/`)) {
      if (!industryAllowsModule(industry, mod)) return false;
      if (!packageSet || !packageSet.has(mod)) return false;
    }
  }
  return true;
}
