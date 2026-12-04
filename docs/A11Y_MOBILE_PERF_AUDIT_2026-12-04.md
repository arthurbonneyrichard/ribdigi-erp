# Phone, contrast and keyboard pass (4 Dec 2026)

Follows `A11Y_MOBILE_PERF_AUDIT_2026-12-03.md`. Branch `a11y-mobile-2026-12-04`, based on `main` `7c1c609a04`.

**How it was measured.** Local production build, throwaway PostgreSQL with a very small test dataset, signed in as a company admin. Installed Chrome driven by Playwright with phone emulation (360x800, 390x844), tablet (768x1024) and desktop (1280x800). Contrast was computed by our own script (axe-core is not installed), light and dark themes, with text over gradients sampled from screenshot pixels. This is not a WCAG audit or a certification. No real phone and no screen reader were used.

**Pages.** Retail: dashboard, POS, sales, inventory, cost centres, automation, bins, CRM, customer display. Bakery: desk and production. Pharmacy: prescriptions (with compliance panels). Pixel-sampled contrast covered only dashboard, POS, sales, inventory, automation, bakery and bakery production. Keyboard: sign-in, till, Ctrl+K search, three add dialogs (two also at 360 px) and the group price list.

## Found and fixed (first round)

| Problem | Where | Fix |
|---|---|---|
| Lock and Open drawer pushed off the screen, unreachable on phones | POS at 360 and 390 px | Till top bar wraps below 600 px |
| Search button was an empty circle on phones, and styled like the red sign-out button | Top bar, all pages | Neutral button with a search icon |
| Tab moved behind the open search; focus was not returned on close | Ctrl+K search | Focus kept inside and restored |
| Escape on the group price list also closed the window under it | Any stacked dialogs (`FormModal`) | Only the top dialog responds |
| Escape did not close the phone menu | Sidebar | Added |
| Contrast 3.95:1 (product code), 4.44:1 (stock word), 4.04:1 (company chip on dashboard greeting) | POS, inventory, dashboard | Removed dimming; darker chip |
| Search button taller than its neighbours after the restyle | POS top bar, desktop | Set to the same 32 px |
| Tap targets under 24 px: split payment, "Discount, coupon and receipt options", "Show as a table" | POS, desk dashboards | At least 24 px |

## Passed
- No page scrolled sideways at 360, 390 or 768 px.
- Sign-in at 360, 390, 768 and 1280 px: nothing cut off, no small targets or unnamed controls, no contrast failure on solid backgrounds (7 text items over gradients were not pixel-sampled).
- Sign-in and the till: every Tab stop had a visible focus change.
- Add automation rule, cost centre and lead dialogs: focus kept inside, Escape closes, focus returns, fit a 360 px screen.
- The phone menu opens, and closes from the backdrop.

## Second round (same day): the open items

Branch fast-forwarded to `main` `72c04f1949`.

| Item | Done | Checked |
|---|---|---|
| Cramped phone till | Below 600 px the till shows **Products** or **Cart**, with a bottom bar (item count and total). The total and **Pay** stay pinned on the cart. | A real sale at 360 and 390 px, F2 and F9 from a keyboard, a stock refusal, focused pay buttons not hidden; 768 and 1280 px unchanged (35/35) |
| "+ New customer" in dark theme | Lighter green | Computed colour |
| No skip link | **Skip to main content** | First Tab on till and dashboard |
| Keyboard focus slipped out of "Add supplier" | `FormModal` counted fields inside a folded section | Retail pop-ups on sales, inventory, purchasing, stores and tax, at desktop and 360 px |
| Restaurant till pop-ups, restaurant staff and gym "Sell plan": Tab left the pop-up, Escape did nothing | New `lib/dialogKeys.ts`; Escape presses the pop-up's own close button | Pick a table, open bills, till shift, staff member, sell plan |
| Restaurant till **Open bills** cut off at 360 px; small links and rows on restaurant and hotel pages | Buttons wrap; 24 px minimum | Desk rerun |
| `/me` asked for twice on every page load | The first refresh reuses the sign-in check's answer | Request count |

