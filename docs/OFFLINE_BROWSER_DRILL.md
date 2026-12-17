# Offline POS browser drill (needs a person at a real browser)

Automated tests cover grants, queue, sync, conflicts and replay (`backend/tests/test_offline_pos_*.py`, `npm run test:offline`). They cannot cover a real browser losing its network, a closed tab or a private window. Run this once per release on a staging copy, on the till's real device. Record each result as PASS / FAIL with the time and your initials.

Setup: Chrome (or the till's browser), a cashier with a till PIN, one store with a product at stock 10, an open shift, and a printer if the till uses one. Open DevTools > Network.

| # | Step | Expected | Result |
|---|---|---|---|
| 1 | Sign in, open POS, press **Get offline access** (online) | Grant issued; offline badge shows the stock set aside | |
| 2 | DevTools > Network > Offline. Ring a sale of 2 (cash) | Sale completes, receipt shows, badge shows 1 waiting | |
| 3 | Reload the page while still offline | POS loads from cache; the waiting sale is still listed | |
| 4 | Ring a second sale of 1 (card) | Completes; 2 waiting | |
| 5 | Close the tab, reopen the site while offline | POS opens; 2 waiting; no data lost | |
| 6 | Switch network back On | Both sales upload once; waiting count goes to 0 | |
| 7 | In ERP > Sales/POS check receipts | Exactly 2 sales, stock 7, no duplicates, shift totals match cash and card | |
| 8 | Repeat step 2, then press **Sync** twice quickly while online | Still one sale per receipt | |
| 9 | Second device with the same login, same store, also offline: sell 9 on each | Combined sales never exceed the stock set aside; the extra shows as a visible conflict, not a silent loss | |
| 10 | Let a grant expire (or set the device clock forward past the grant window), sell offline | Sale blocked or flagged as the policy says; none lost | |
| 11 | Private/incognito window: get a grant, sell offline, close the window | Warn that the waiting sale is lost with the window (expected); record what the screen said | |
| 12 | Clear site data with a sale waiting | Warn or recover from the journal if supported; record what happened | |
| 13 | Pharmacy tenant: ring a prescription-only product offline | Blocked with the reason shown | |
| 14 | Wholesale tenant: ring 10 units offline | Quantity-break price applied | |
| 15 | Close the shift | Offline sales are included; counted cash vs expected is correct | |

After the drill, copy the table into the release notes. A FAIL on 2, 5, 6, 7 or 9 blocks release.
