# Ribdigi ERP Desktop: user guide

## Two windows

| Window | Open with | For |
|---|---|---|
| ERP | Window menu, **Open ERP window**, Ctrl+Shift+E | the full ERP: inventory, purchasing, accounting, reports |
| Point of Sale | Window menu, **Open Point of Sale window**, Ctrl+Shift+P | selling at the till |

Both use the same sign-in. The server decides what each person may see and do, exactly as in the browser.

## Selling

Use the till as you do in the browser: scan or search, add to the cart, choose how the customer pays, press Pay.
The server is the authority for prices and totals. When you are offline, the till uses the prices it saved earlier and the server re-checks them when the sale is sent.

### Payments

- The till **records** how the customer paid. It does not take the money itself for card, bank transfer or an outside Mobile Money payment: take the card on the card machine, check the transfer has arrived, or confirm the phone payment first, then press Pay.
- Mobile Money charged **through the ERP** (the phone prompt) is shown as paid only after the provider confirms it. Nothing here is marked paid because someone said so.
- Wallet, gift card and loyalty points need the server and are not available offline.
## Working without internet

- The top of the till tells you when you are offline.
- You can keep selling with cash, Mobile Money, card, bank transfer or credit. These are **recorded only** while offline: the till cannot check them, so confirm the card or phone payment before you press Pay. Sales are saved on the PC and sent automatically when the connection returns.
- Wallet, gift card and loyalty points need the server and cannot be used offline. The till does not send a phone prompt while offline.
- Nothing saved offline is ever deleted by the app, even if a send fails. See OFFLINE_SYNC.md.

## Receipt printer and cash drawer

Window menu, **Hardware settings** (Ctrl+Shift+H).

1. **Printer:** pick the receipt printer. Three kinds are supported:
   - a printer installed in Windows (`windows:<name>`),
   - a network printer on your shop network (`tcp:192.168.x.x:9100`),
   - a printer on a serial port (`serial:COM3`).
2. **Test print** prints a short slip. It only prints when you press it.
3. **Drawer:** the cash drawer opens through the printer. **Test drawer** sends one pulse.
4. **Print agent pairing:** needed only so the cloud ERP can queue receipts for this PC. Get a pairing code in the ERP (Settings, Printers), type it into the Hardware window.

A receipt that could not print stays in the queue and shows the reason. It is never reported as printed unless the printer accepted it.

## Barcode scanners

A scanner that types like a keyboard works in the search box with no setup.

## Updates

The Window menu has **Check for updates**. If your administrator set up updates, you are asked first, then asked again before the app restarts. If your build has no update address it says so.

## Signing out

Sign out when you leave a shared till. Signing out keeps unsent sales on the PC; they are sent when the next person signs in.
