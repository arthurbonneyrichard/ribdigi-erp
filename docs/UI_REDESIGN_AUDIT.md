# UI redesign: Phase 1 audit and plan (30 Nov 2026)

Status (later the same day): screenshot received. First preview built, uncommitted, in `C:\Users\arthu\ribdigi-ui-redesign` (branch `ui-redesign-2026-11-30`): Light / Dark / System, new sidebar and top bar, retail dashboard. Orange applies to the signed-in app only. Waiting for approval before other screens. Pictures: `docs/ui-preview/` in that folder. The new frame is limited to retail; other desks and tills are unchanged. A sign-in fix is included: someone already signed in who returns to `/` is now sent to their own screen. Results: after the retail limit, 252 tests that read the changed frontend passed and, after the sign-in fix, the 49 sign-in page tests, 58 frontend tests and the production build passed. An earlier run with the backend sign-in tests gave 349 passed, 1 skipped; `test_simultaneous_wrong_tries_lock_once` is intermittent (failed 1 of 4 repeats; no backend code changed). The findings below describe the code before the preview.

Method: file listings and targeted searches of `frontend/` and `backend/`. Nothing was run in a browser, and no tests or builds were run.

## What exists

| Area | Finding |
|---|---|
| Stack | Next 16.4.6, React 19.2.9, plain CSS. No UI, chart or CSS framework. |
| Shell | One `components/Shell.tsx` (2,720 lines) shared by all signed-in pages via `app/(dashboard)/layout.tsx`. It already has an edge collapse/expand button. |
| Navigation | `lib/tenantNav.ts` (1,279 lines): per-industry and per-role menus. |
| Theme | `lib/theme.ts`: light and dark, saved per user in this browser, applied before paint by a script in `app/layout.tsx`. Toggle in the top bar. **No System option.** The choice does not follow a user to another device (no theme column found in `models.py`). |
| Styling | About 21,500 lines in 40+ CSS files. `app/globals.css` is 9,955 lines with about 1,255 hex colour literals. Hotel, till and restaurant CSS hold about 200, 200 and 190 more. |
| Palette | Logo greens as CSS variables in `:root`, with contrast rules recorded in `AGENTS.md`. |
| Tables | 390 `<table>` elements across 89 files. No shared table component was found. |
| Dashboards | Retail and wholesale use `/dashboard`; hotel, restaurant, bakery, FMCG, gym and HRM have their own pages and data. |
| Industries | Offered: retail, wholesale, hotel, restaurant, fmcg, bakery, gym, hrm. Pharmacy is legacy (old companies only). |
| Transfers | `usesStoreStockTransfers` excludes only hotel. Whether menus also check the number of stores is not yet verified. |

## Risks

1. **Uncommitted work.** The main folder (branch `bakery-industry-features`) held 69 changed or new files when the audit began, including `globals.css`, `Shell.tsx` and several screen stylesheets.
2. **Tests read the frontend source.** 40 backend test files mention `globals.css`, `Shell.tsx` or the dashboard page, and many more read other frontend files. Class names, `aria-label`s and visible wording must be kept or the tests updated with approval.
3. **Orange contrast.** White on `#FF9F32` is about 2.1:1. Orange buttons and selected cards need near-black text (about 9.7:1). Orange text on white also fails; a darker orange (around `#A85B00`, about 5:1) is needed there.
4. **Hardcoded colours.** Light/dark consistency needs colours moved to tokens screen by screen. Changing `--brand` to orange in place would break green-specific pairings.

## Brief items that need checking before they are promised

- Each executive KPI (net profit, cash position, previous-period comparison) against what the APIs return today.
- Shared table features (column visibility, bulk actions, export) per list endpoint.
- Which quick actions each role is allowed.
- Gym, HRM and hospital screens are not named in the brief. Plan: give them the shared shell and tokens.

## Plan

1. **Tokens and theme.** Semantic tokens (page, surface, secondary panel, border, text, muted, accent, on-accent) for both themes; add Light / Dark / System with no flash and live OS following.
2. **Shell.** Sidebar, top bar, theme menu, notifications, user menu, phone navigation.
3. **Shared components.** Card, filter pills, table, empty, loading and error states.
4. **Retail dashboard**, reviewed against the screenshot before going further.
5. **Other desks**, one at a time, keeping their own data.
6. **Modules**, then **POS and tills** last, with payment and printing behaviour unchanged.
7. After each step: affected backend tests, frontend tests, production build, and a look in both themes at desktop and phone widths.

No commit, push or deployment without approval.

## Later on 30 Nov: all green screens

