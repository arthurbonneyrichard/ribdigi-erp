# Accessibility, mobile and performance audit (3 Dec 2026)

**Scope and honesty.** A first pass, not a certification. Desktop width only, production build, local machine, small test database, signed in as a company admin. The accessibility checks are my own script (axe-core was not available), so they cover a short list and are not a WCAG audit. No screen reader or keyboard-only walkthrough was done.

## Accessibility (desktop, 7 pages: Sales, Inventory, Customers, Dashboard, POS, plus earlier Prescriptions, Bakery Production)
Checked per page: controls without a name, inputs without a label, images without alt, duplicate ids, heading order, tap targets under 24 px.

| Check | Result |
|---|---|
| Buttons, links and inputs without an accessible name | None found (5 pages scripted) |
| Images without alt text | None |
| Duplicate ids | None |
| Heading order skips | None |
| Page heading (h1) | **POS had none** (the till hid its own). Fixed: screen-reader-only heading added |
| Tap targets under 24 px | Footer "A Ribdigi House Product" link (12 px), POS "Clear" (23 px) and "+ New customer" (14 px): fixed. Sidebar collapse toggle (18x28 box): hit area enlarged with an invisible margin, visible size unchanged. Dashboard checklist links (17 px) are inline text links, which WCAG exempts: left alone |
| Colour contrast | Not measured by this pass. The project notes record a contrast fix for text on brand green on 15 Nov |
| Keyboard order, focus traps, screen reader | Not tested. Dialogs use a shared FormModal with focus trapping and Escape (read in code, not exercised) |

## Mobile
**Not tested visually.** The browser tool would not resize the page to a phone width, and the app refuses to load inside a frame (a good security setting), so I could not emulate one.
From the code: 39 of 42 stylesheets contain breakpoints (most at 720, 900, 640 px), there is a mobile menu button with a backdrop, the viewport meta tag is present, and form inputs have a 40 px minimum height. There are no `pointer: coarse` rules. Three stylesheets have no breakpoints: customer display, cashier passcodes, cashier performance.
Needs a real phone or Chrome device mode pass.

## Performance (local, production build, empty-ish database)
| Page | JS transferred | Requests | DOM nodes | Interactive |
|---|---|---|---|---|
| Sales | 783 KB | 137 | 541 | ~200 ms |
| Inventory | 869 KB | 129 | 564 | ~54 ms |
| Customers | 716 KB | 123 | 504 | ~56 ms |
| Dashboard | 712 KB | 122 | 783 | ~53 ms |
| POS | 768 KB | 157 | 661 | ~77 ms |

Local numbers say nothing about a phone on a mobile network. 700-870 KB of JavaScript and 120-157 requests per page is on the heavy side for a slow connection; the earliest win would be checking why the till loads 157 requests. Large tables, long lists and the report pages were not loaded with real volumes.

## Fixes made in this pass
POS page heading; four small tap targets; the two new test files now run in the project's own test command (they had used a test tool the project does not install).

## Still to do
Phone-width pass on a real device; a contrast measurement tool (axe or Lighthouse) run in CI; keyboard and screen reader walkthrough of sign-in, till and one dialog; page-weight check on a throttled connection with real data volumes.
