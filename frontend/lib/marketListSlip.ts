import { apiFetch } from './api';
import { openReceiptPrintWindow } from './posReceiptPrint';

/** Print a market list as an 80mm slip through this device's print window (not the till print agent). */
export async function printMarketListSlip(poId: string) {
  const res = await apiFetch(`/purchasing/orders/${poId}/market-list?paper=80mm`);
  if (!res.ok) throw new Error(`Print failed (${res.status})`);
  if (!openReceiptPrintWindow(await res.text(), '')) throw new Error('Print failed');
}