At the user's request the new look now covers every signed-in desk, the tills and sign-in, via `frontend/postcss/ribdigi-theme.js` (build-time colour conversion; remove it from `postcss.config.js` to undo) and `workspace.css`. Customer-facing shop, restaurant website, digital menu, print and email stay green, as do success states. Preview: port 3001. Checked by scanning pages of retail, hotel, bakery, FMCG, gym, HRM (local demo companies) and restaurant (sample company, without data) in both themes; the platform owner console and phone widths of the other desks were not looked at. 295 frontend-reading backend tests, 58 frontend tests and the production build passed; a few small style edits followed. No sale was charged on a till.

## Merged into the main folder (30 Nov)

Final colours: green accent (not orange), blended highlights, original greeting banner, sign-in and password pages in the old green. Merged uncommitted into the main working copy; backup in `C:\Users\arthu\ribdigi-ui-backup-2026-11-30`. In the main folder: 295 frontend-reading backend tests and 58 frontend tests passed; type check passed in the app container. Customer booking, ordering and legal pages were not reviewed.

## Original colours restored (30 Nov, evening)

The user asked to keep the new design in the previous colours and to push. The build-time recolour (`postcss.config.js`, `postcss/ribdigi-theme.js`) and `login-green.css` were removed, so every stylesheet shows its own greens again. `workspace.css` tokens now use the brand greens: forest sidebar, mist (light) or deep-forest (dark) pages. Earlier sections that mention orange, near-black or the plugin are history. Pushed to `main` only; `production` (live site) is unchanged.

## Industry dashboards (1 Dec)

Hotel, restaurant, bakery, distribution, gym and HR dashboards now use the retail layout (headline counts, shortcut pills, section titles, notched cards, one highlight card), each with its own figures; shared markup is look-only (`components/WorkspaceParts.tsx`). Also fixed: restaurant till dish names and prices were hidden at 1440x900 (older fault), faint dish prices in dark mode, and the gift card box in dark mode (that screen's styles are other uncommitted work). Screenshots: both themes at desktop and phone width on local demo data (restaurant on a disposable database). The bakery driver view, staff-role views, till sales and payments were not exercised.

## Feature screens, cards and font (1 Dec)

- **Every desk screen** moved off its older dark greys onto the workspace colours, with the same title cards, boxes and buttons. Phone title cards and the restaurant kitchen header text overlap were fixed.
- **Font:** Inter (self-hosted, `public/fonts`) on the signed-in app; public shop, menu, booking and member pages keep their own.
- **Restaurant cards:** Orders, Kitchen and Bar cards use the dashboard's notched shape, 30% larger than the compact version; tickets in a row share a height.
- **Restaurant till:** each unsent dish has a Kitchen / Bar switch (optional `station` on an order line; the menu item decides when omitted) and one Send button. Sending says which screen got the order; an empty Kitchen or Bar screen points to the other.
- **Receipt printer panel:** sits in the middle of the screen.
- Checked in the separate copy with sample data in both themes at desktop and phone widths. Full-screen kitchen view, real payments and a physical printer were not exercised.

## Open decisions

1. Promote to `production` (this deploys the live site).

## Screen-by-screen check (4 Dec)

Every sidebar screen of retail, hotel, restaurant, bakery, distribution, gym, HR and the owner console was captured with a company admin (or platform owner) in light and dark at 1400 px and 390 px (564 captures; code at `main` 72c04f1949, local SQLite demo data). Automated checks (sideways overflow, unstyled controls, contrast on solid backgrounds, light boxes in dark theme) plus a review of contact sheets (not every capture was opened at full size). The screens already follow the workspace design, so no redesign was made; these faults were fixed:

| Fault | Fix |
|---|---|
| Owner console banners: quick links, Refresh and Export CSV were white on white (light theme) | `workspace.css` |
| Privacy requests empty state unreadable in dark theme | `workspace.css` |
| Tab and chip counts hard to read (1.15 and 1.69 to 1) | `workspace.css` |
| Subscription plan name dark on the green plan card | `workspace.css` |
| Server health alert count at 4.27 to 1 | `monitor.css` |
| Restaurant Staff on phones: role names printed over their descriptions | `restaurant-desk.css`, one class in `staff/page.tsx` |
| Restaurant End of day on phones: Print ran off the screen | `restaurant-desk.css` |
| Notifications on phones: alert text squeezed to one word a line | `notify-ui.css` |

Left to the parallel branch `a11y-mobile-2026-12-04`: the empty Search button on phones, the till on phones, keyboard behaviour.

Not covered: staff-role views, dialogs and drawers, screens not in the sidebar, pharmacy and wholesale companies, public shop/menu/booking pages, tablet widths, real devices.
