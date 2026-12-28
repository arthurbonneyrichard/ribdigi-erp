# Ribdigi ERP Lifetime: price list

Paid once, no subscription. Prices are in Ghana cedis (GH₵). Hardware (computers, printers, scanners, drawers, tablets) is not included.

| Plan | Price | Devices per branch | Branches |
|---|---|---|---|
| **Starter** | **GH₵3,500** | 2 (the main computer + 1 other device) | 1 |
| **Business** | **GH₵6,500** | 8 (the main computer + 4 tills + 3 kitchen screens or phones) | 1 |
| **Extra branch** (add-on) | **GH₵3,000** each | adds the plan's device allowance again | +1 |

Examples: Starter with 1 extra branch = GH₵6,500 (2 branches, 4 devices). Business with 2 extra branches = GH₵12,500 (3 branches, 24 devices).

Every Lifetime licence includes the full ERP for the licensed business type, working without internet (everything runs on the customer's own main computer over their own Wi-Fi), backups made from the app, and moving the data to the Ribdigi online server later. There is no free trial in the app.

## What the app enforces

- **Devices:** "Devices" counts the main computer. The shop-network door lets in at most (devices - 1) other devices at once. A device over the limit sees "Too many devices are connected".
- **Branches:** the number of stores in the app is limited to the licensed branches. Adding more is refused until an extra branch is bought. Branches already created are never deleted.
- The plan is **signed into the licence**, so it cannot be added, removed or changed by editing the file.
- A licence with **no plan** (every licence issued before plans existed) has **no limits**, exactly as before.

## Issuing a plan

- **Owner console, Platform, Licences:** choose the plan and extra branches when making an activation code. The price and the limits are shown before you make the code and kept in the table.
- **Command line:** `node tools/licence.cjs issue ... --plan starter|business [--extra-branches N]`.

The numbers live in two places that must be changed together: `backend/app/lifetime_plans.py` and `desktop/electron/licence/plans.ts`.