The skip-link lines in `Shell.tsx` and `globals.css` are a copy of another session's uncommitted work in the shared tree, taken so both merge cleanly.

### Other desks
Hotel, restaurant, FMCG, gym and HRM demo companies, local build: dashboards and desk home pages (plus the hotel calendar, restaurant till and digital menu). No sideways scroll at 360, 768 or 1280 px and no solid-background contrast failure in either theme (the script's items over gradients were not pixel-sampled on these desks). Hotel "Edit stay" and "Edit guest" pop-ups already behaved. The HRM and FMCG "Add" shortcuts open forms on the page, not pop-ups. **Their other tabs, and other pop-ups (bakery, FMCG, HRM, hotel shop and invoices, most restaurant back-office pages, platform), were not checked.**

Not opened by any test, although they use the new helper: the restaurant till's dish **Extras**, **Take payment**, **Payment taken** and **Shift closed** sheets, and the gym **Cancel** and **Book** pop-ups. On **Take payment** and **Payment taken**, Tab stays inside but Escape deliberately does nothing (money screens, untested).

### Accessibility tree
A structure check only, **not a screen reader test**: sign-in, retail till and the supplier pop-up showed no unnamed button, link or field in Chrome's accessibility tree.

## Page requests
Desktop, signed in, counted until the network was quiet.

| Page | Requests | of which Next.js page prefetches | API calls |
|---|---|---|---|
| POS | 133 (was 136) | 89 | 19 |
| Sales | 134 (was 136) | 92 | 18 |
| Dashboard | 119 (was 124) | 86 | 8 |

About two thirds are the sidebar warming about 30 other pages in advance, which makes the next click fast. From this change it is skipped when the browser reports data saver, 2G or 3G (`lib/slowLink.ts`); a screen is then loaded when it is hovered, touched or opened. Safari and Firefox report nothing, so they keep the advance loading.

Measured after merging `main` at `3b9061f91c`, with the browser's link type simulated:

| Page | Fast link | 3G or data saver | Page prefetches (fast / lean) |
|---|---|---|---|
| POS | 135 | 46 | 90 / 1 |
| Sales | 132 | 42 | 90 / 0 |
| Dashboard | 119 | 54 | 86 / 21 (links on the page itself) |

A sidebar click still opened its page in all three. The phone sale (35/35) and retail pop-up checks were repeated on the merged build; 66 frontend tests, a clean type check and the 198 backend tests around the sidebar passed.

## Still open
- **Rate limit:** the read limit is counted per network address and company, and a few sign-ins and dashboard loads from one address hit it; `/me` returned 429 and pages sat on "Checking your account…" when captured. Worth testing with several tills behind one shop connection.
- **Not tested:** a screen reader, a real phone, browser zoom, and the pop-ups listed above.

## Checker artefacts (not faults)
SVG chart text ("100%", "HEALTHY", chart values) reads as 1:1 because the sampler cannot hide SVG fills. The sidebar edge handle looks under 24 px but has an invisible larger hit area.

## First load on a slow phone link
Chrome throttling: 1.6 Mbit/s down, 150 ms round trip, processor 4x slower, cache off, local server, tiny dataset.

| Page | Main control shown | Network quiet | Requests | Transferred |
|---|---|---|---|---|
| Sign-in | 2.7 s | 5.3 s | 28 | 481 KB |
| POS | 5.6 s | 10.5 s | 135 | 964 KB |
| Sales | 4.5 s | 9.6 s | 137 | 876 KB |
| Dashboard | 4.8 s | 10.2 s | 124 | 934 KB |

120 to 137 requests per signed-in page is the first thing to look at.

## Verification
Final state: type check clean, production build, 64 frontend tests, and the 212 backend test files that read changed frontend files (893 passed, 3 skipped).

First round: type check clean. 64 frontend tests passed. The 154 backend test files that read the changed frontend files passed (585 tests); the till stylesheet changed afterwards; its tests (15) were re-run and the production build succeeded.
