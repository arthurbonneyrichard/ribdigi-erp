'use client';

/**
 * Restaurant till. Its own screen, not the retail POS: every sale is a restaurant
 * order (restaurant_orders), so table bills, takeaway and walk-up all go through
 * the kitchen flow and never touch the retail till tables.
 */

import Link from 'next/link';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { openCustomerDisplay, useCustomerDisplay } from '../../../../lib/customerDisplay';
import { api, apiFetch } from '../../../../lib/api';
import { getMe } from '../../../../lib/meCache';
import PosLockGate, { PosLockButton, useTillSale } from '../../../../components/PosLockGate';
import { formatMoney } from '../../../../lib/format';
import { sentWhere } from '../../../../lib/restaurantStations';
import TillMomoPrompt from '../../../../components/TillMomoPrompt';
import {
  OFFLINE_METHODS,
  applySyncResults,
  enqueueSale,
  isLinkDown,
  newOfflineRef,
  offlineBill,
  offlineLabel,
  pendingSales,
  readQueue,
  readTillCache,
  saveTillCache,
  syncBody,
  tillDeviceId,
  writeQueue,
  type OfflineSale,
  type PriceSheet,
  type SyncResult,
  happyPercent,
} from '../../../../lib/restaurantOffline';
import { printPaymentReceipt, requestReceiptPrint } from '../../../../lib/receiptPrint';
import { dialogKeys } from '../../../../lib/dialogKeys';
import './restaurant-till.css';

const dishPhotos = new Map<string, string>();

/** The till loads a dish photo with the signed-in session, because the list only carries a storage key. */
function DishPhoto({ productId, version }: { productId: string; version: string }) {
  const key = `${productId}:${version}`;
  const [src, setSrc] = useState(dishPhotos.get(key) || '');
  useEffect(() => {
    if (dishPhotos.has(key)) {
      setSrc(dishPhotos.get(key) || '');
      return;
    }
    let live = true;
    apiFetch(`/restaurant/till/dish-image/${productId}`)
      .then(async (res) => {
        if (!res.ok) return;
        const url = URL.createObjectURL(await res.blob());
        dishPhotos.set(key, url);
        if (live) setSrc(url);
      })
      .catch(() => undefined);
    return () => {
      live = false;
    };
  }, [key, productId]);
  return src ? <img src={src} alt="" decoding="async" /> : <span className="rtill-dish-initial" aria-hidden />;
}

type Row = Record<string, any>;
type Mode = 'dine_in' | 'takeaway' | 'delivery';
type Method = 'cash' | 'card' | 'mobile_money' | 'wallet';

type Station = 'kitchen' | 'bar';

type DraftLine = {
  key: string;
  product_id: string;
  name: string;
  price: number;
  quantity: number;
  modifier_ids: string[];
  modifier_names: string[];
  modifier_total: number;
  note: string;
  /** A set meal: the server puts its dishes on the bill. */
  combo?: boolean;
  /** Where it is made; starts as the menu says and can be switched on the ticket. */
  station?: Station;
};

const MODES: { id: Mode; label: string; hint: string }[] = [
  { id: 'dine_in', label: 'Dine in', hint: 'Pick a table' },
  { id: 'takeaway', label: 'Takeaway', hint: 'Name on the bag' },
  { id: 'delivery', label: 'Delivery', hint: 'Address and phone' },
];

const METHODS: { id: Method; label: string }[] = [
  { id: 'cash', label: 'Cash' },
  { id: 'card', label: 'Card' },
  { id: 'mobile_money', label: 'Mobile Money' },
  { id: 'wallet', label: 'Wallet' },
];

type PartMethod = Method | 'gift_card' | 'loyalty';

const SET_MEALS = 'Set meals';

const OPEN_STATUSES = new Set(['open', 'sent', 'preparing', 'ready']);

const STATUS_WORDS: Record<string, string> = {
  open: 'Not sent',
  sent: 'In the kitchen',
  preparing: 'Cooking',
  ready: 'Ready',
};

const TABLE_WORDS: Record<string, string> = {
  available: 'Free',
  occupied: 'Seated',
  reserved: 'Reserved',
  held: 'Held',
};

function money(value: unknown) {
  return formatMoney(Number(value || 0));
}

function detail(err: unknown): string {
  const raw = (err as any)?.message || String(err || '');
  return raw || 'Something went wrong. Try again.';
}

/** Extras are charged once per line, the way the restaurant bill adds them. */
function lineAmount(line: DraftLine) {
  return line.quantity * line.price + line.modifier_total;
}

function isMenuItem(row: Row, recipeMenu: Set<string>, recipeIngredient: Set<string>) {
  if (row.is_active === false) return false;
  const station = String(row.prep_station || '');
  if (recipeIngredient.has(row.id) && !recipeMenu.has(row.id)) return false;
  return recipeMenu.has(row.id) || station === 'kitchen' || station === 'bar';
}

/** Kitchen or Bar for one dish on the ticket. */
function StationSwitch({ name, value, disabled, onPick }: { name: string; value: Station; disabled?: boolean; onPick: (next: Station) => void }) {
  return (
    <span className="rtill-station" role="group" aria-label={`Send ${name} to`}>
      {(['kitchen', 'bar'] as Station[]).map((station) => (
        <button
          key={station}
          type="button"
          className={value === station ? `on is-${station}` : ''}
          aria-pressed={value === station}
          aria-label={`${name} to the ${station}`}
          disabled={disabled}
          onClick={() => (value === station ? undefined : onPick(station))}
        >
          {station === 'bar' ? 'Bar' : 'Kitchen'}
        </button>
      ))}
    </span>
  );
}

export default function RestaurantTillPage() {
  return (
    <PosLockGate surface="restaurant">
      <RestaurantTill />
    </PosLockGate>
  );
}

function RestaurantTill() {
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [busy, setBusy] = useState(false);

  const [menu, setMenu] = useState<Row[]>([]);
  const [combos, setCombos] = useState<Row[]>([]);
  const [soldOut, setSoldOut] = useState<Set<string>>(new Set());
  const [groups, setGroups] = useState<Row[]>([]);
  const [tables, setTables] = useState<Row[]>([]);
  const [orders, setOrders] = useState<Row[]>([]);
  const [stores, setStores] = useState<Row[]>([]);
  const [storeId, setStoreId] = useState('');

  const [mode, setMode] = useState<Mode>('dine_in');
  const [tableId, setTableId] = useState('');
  const [guest, setGuest] = useState('');
  const [phone, setPhone] = useState('');
  const [address, setAddress] = useState('');
  const [category, setCategory] = useState('');
  const [search, setSearch] = useState('');
  const [draft, setDraft] = useState<DraftLine[]>([]);
  const [current, setCurrent] = useState<Row | null>(null);

  const [tablePicker, setTablePicker] = useState(false);
  const [billsOpen, setBillsOpen] = useState(false);
  const [editing, setEditing] = useState<DraftLine | null>(null);
  const [paying, setPaying] = useState<Row | null>(null);
  const [method, setMethod] = useState<Method>('cash');
  const [tendered, setTendered] = useState('');
  // Paid more than one way: each part is a method and an amount (and a MoMo prompt reference).
  const [parts, setParts] = useState<{ method: PartMethod; amount: string; reference?: string }[] | null>(null);
  // The guest on the bill (found or made by phone): earns points on this bill and can spend them.
  const [loyaltyGuest, setLoyaltyGuest] = useState<{ name: string; phone: string; loyalty_points: number } | null>(null);
  const [guestPhone, setGuestPhone] = useState('');
  const [guestName, setGuestName] = useState('');
  const [momoRef, setMomoRef] = useState('');
  const [splitPick, setSplitPick] = useState<Set<string> | null>(null);
  // Tip on top of the bill: held for staff, never sales. Online only.
  const [tip, setTip] = useState('');
  const [done, setDone] = useState<{
    number: string;
    total: number;
    change: number;
    method: Method;
    offline?: boolean;
    dishes?: string[];
  } | null>(null);
  const [offline, setOffline] = useState(false);
  const [queue, setQueue] = useState<OfflineSale[]>([]);
  const [prices, setPrices] = useState<PriceSheet | null>(null);
  const [syncing, setSyncing] = useState(false);
  const syncLock = useRef(false);
  const [shift, setShift] = useState<Row | null>(null);
  const [shiftOpen, setShiftOpen] = useState(false);
  const [payAfterShift, setPayAfterShift] = useState(false);
  const deepLinked = useRef(false);

  const load = useCallback(async () => {
    setError('');
    try {
      const [productRes, recipeRes, soldRes, groupRes, tableRes, orderRes, storeRes, shiftRes] = await Promise.all([
        api('/products?is_active=true'),
        api('/restaurant/recipes').catch(() => ({ data: [] })),
        api('/restaurant/sold-out').catch(() => ({ data: { items: [] } })),
        api('/restaurant/modifiers').catch(() => ({ data: [] })),
        api('/restaurant/tables'),
        api('/restaurant/orders'),
        api('/stores?is_active=true').catch(() => ({ data: [] })),
        api('/restaurant/till/shift').catch(() => ({ data: null })),
      ]);
      const recipes: Row[] = recipeRes?.data || [];
      const recipeMenu = new Set(recipes.map((r) => r.product_id));
      const recipeIngredient = new Set(recipes.flatMap((r) => (r.lines || []).map((l: Row) => l.ingredient_id)));
      const products: Row[] = productRes?.data || [];
      setMenu(products.filter((row) => isMenuItem(row, recipeMenu, recipeIngredient)));
      setSoldOut(new Set(((soldRes?.data?.items as Row[]) || []).map((r) => r.id)));
      setGroups(groupRes?.data || []);
      setTables((tableRes?.data || []).filter((t: Row) => t.is_active !== false));
      setOrders(orderRes?.data || []);
      const storeRows: Row[] = storeRes?.data || [];
      setStores(storeRows);
      setStoreId((prev) => prev || shiftRes?.data?.store_id || storeRows[0]?.id || '');
      setShift(shiftRes?.data || null);
      setOffline(false);
      const comboRes = await api('/restaurant/combos').catch(() => null);
      setCombos(((comboRes?.data?.combos as Row[]) || []).filter((c) => c.active !== false));
      const priceRes = await api('/restaurant/till/offline/prices').catch(() => null);
      const sheet = (priceRes?.data as PriceSheet) || null;
      setPrices(sheet);
      // Keep what the till needs to sell with no connection.
      saveTillCache({
        menu: products.filter((row) => isMenuItem(row, recipeMenu, recipeIngredient)),
        sold_out: ((soldRes?.data?.items as Row[]) || []).map((r) => r.id),
        groups: groupRes?.data || [],
        tables: (tableRes?.data || []).filter((t: Row) => t.is_active !== false),
        stores: storeRows,
        shift: shiftRes?.data || null,
        prices: sheet,
      });
    } catch (err) {
      const cache = isLinkDown(err) ? readTillCache() : null;
      if (cache) {
        setMenu((cache.menu as Row[]) || []);
        setCombos([]); // set meals need the server
        setSoldOut(new Set(cache.sold_out || []));
        setGroups((cache.groups as Row[]) || []);
        setTables((cache.tables as Row[]) || []);
        setOrders([]);
        const storeRows = (cache.stores as Row[]) || [];
        setStores(storeRows);
        const cachedShift = (cache.shift as Row) || null;
        setStoreId((prev) => prev || cachedShift?.store_id || storeRows[0]?.id || '');
        setShift(cachedShift);
        setPrices(cache.prices || null);
        setOffline(true);
      } else {
        setError(detail(err));
      }
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  /** Send sales kept on this till. Each one books once on the server. */
  const syncNow = useCallback(async () => {
    if (syncLock.current) return;
    const waiting = pendingSales(readQueue());
    setQueue(readQueue());
    if (!waiting.length) return;
    syncLock.current = true;
    setSyncing(true);
    try {
      const res = await api('/restaurant/till/offline/sync', {
        method: 'POST',
        body: JSON.stringify(syncBody(waiting, tillDeviceId())),
      });
      const results: SyncResult[] = res?.data?.results || [];
      const next = applySyncResults(readQueue(), results);
      writeQueue(next);
      setQueue(next);
      const booked = results.filter((r) => r.status === 'booked' || r.status === 'already_booked').length;
      const refused = results.filter((r) => r.status === 'refused').length;
      const differ = results.filter((r) => r.status === 'booked' && Number(r.difference || 0) !== 0).length;
      setOffline(false);
      setNotice(
        [
          booked ? `${booked} offline sale(s) booked.` : '',
          differ ? `${differ} booked at a different total than charged; a manager should check them.` : '',
          refused ? `${refused} refused: see the list at the top.` : '',
        ]
          .filter(Boolean)
          .join(' '),
      );
      await load();
    } catch (err) {
      if (isLinkDown(err)) setOffline(true);
      // A locked till sends them after the next unlock; no need to shout every minute.
      else if ((err as { status?: number })?.status !== 423) setError(detail(err));
    } finally {
      syncLock.current = false;
      setSyncing(false);
    }
  }, [load]);

  useEffect(() => {
    setQueue(readQueue());
    const goneOnline = () => void syncNow();
    const goneOffline = () => setOffline(true);
    window.addEventListener('online', goneOnline);
    window.addEventListener('offline', goneOffline);
    const timer = window.setInterval(() => {
      if (pendingSales(readQueue()).length && navigator.onLine !== false) void syncNow();
    }, 60_000);
    return () => {
      window.removeEventListener('online', goneOnline);
      window.removeEventListener('offline', goneOffline);
      window.clearInterval(timer);
    };
  }, [syncNow]);

  useEffect(() => {
    if (!loading && !offline && pendingSales(readQueue()).length) void syncNow();
  }, [loading, offline, syncNow]);

  function removeRefused(ref: string) {
    if (!window.confirm('Remove this refused sale from the till? Write it down first: the money was taken.')) return;
    const next = readQueue().filter((row) => row.offline_ref !== ref);
    writeQueue(next);
    setQueue(next);
  }

  // The Orders and Bills screens open a bill here with ?order=<id> (and &pay=1 to take payment).
  useEffect(() => {
    if (loading || deepLinked.current || typeof window === 'undefined') return;
    deepLinked.current = true;
    const params = new URLSearchParams(window.location.search);
    const id = params.get('order');
    if (!id) return;
    const order = orders.find((o) => o.id === id && OPEN_STATUSES.has(String(o.status)));
    if (!order) {
      setError('That bill is already paid or closed.');
      return;
    }
    openBill(order);
    if (params.get('pay') === '1') void startPayment(Boolean(shift), order);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [loading, orders]);

  const categories = useMemo(() => {
    const names = new Set<string>();
    for (const row of menu) names.add(String(row.category || 'Menu'));
    return Array.from(names).sort((a, b) => a.localeCompare(b));
  }, [menu]);

  const shownMenu = useMemo(() => {
    const q = search.trim().toLowerCase();
    return menu.filter((row) => {
      if (category && String(row.category || 'Menu') !== category) return false;
      if (q && !String(row.name || '').toLowerCase().includes(q)) return false;
      return true;
    });
  }, [menu, category, search]);

  const shownCombos = useMemo(() => {
    if (offline || (category && category !== SET_MEALS)) return [];
    const q = search.trim().toLowerCase();
    return combos.filter((c) => !q || String(c.name || '').toLowerCase().includes(q));
  }, [combos, category, search, offline]);

  const openBills = useMemo(() => orders.filter((o) => OPEN_STATUSES.has(String(o.status))), [orders]);
  const storeTables = useMemo(
    () => tables.filter((t) => !storeId || !t.store_id || t.store_id === storeId),
    [tables, storeId],
  );
  const table = tables.find((t) => t.id === tableId) || null;

  const draftTotal = draft.reduce((sum, line) => sum + lineAmount(line), 0);

  const [ticketOwner, setTicketOwner] = useState<{ id: string; name: string; tenantId: string } | null>(null);
  useEffect(() => {
    let live = true;
    void getMe()
      .then((res) => {
        const me = res?.data;
        if (live && me?.id && me?.tenant_id) {
          setTicketOwner({ id: String(me.id), name: String(me.full_name || me.email || 'Cashier'), tenantId: String(me.tenant_id) });
        }
      })
      .catch(() => undefined);
    return () => {
      live = false;
    };
  }, []);
  const ticketData = useMemo(() => ({ draft, mode, tableId, guest, phone, address }), [draft, mode, tableId, guest, phone, address]);
  const { handover } = useTillSale({
    surface: 'restaurant',
    owner: ticketOwner,
    itemCount: draft.length,
    total: draftTotal,
    data: ticketData,
    restore: (saved) => {
      setDraft(saved.draft || []);
      setMode(saved.mode || 'dine_in');
      setTableId(saved.tableId || '');
      setGuest(saved.guest || '');
      setPhone(saved.phone || '');
      setAddress(saved.address || '');
    },
  });
  const sentTotal = Number(current?.total_amount || 0);
  const shopName = stores.find((s) => s.id === storeId)?.name as string | undefined;
  const guestLines = [
    ...((current?.items || []) as Row[]).map((i) => ({
      name: String(i.name),
      quantity: Number(i.quantity),
      amount: money(i.line_total),
      note: (i.combo as string) || undefined,
    })),
    ...draft.map((l) => ({ name: l.name, quantity: l.quantity, amount: money(lineAmount(l)), note: l.modifier_names.join(', ') || undefined })),
  ];
  useCustomerDisplay(
    done
      ? { status: 'paid', shop: shopName, total: money(done.total), change: done.change ? money(done.change) : undefined }
      : guestLines.length
        ? {
            status: 'sale',
            shop: shopName,
            // The bill being paid includes tax and service; before that the screen shows the dishes' total.
            total: money(paying ? paying.total_amount : sentTotal + draftTotal),
            lines: guestLines,
          }
        : { status: 'idle', shop: shopName },
  );

  function resetTicket(nextMode: Mode = mode) {
    setDraft([]);
    setCurrent(null);
    setTableId('');
    setGuest('');
    setPhone('');
    setAddress('');
    setMode(nextMode);
    setError('');
  }

  function chooseMode(next: Mode) {
    if (current) return;
    setMode(next);
    if (next === 'dine_in' && !tableId) setTablePicker(true);
    if (next !== 'dine_in') setTableId('');
  }

  function addItem(row: Row) {
    if (soldOut.has(row.id)) return;
    if (mode === 'dine_in' && !tableId && !current) {
      setTablePicker(true);
    }
    setDraft((lines) => {
      const same = lines.find(
        (l) => l.product_id === row.id && l.modifier_ids.length === 0 && !l.note,
      );
      // For a set meal ``row`` carries the set price and the flag the ticket needs.
      if (same) return lines.map((l) => (l === same ? { ...l, quantity: l.quantity + 1 } : l));
      return [
        ...lines,
        {
          key: `${row.id}-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`,
          product_id: row.id,
          name: row.name,
          price: Number(row.selling_price || 0),
          quantity: 1,
          modifier_ids: [],
          modifier_names: [],
          modifier_total: 0,
          note: '',
          combo: Boolean(row.combo),
          station: row.prep_station === 'bar' ? 'bar' : 'kitchen',
        },
      ];
    });
  }

  function bump(key: string, by: number) {
    setDraft((lines) =>
      lines
        .map((l) => (l.key === key ? { ...l, quantity: l.quantity + by } : l))
        .filter((l) => l.quantity > 0),
    );
  }

  function saveEdit(line: DraftLine) {
    setDraft((lines) => lines.map((l) => (l.key === line.key ? line : l)));
    setEditing(null);
  }

  function linesBody() {
    return draft.map((l) => ({
      product_id: l.product_id,
      quantity: l.quantity,
      modifier_ids: l.modifier_ids,
      ...(l.note.trim() ? { note: l.note.trim() } : {}),
      ...(l.station && !l.combo ? { station: l.station } : {}),
    }));
  }

  function headerProblem(): string | null {
    if (mode === 'dine_in' && !tableId) return 'Pick a table for this order.';
    if (mode === 'delivery' && !address.trim()) return 'Add the delivery address.';
    return null;
  }

  /** Create the order, or add the new dishes to the open one. Returns the saved order. */
  async function saveOrder(paymentMethod?: Method, errorDialog?: 'sells-offline'): Promise<Row | null> {
    if (!current) {
      const problem = headerProblem();
      if (problem) {
        setError(problem);
        if (mode === 'dine_in') setTablePicker(true);
        return null;
      }
      if (!draft.length) {
        setError('Tap a dish to start the order.');
        return null;
      }
      const res = await api('/restaurant/orders', {
        method: 'POST',
        errorDialog,
        body: JSON.stringify({
          service_mode: mode,
          payment_method: paymentMethod || 'cash',
          store_id: storeId || null,
          table_id: mode === 'dine_in' ? tableId : null,
          customer_name: guest.trim() || null,
          phone: phone.trim() || null,
          delivery_address: mode === 'delivery' ? address.trim() : null,
          lines: linesBody(),
        }),
      });
      return res?.data || null;
    }
    if (!draft.length && !paymentMethod) return current;
    const res = await api(`/restaurant/orders/${current.id}`, {
      method: 'PATCH',
      body: JSON.stringify({
        lines: linesBody(),
        ...(paymentMethod ? { payment_method: paymentMethod } : {}),
      }),
    });
    return res?.data || current;
  }

  /** Change a dish that is already on the saved order (one more, one less, or remove). */
  async function changeSaved(item: Row, by: number) {
    if (!current || busy) return;
    // A set meal comes off the bill whole; its dishes are not changed one at a time.
    if (item.combo_group && (by > 0 || !window.confirm(`Remove the whole ${item.combo} set from this order?`))) return;
    const next = item.combo_group ? 0 : Number(item.quantity) + by;
    setBusy(true);
    setError('');
    try {
      const onlyLine = (current.items || []).every((other: Row) =>
        item.combo_group ? other.combo_group === item.combo_group : other.id === item.id,
      );
      if (next <= 0 && onlyLine) {
        if (draft.length) {
          // Move the new dishes onto the order first, then the old one can go.
          await saveOrder();
          setDraft([]);
        } else {
          if (!window.confirm('Remove the last dish and cancel this order?')) return;
          await api(`/restaurant/orders/${current.id}/cancel`, { method: 'POST' });
          resetTicket(mode);
          await load();
          return;
        }
      }
      await api(`/restaurant/orders/${current.id}`, {
        method: 'PATCH',
        body: JSON.stringify(
          next > 0
            ? { line_quantities: [{ line_id: item.id, quantity: next }] }
            : { remove_line_ids: [item.id] },
        ),
      });
      const fresh = await refreshOrder(current.id);
      if (fresh) setCurrent(fresh);
    } catch (err) {
      setError(detail(err));
    } finally {
      setBusy(false);
    }
  }

  /** Move a saved dish to the other screen before the order is sent. */
  async function moveSaved(item: Row, station: Station) {
    if (!current || busy) return;
    setBusy(true);
    setError('');
    try {
      await api(`/restaurant/orders/${current.id}`, {
        method: 'PATCH',
        body: JSON.stringify({ line_stations: [{ line_id: item.id, station }] }),
      });
      const fresh = await refreshOrder(current.id);
      if (fresh) setCurrent(fresh);
    } catch (err) {
      setError(detail(err));
    } finally {
      setBusy(false);
    }
  }

  async function refreshOrder(id: string): Promise<Row | null> {
    const res = await api('/restaurant/orders');
    const rows: Row[] = res?.data || [];
    setOrders(rows);
    return rows.find((o) => o.id === id) || null;
  }

  async function sendToKitchen() {
    if (offline) {
      setError('No connection: the kitchen screen cannot get this order. Take payment now and tell the kitchen; the order goes to the server when the till reconnects.');
      return;
    }
    setBusy(true);
    setError('');
    setNotice('');
    try {
      const saved = await saveOrder();
      if (!saved) return;
      const sent = await api(`/restaurant/orders/${saved.id}/send`, { method: 'POST' });
      setNotice(`Order ${saved.order_number} sent to ${sentWhere(sent?.data?.stations)}`);
      resetTicket(mode);
      await load();
    } catch (err) {
      setError(detail(err));
    } finally {
      setBusy(false);
    }
  }

  /** Save what is on the ticket, then open the payment sheet. Money goes into a drawer, so a shift must be open. */
  function startOfflinePayment() {
    if (current) {
      setError('This bill is kept on the server. Take its payment when the till reconnects, or start a new sale.');
      return;
    }
    if (!shift || shift.status !== 'open') {
      setError('No open shift on this till. A shift can only be opened online, so offline selling needs a shift opened before the connection dropped.');
      return;
    }
    const problem = headerProblem();
    if (problem) {
      setError(problem);
      return;
    }
    if (!draft.length) {
      setError('Tap a dish to start the order.');
      return;
    }
    if (draft.some((l) => l.combo)) {
      setError('Set meals need a connection. Remove the set, or ring its dishes one by one.');
      return;
    }
    const lines = draft.map((l) => ({ product_id: l.product_id, amount: lineAmount(l) }));
    const bill = offlineBill(lines, prices);
    const ref = newOfflineRef();
    setError('');
    setMethod('cash');
    setTendered('');
    setTip('');
    setPaying({
      offline: true,
      offline_ref: ref,
      order_number: offlineLabel(ref),
      subtotal: bill.subtotal,
      service_amount: bill.service,
      tax_amount: bill.tax,
      total_amount: bill.total,
    });
  }

  async function startPayment(shiftReady = Boolean(shift), bill: Row | null = null) {
    if (offline && !bill) {
      startOfflinePayment();
      return;
    }
    if (!shiftReady) {
      setPayAfterShift(true);
      setShiftOpen(true);
      return;
    }
    if (bill) {
      setMethod('cash');
      setTendered('');
      setTip('');
      setPaying(bill);
      return;
    }
    setBusy(true);
    setError('');
    try {
      const saved = await saveOrder(undefined, 'sells-offline');
      if (!saved) return;
      const fresh = (await refreshOrder(saved.id)) || saved;
      setCurrent(fresh);
      setDraft([]);
      setMethod('cash');
      setTendered('');
      setTip('');
      setPaying(fresh);
    } catch (err) {
      if (isLinkDown(err)) {
        setOffline(true);
        setError('The connection dropped. Tap Pay again to sell offline on this till.');
      } else {
        setError(detail(err));
      }
    } finally {
      setBusy(false);
    }
  }

  useEffect(() => {
    setParts(null);
    setMomoRef('');
    setSplitPick(null);
    setLoyaltyGuest(null);
    setGuestPhone('');
    setGuestName('');
    if (paying?.id && !paying.offline && paying.party_id) {
      api(`/restaurant/orders/${paying.id}/guest`)
        .then((res) => setLoyaltyGuest(res?.data || null))
        .catch(() => undefined);
    }
  }, [paying?.id, paying?.offline_ref]);

  async function addGuest() {
    if (!paying || paying.offline) return;
    setError('');
    try {
      const res = await api(`/restaurant/orders/${paying.id}/guest`, {
        method: 'POST',
        body: JSON.stringify({ phone: guestPhone.replace(/[\s-]/g, ''), ...(guestName.trim() ? { name: guestName.trim() } : {}) }),
      });
      setLoyaltyGuest(res?.data || null);
      setPaying({ ...paying, party_id: res?.data?.party_id || paying.party_id });
    } catch (err) {
      setError(detail(err));
    }
  }

  const partsTotal = (parts || []).reduce((sum, p) => sum + (Number(p.amount) || 0), 0);

  async function splitBill() {
    if (!paying || !splitPick || splitPick.size === 0) return;
    setBusy(true);
    setError('');
    try {
      const res = await api(`/restaurant/orders/${paying.id}/split`, {
        method: 'POST',
        body: JSON.stringify({ line_ids: Array.from(splitPick) }),
      });
      const first = (await refreshOrder(paying.id)) || res?.data?.order;
      setNotice(`Bill split. ${res?.data?.new_order?.order_number || 'The new bill'} waits on the same table for its own payment.`);
      setSplitPick(null);
      setPaying(first || null);
      await load();
    } catch (err) {
      setError(detail(err));
    } finally {
      setBusy(false);
    }
  }

  async function takePayment() {
    if (!paying) return;
    if (parts && !paying.offline) {
      const total = Number(paying.total_amount || 0);
      if (Math.abs(partsTotal - total) > 0.009) {
        setError(`The parts add up to ${money(partsTotal)} but the bill is ${money(total)}.`);
        return;
      }
      const tipAmount = Math.max(0, Math.round(Number(tip || 0) * 100) / 100);
      setBusy(true);
      setError('');
      try {
        await api(`/restaurant/orders/${paying.id}/complete`, {
          method: 'POST',
          body: JSON.stringify({
            ...(tipAmount ? { tip: tipAmount } : {}),
            payments: parts.map((p) => ({ method: p.method, amount: Number(p.amount), ...(p.reference ? { reference: p.reference } : {}) })),
          }),
        });
        printPaymentReceipt('restaurant_order', paying.id);
        void api('/restaurant/till/shift')
          .then((res) => setShift(res?.data || null))
          .catch(() => undefined);
        setDone({ number: paying.order_number, total, change: 0, method: (parts.find((x) => x.method !== 'gift_card' && x.method !== 'loyalty')?.method || 'cash') as Method });
        setPaying(null);
        setNotice('');
        resetTicket(mode);
        await load();
      } catch (err) {
        setError(detail(err));
      } finally {
        setBusy(false);
      }
      return;
    }
    const tipAmount = paying.offline ? 0 : Math.max(0, Math.round(Number(tip || 0) * 100) / 100);
    const total = Number(paying.total_amount || 0);
    const cash = Number(tendered || 0);
    if (method === 'cash' && tendered && cash < total + tipAmount) {
      setError(tipAmount ? 'Cash received is less than the bill and the tip.' : 'Cash received is less than the bill.');
      return;
    }
    if (paying.offline) {
      if (!(OFFLINE_METHODS as string[]).includes(method)) {
        setError('Wallet needs a connection. Take cash, card or Mobile Money.');
        return;
      }
      const sale: OfflineSale = {
        offline_ref: String(paying.offline_ref),
        created_at: new Date().toISOString(),
        service_mode: mode,
        payment_method: method as OfflineSale['payment_method'],
        store_id: storeId || null,
        table_id: mode === 'dine_in' ? tableId || null : null,
        shift_id: shift?.id || null,
        customer_name: guest.trim() || null,
        delivery_address: mode === 'delivery' ? address.trim() || null : null,
        charged_total: total,
        lines: draft.map((l) => ({
          product_id: l.product_id,
          quantity: l.quantity,
          modifier_ids: l.modifier_ids,
          ...(l.note.trim() ? { note: l.note.trim() } : {}),
          name: l.name,
          amount: lineAmount(l),
        })),
      };
      setQueue(enqueueSale(sale));
      requestReceiptPrint({
        kind: 'offline',
        ref: sale.offline_ref,
        receipt: {
          reference: String(paying.order_number),
          created_at: sale.created_at,
          items: sale.lines.map((l) => ({ name: l.name || 'Item', quantity: l.quantity, line_total: Number(l.amount || 0) })),
          total,
          payments: [{ payment_method: method, amount: total }],
          cash_tendered: method === 'cash' && cash > 0 ? cash : null,
          change_due: method === 'cash' && cash > 0 ? Math.max(0, cash - total) : null,
        },
      });
      setDone({
        number: String(paying.order_number),
        total,
        change: method === 'cash' && tendered ? Math.max(0, cash - total) : 0,
        method,
        offline: true,
        dishes: draft.map((l) => `${l.quantity} × ${l.name}${l.note.trim() ? ` (${l.note.trim()})` : ''}`),
      });
      setPaying(null);
      setError('');
      resetTicket(mode);
      return;
    }
    setBusy(true);
    setError('');
    try {
      await api(`/restaurant/orders/${paying.id}`, {
        method: 'PATCH',
        body: JSON.stringify({ payment_method: method }),
      });
      await api(`/restaurant/orders/${paying.id}/complete`, {
        method: 'POST',
        body: JSON.stringify({
          ...(tipAmount ? { tip: tipAmount } : {}),
          ...(method === 'mobile_money' && momoRef ? { payments: [{ method, amount: total, reference: momoRef }] } : {}),
        }),
      });
      printPaymentReceipt('restaurant_order', paying.id, {
        cashTendered: method === 'cash' && cash > 0 ? cash : null,
      });
      void api('/restaurant/till/shift')
        .then((res) => setShift(res?.data || null))
        .catch(() => undefined);
      setDone({
        number: paying.order_number,
        total,
        change: method === 'cash' && tendered ? Math.max(0, cash - total - tipAmount) : 0,
        method,
      });
      setPaying(null);
      setNotice('');
      resetTicket(mode);
      await load();
    } catch (err) {
      setError(detail(err));
    } finally {
      setBusy(false);
    }
  }

  function shiftChanged(next: Row | null) {
    setShift(next);
    if (next && next.status === 'open' && payAfterShift) {
      setPayAfterShift(false);
      setShiftOpen(false);
      void startPayment(true);
    }
  }

  function openBill(order: Row) {
    setCurrent(order);
    setDraft([]);
    setMode((order.service_mode as Mode) || 'dine_in');
    setTableId(order.table_id || '');
    setGuest(order.customer_name || '');
    setBillsOpen(false);
    setError('');
  }

  function quickCash(total: number): number[] {
    const out = new Set<number>([Math.ceil(total)]);
    for (const step of [5, 10, 20, 50, 100]) {
      const v = Math.ceil(total / step) * step;
      if (v > total) out.add(v);
    }
    return Array.from(out).sort((a, b) => a - b).slice(0, 4);
  }

  const ticketTitle = current
    ? `Order ${current.order_number}`
    : mode === 'dine_in'
      ? table
        ? `Table ${table.name || table.code}`
        : 'New dine-in order'
      : mode === 'takeaway'
        ? 'New takeaway'
        : 'New delivery';

  if (loading) {
    return (
      <div className="rtill rtill-loading" aria-busy="true">
        Loading the menu…
      </div>
    );
  }

  return (
    <div className="rtill">
      {handover}
      {offline || queue.length ? (
        <div className={`rtill-offline${offline ? ' is-off' : ''}`} role="status" aria-label="Offline selling">
          <strong>{offline ? 'No connection: selling on this till' : 'Connection back'}</strong>
          <span>
            {pendingSales(queue).length
              ? `${pendingSales(queue).length} sale(s) kept on this till, not yet booked.`
              : offline
                ? 'New paid sales are kept on this till and booked when the connection returns.'
                : 'Every offline sale is booked.'}
          </span>
          {pendingSales(queue).length && !offline ? (
            <button type="button" aria-label="Send offline sales now" disabled={syncing} onClick={() => void syncNow()}>
              {syncing ? 'Sending…' : 'Send now'}
            </button>
          ) : null}
          {queue.filter((row) => row.refused_reason).map((row) => (
            <div key={row.offline_ref} className="rtill-offline-refused">
              <span>
                {offlineLabel(row.offline_ref)} · {money(row.charged_total)} · {new Date(row.created_at).toLocaleString()}:{' '}
                {row.refused_reason}
              </span>
              <button type="button" aria-label={`Remove refused sale ${offlineLabel(row.offline_ref)}`} onClick={() => removeRefused(row.offline_ref)}>
                Remove
              </button>
            </div>
          ))}
        </div>
      ) : null}
      <header className="rtill-top">
        <div className="rtill-brand">
          <span className="rtill-mark" aria-hidden>
            ●
          </span>
          <h1>Restaurant till</h1>
        </div>
        <div className="rtill-modes" role="tablist" aria-label="Service">
          {MODES.map((m) => (
            <button
              key={m.id}
              type="button"
              role="tab"
              aria-selected={mode === m.id}
              aria-label={`${m.label} order`}
              className={mode === m.id ? 'on' : ''}
              disabled={Boolean(current) && mode !== m.id}
              onClick={() => chooseMode(m.id)}
            >
              <strong>{m.label}</strong>
              <small>{m.hint}</small>
            </button>
          ))}
        </div>
        <div className="rtill-top-right">
          <PosLockButton className="rtill-shift-btn" />
          <button type="button" className="rtill-shift-btn" aria-label="Open customer screen" onClick={openCustomerDisplay}>
            Customer screen
          </button>
          {stores.length > 1 ? (
            <select
              aria-label="Restaurant branch"
              value={storeId}
              onChange={(e) => setStoreId(e.target.value)}
              disabled={Boolean(current)}
            >
              {stores.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.name}
                </option>
              ))}
            </select>
          ) : null}
          <button
            type="button"
            className={`rtill-shift-btn${shift ? ' on' : ' off'}`}
            aria-label={shift ? 'Till shift and cash drawer' : 'Open till shift'}
            onClick={() => setShiftOpen(true)}
          >
            <span className="rtill-shift-dot" aria-hidden />
            <span>
              {shift ? 'Shift open' : 'Open shift'}
              <small>{shift ? `Drawer ${money(shift.expected_cash)}` : 'Count the float'}</small>
            </span>
          </button>
          <button
            type="button"
            className="rtill-bills-btn"
            aria-label="Open bills"
            onClick={() => setBillsOpen(true)}
          >
            Open bills <span className="rtill-count">{openBills.length}</span>
          </button>
        </div>
      </header>

      {notice ? (
        <div className="rtill-notice" role="status" onClick={() => setNotice('')}>
          {notice}
        </div>
      ) : null}

      <div className="rtill-body">
        <nav className="rtill-cats" aria-label="Menu sections">
          <button type="button" className={!category ? 'on' : ''} onClick={() => setCategory('')}>
            Everything
          </button>
          {combos.length && !offline ? (
            <button
              type="button"
              className={category === SET_MEALS ? 'on' : ''}
              aria-label={`Show ${SET_MEALS}`}
              onClick={() => setCategory(SET_MEALS)}
            >
              {SET_MEALS}
            </button>
          ) : null}
          {categories.map((name) => (
            <button
              key={name}
              type="button"
              className={category === name ? 'on' : ''}
              aria-label={`Show ${name}`}
              onClick={() => setCategory(name)}
            >
              {name}
            </button>
          ))}
        </nav>

        <section className="rtill-menu" aria-label="Menu">
          <input
            className="rtill-search"
            type="search"
            placeholder="Find a dish"
            aria-label="Find a dish"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
          {shownMenu.length === 0 && shownCombos.length === 0 ? (
            <div className="rtill-empty">
              {menu.length === 0 ? (
                <>
                  No dishes on the menu yet. Add menu items under <Link href="/restaurant?tab=recipes">Recipes</Link>.
                </>
              ) : (
                'No dish matches.'
              )}
            </div>
          ) : (
            <div className="rtill-grid">
              {shownCombos.map((c) => {
                const out = !c.available;
                const inTicket = draft.filter((l) => l.product_id === c.id).reduce((n, l) => n + l.quantity, 0);
                const holds = (c.items || []).map((i: Row) => `${i.quantity > 1 ? `${i.quantity} × ` : ''}${i.name}`).join(' + ');
                return (
                  <button
                    key={c.id}
                    type="button"
                    className={`rtill-dish rtill-set${out ? ' out' : ''}`}
                    aria-label={out ? `${c.name}, sold out` : `Add set meal ${c.name}`}
                    disabled={out}
                    onClick={() => addItem({ id: c.id, name: c.name, selling_price: c.price, combo: true })}
                  >
                    <span className="rtill-dish-name">{c.name}</span>
                    <span className="rtill-set-holds">{holds}</span>
                    <span className="rtill-dish-price">{out ? 'Sold out' : money(c.price)}</span>
                    {inTicket > 0 ? <span className="rtill-dish-qty">{inTicket}</span> : null}
                  </button>
                );
              })}
              {(category === SET_MEALS ? [] : shownMenu).map((row) => {
                const out = soldOut.has(row.id);
                const inTicket = draft.filter((l) => l.product_id === row.id).reduce((n, l) => n + l.quantity, 0);
                return (
                  <button
                    key={row.id}
                    type="button"
                    className={`rtill-dish${out ? ' out' : ''}`}
                    aria-label={out ? `${row.name}, sold out` : `Add ${row.name}`}
                    disabled={out}
                    onClick={() => addItem(row)}
                  >
                    {row.has_image && row.image_url ? (
                      <DishPhoto productId={row.id} version={String(row.image_url)} />
                    ) : (
                      <span className="rtill-dish-initial" aria-hidden>
                        {String(row.name || '?').slice(0, 1)}
                      </span>
                    )}
                    <span className="rtill-dish-name">{row.name}</span>
                    <span className="rtill-dish-price">{out ? 'Sold out' : money(row.selling_price)}</span>
                    {inTicket > 0 ? <span className="rtill-dish-qty">{inTicket}</span> : null}
                  </button>
                );
              })}
            </div>
          )}
        </section>

        <aside className="rtill-ticket" id="rtill-ticket" aria-label="Order ticket">
          <div className="rtill-ticket-head">
            <div>
              <h2>{ticketTitle}</h2>
              {current ? <small>{STATUS_WORDS[current.status] || current.status}</small> : null}
            </div>
            {mode === 'dine_in' && !current ? (
              <button type="button" className="rtill-link" onClick={() => setTablePicker(true)}>
                {table ? 'Change table' : 'Pick table'}
              </button>
            ) : null}
            {current || draft.length ? (
              <button type="button" className="rtill-link" aria-label="Start a new order" onClick={() => resetTicket(mode)}>
                New
              </button>
            ) : null}
          </div>

          {!current && mode !== 'dine_in' ? (
            <div className="rtill-guest">
              <input
                aria-label="Guest name"
                placeholder="Guest name"
                value={guest}
                onChange={(e) => setGuest(e.target.value)}
              />
              <input
                aria-label="Guest phone"
                placeholder="Phone (+233…)"
                inputMode="tel"
                value={phone}
                onChange={(e) => setPhone(e.target.value.replace(/[\s-]/g, ''))}
              />
              {mode === 'delivery' ? (
                <input
                  aria-label="Delivery address"
                  placeholder="Delivery address"
                  value={address}
                  onChange={(e) => setAddress(e.target.value)}
                />
              ) : null}
            </div>
          ) : null}

          <div className="rtill-lines">
            {current
              ? (current.items || []).map((item: Row) => (
                  <div key={item.id} className="rtill-line">
                    <div className="rtill-stepper">
                      <button
                        type="button"
                        disabled={busy}
                        aria-label={item.combo ? `Remove set ${item.combo}` : `One less ${item.name}`}
                        onClick={() => void changeSaved(item, -1)}
                      >
                        {item.combo ? '×' : '−'}
                      </button>
                      <span>{Number(item.quantity)}</span>
                      {item.combo ? null : (
                        <button type="button" disabled={busy} aria-label={`One more ${item.name}`} onClick={() => void changeSaved(item, 1)}>
                          +
                        </button>
                      )}
                    </div>
                    <span className="rtill-line-name">
                      {item.name}
                      {item.combo || item.modifiers?.length || item.note ? (
                        <small>{[item.combo, ...(item.modifiers || []), item.note].filter(Boolean).join(' · ')}</small>
                      ) : null}
                    </span>
                    <span className="rtill-line-price">
                      {money(item.line_total ?? Number(item.quantity) * Number(item.unit_price))}
                    </span>
                    {current.status === 'open' ? (
                      <StationSwitch
                        name={String(item.name)}
                        value={item.station === 'bar' ? 'bar' : 'kitchen'}
                        disabled={busy}
                        onPick={(station) => void moveSaved(item, station)}
                      />
                    ) : null}
                  </div>
                ))
              : null}
            {current && draft.length ? <div className="rtill-divider">Adding</div> : null}
            {draft.map((line) => (
              <div key={line.key} className="rtill-line">
                <div className="rtill-stepper">
                  <button type="button" aria-label={`One less ${line.name}`} onClick={() => bump(line.key, -1)}>
                    −
                  </button>
                  <span>{line.quantity}</span>
                  <button type="button" aria-label={`One more ${line.name}`} onClick={() => bump(line.key, 1)}>
                    +
                  </button>
                </div>
                <button
                  type="button"
                  className="rtill-line-name rtill-line-edit"
                  aria-label={`Extras and note for ${line.name}`}
                  disabled={line.combo}
                  onClick={() => setEditing(line)}
                >
                  {line.name}
                  {line.modifier_names.length || line.note ? (
                    <small>{[...line.modifier_names, line.note].filter(Boolean).join(' · ')}</small>
                  ) : (
                    <small className="rtill-hint">{line.combo ? 'Set meal' : 'Tap for extras or a note'}</small>
                  )}
                  {!offline && !line.combo && happyPercent(prices, line.product_id) ? (
                    <small className="rtill-happy">Happy hour: {happyPercent(prices, line.product_id)}% off when sent</small>
                  ) : null}
                </button>
                <span className="rtill-line-price">{money(lineAmount(line))}</span>
                {line.combo || offline ? null : (
                  <StationSwitch
                    name={line.name}
                    value={line.station || 'kitchen'}
                    onPick={(station) => setDraft((lines) => lines.map((l) => (l.key === line.key ? { ...l, station } : l)))}
                  />
                )}
              </div>
            ))}
            {!current && !draft.length ? (
              <div className="rtill-empty-ticket">Tap a dish to start.</div>
            ) : null}
          </div>

          {error ? (
            <div className="rtill-error" role="alert">
              {error}
            </div>
          ) : null}

          <div className="rtill-foot">
            <div className="rtill-total">
              <span>{current ? 'Bill so far' : 'Dishes'}</span>
              <strong>{money(sentTotal + draftTotal)}</strong>
            </div>
            <small className="rtill-tax-note">Tax and service charge are added on the bill.</small>
            <div className="rtill-actions">
              <button
                type="button"
                className="rtill-send"
                aria-label="Send order"
                disabled={busy || (!draft.length && current?.status !== 'open')}
                onClick={() => void sendToKitchen()}
              >
                Send
              </button>
              <button
                type="button"
                className="rtill-pay"
                aria-label="Take payment"
                disabled={busy || (!current && !draft.length)}
                onClick={() => void startPayment()}
              >
                Pay
              </button>
            </div>
          </div>
        </aside>
      </div>

      {current || draft.length ? (
        <button
          type="button"
          className="rtill-jump"
          aria-label="Go to the order"
          onClick={() => document.getElementById('rtill-ticket')?.scrollIntoView({ behavior: 'smooth', block: 'start' })}
        >
          <span>
            {ticketTitle} · {draft.reduce((n, l) => n + l.quantity, 0) + (current?.items || []).length}{' '}
            {draft.reduce((n, l) => n + l.quantity, 0) + (current?.items || []).length === 1 ? 'dish' : 'dishes'}
          </span>
          <strong>{money(sentTotal + draftTotal)} →</strong>
        </button>
      ) : null}

      {tablePicker ? (
        <div className="rtill-sheet" role="dialog" ref={dialogKeys} aria-modal="true" aria-label="Pick a table">
          <div className="rtill-sheet-card wide">
            <div className="rtill-sheet-head">
              <h2>Pick a table</h2>
              <button type="button" className="rtill-link" onClick={() => setTablePicker(false)}>
                Close
              </button>
            </div>
            {storeTables.length === 0 ? (
              <p className="rtill-empty">
                No tables yet. Add them under <Link href="/restaurant?tab=tables">Tables and floor</Link>.
              </p>
            ) : (
              <div className="rtill-tables">
                {storeTables.map((t) => {
                  const bill = openBills.find((o) => o.table_id === t.id);
                  return (
                    <button
                      key={t.id}
                      type="button"
                      className={`rtill-table st-${bill ? 'occupied' : t.status}`}
                      aria-label={bill ? `Table ${t.name || t.code}, open bill ${bill.order_number}` : `Table ${t.name || t.code}`}
                      onClick={() => {
                        setTablePicker(false);
                        if (bill) {
                          openBill(bill);
                        } else {
                          setTableId(t.id);
                        }
                      }}
                    >
                      <strong>{t.name || t.code}</strong>
                      <small>
                        {bill ? `${money(bill.total_amount)} open` : `${TABLE_WORDS[t.status] || t.status} · ${t.seats || 0} seats`}
                      </small>
                    </button>
                  );
                })}
              </div>
            )}
          </div>
        </div>
      ) : null}

      {billsOpen ? (
        <div className="rtill-sheet" role="dialog" ref={dialogKeys} aria-modal="true" aria-label="Open bills">
          <div className="rtill-sheet-card wide">
            <div className="rtill-sheet-head">
              <h2>Open bills</h2>
              <button data-dialog-close type="button" className="rtill-link" onClick={() => setBillsOpen(false)}>
                Close
              </button>
            </div>
            {openBills.length === 0 ? (
              <p className="rtill-empty">No open bills.</p>
            ) : (
              <div className="rtill-bills">
                {openBills.map((o) => {
                  const t = tables.find((x) => x.id === o.table_id);
                  return (
                    <button
                      key={o.id}
                      type="button"
                      className={`rtill-bill st-${o.status}`}
                      aria-label={`Open bill ${o.order_number}`}
                      onClick={() => openBill(o)}
                    >
                      <strong>{t ? `Table ${t.name || t.code}` : o.customer_name || MODES.find((m) => m.id === o.service_mode)?.label}</strong>
                      <span>{o.order_number}</span>
                      <span className="rtill-bill-status">{STATUS_WORDS[o.status] || o.status}</span>
                      <span className="rtill-bill-total">{money(o.total_amount)}</span>
                    </button>
                  );
                })}
              </div>
            )}
          </div>
        </div>
      ) : null}

      {editing ? (
        <LineEditor
          line={editing}
          groups={groups}
          onCancel={() => setEditing(null)}
          onSave={saveEdit}
        />
      ) : null}

      {paying ? (
        <div className="rtill-sheet" role="dialog" ref={dialogKeys} aria-modal="true" aria-label="Take payment">
          <div className="rtill-sheet-card">
            <div className="rtill-sheet-head">
              <h2>Bill {paying.order_number}</h2>
              <button data-dialog-close type="button" className="rtill-link" onClick={() => setPaying(null)}>
                Change order
              </button>
            </div>
            <dl className="rtill-bill-sum">
              <div>
                <dt>Dishes</dt>
                <dd>{money(paying.subtotal)}</dd>
              </div>
              {Number(paying.discount_amount || 0) > 0 ? (
                <div>
                  <dt>{paying.discount_kind === 'percent' && Number(paying.discount_value) >= 100 ? 'Comp' : 'Discount'}{paying.discount_reason ? ` · ${paying.discount_reason}` : ''}</dt>
                  <dd>−{money(paying.discount_amount)}</dd>
                </div>
              ) : null}
              {Number(paying.service_amount || 0) > 0 ? (
                <div>
                  <dt>Service</dt>
                  <dd>{money(paying.service_amount)}</dd>
                </div>
              ) : null}
              {Number(paying.tax_amount || 0) > 0 ? (
                <div>
                  <dt>Tax</dt>
                  <dd>{money(paying.tax_amount)}</dd>
                </div>
              ) : null}
              <div className="grand">
                <dt>To pay</dt>
                <dd>{money(paying.total_amount)}</dd>
              </div>
            </dl>
            {!paying.offline && Array.isArray(paying.items) && paying.items.length > 1 ? (
              <div className="rtill-cash">
                {splitPick ? (
                  <>
                    <span>Tick the dishes for the second bill (by guest or seat)</span>
                    {paying.items.map((it: Row) => (
                      <label key={it.id} style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
                        <input
                          type="checkbox"
                          aria-label={`Move ${it.name} to the new bill`}
                          checked={splitPick.has(it.id)}
                          onChange={(e) => {
                            const next = new Set(splitPick);
                            if (e.target.checked) next.add(it.id);
                            else next.delete(it.id);
                            setSplitPick(next);
                          }}
                        />
                        <span>
                          {it.quantity} × {it.name}
                          {it.combo ? ` · ${it.combo} (moves as a set)` : ''}
                          {it.seat ? ` · seat ${it.seat}` : ''} · {money(it.line_total)}
                        </span>
                      </label>
                    ))}
                    <div className="rtill-quick">
                      <button type="button" onClick={() => setSplitPick(null)}>Cancel</button>
                      <button
                        type="button"
                        aria-label="Move ticked dishes to a new bill"
                        disabled={busy || splitPick.size === 0 || splitPick.size >= paying.items.length}
                        onClick={() => void splitBill()}
                      >
                        Make new bill
                      </button>
                    </div>
                  </>
                ) : (
                  <button type="button" className="rtill-link" aria-label="Split this bill" onClick={() => setSplitPick(new Set())}>
                    Split the bill (by dish or seat)
                  </button>
                )}
              </div>
            ) : null}
            {!paying.offline ? (
              <div className="rtill-cash" aria-label="Guest on the bill">
                {loyaltyGuest ? (
                  <p className="rtill-tax-note">
                    Guest: <strong>{loyaltyGuest.name}</strong> · {money(loyaltyGuest.loyalty_points)} points. This bill earns 1% in points.
                  </p>
                ) : (
                  <div style={{ display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap' }}>
                    <input aria-label="Guest phone for points" placeholder="Guest phone, +233…" value={guestPhone} onChange={(e) => setGuestPhone(e.target.value)} />
                    <input aria-label="Guest name for points" placeholder="Name (new guest)" value={guestName} onChange={(e) => setGuestName(e.target.value)} />
                    <button type="button" aria-label="Add guest to the bill" disabled={guestPhone.trim().length < 8} onClick={addGuest}>
                      Add guest for points
                    </button>
                  </div>
                )}
              </div>
            ) : null}
            {!paying.offline ? (
              <div className="rtill-cash">
                {parts ? (
                  <>
                    <span>Paid more than one way</span>
                    {parts.map((p, i) => (
                      <div key={i} style={{ display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap' }}>
                        <select
                          aria-label={`Part ${i + 1} method`}
                          value={p.method}
                          onChange={(e) => setParts(parts.map((x, j) => (j === i ? { ...x, method: e.target.value as PartMethod, reference: undefined } : x)))}
                        >
                          {METHODS.map((mm) => (
                            <option key={mm.id} value={mm.id}>{mm.label}</option>
                          ))}
                          <option value="gift_card">Gift card</option>
                          {loyaltyGuest ? <option value="loyalty">Points ({money(loyaltyGuest.loyalty_points)})</option> : null}
                        </select>
                        <input
                          aria-label={`Part ${i + 1} amount`}
                          inputMode="decimal"
                          value={p.amount}
                          onChange={(e) => setParts(parts.map((x, j) => (j === i ? { ...x, amount: e.target.value.replace(/[^0-9.]/g, ''), reference: x.method === 'gift_card' ? x.reference : undefined } : x)))}
                        />
                        {p.method === 'gift_card' ? (
                          <input
                            aria-label={`Part ${i + 1} gift card code`}
                            placeholder="Gift card code"
                            value={p.reference || ''}
                            onChange={(e) => setParts(parts.map((x, j) => (j === i ? { ...x, reference: e.target.value.trim().toUpperCase() } : x)))}
                          />
                        ) : null}
                        {parts.length > 2 ? (
                          <button type="button" aria-label={`Remove part ${i + 1}`} onClick={() => setParts(parts.filter((_, j) => j !== i))}>Remove</button>
                        ) : null}
                        {p.method === 'mobile_money' && Number(p.amount) > 0 && !p.reference ? (
                          <TillMomoPrompt
                            base="/restaurant/till"
                            amount={Number(p.amount)}
                            formatMoney={money}
                            onPaid={(ref) => setParts(parts.map((x, j) => (j === i ? { ...x, reference: ref } : x)))}
                          />
                        ) : null}
                      </div>
                    ))}
                    <p className="rtill-tax-note">
                      Parts add up to {money(partsTotal)} of {money(paying.total_amount)}
                      {Math.abs(partsTotal - Number(paying.total_amount || 0)) > 0.009
                        ? ` (${money(Number(paying.total_amount || 0) - partsTotal)} left)`
                        : ' ✓'}
                    </p>
                    <div className="rtill-quick">
                      {parts.length < 6 ? (
                        <button type="button" onClick={() => setParts([...parts, { method: 'cash', amount: String(Math.max(0, Math.round((Number(paying.total_amount || 0) - partsTotal) * 100) / 100)) }])}>
                          Add a part
                        </button>
                      ) : null}
                      <button type="button" onClick={() => setParts(null)}>Pay one way</button>
                    </div>
                  </>
                ) : (
                  <button
                    type="button"
                    className="rtill-link"
                    aria-label="Pay this bill more than one way"
                    onClick={() => {
                      const total = Number(paying.total_amount || 0);
                      const half = Math.round((total / 2) * 100) / 100;
                      setParts([
                        { method: 'cash', amount: String(half) },
                        { method: 'card', amount: String(Math.round((total - half) * 100) / 100) },
                      ]);
                    }}
                  >
                    Pay more than one way (split payment)
                  </button>
                )}
              </div>
            ) : null}
            {!parts ? (
            <div className="rtill-methods" role="radiogroup" aria-label="How the guest pays">
              {METHODS.filter((m) => !paying.offline || (OFFLINE_METHODS as string[]).includes(m.id)).map((m) => (
                <button
                  key={m.id}
                  type="button"
                  role="radio"
                  aria-checked={method === m.id}
                  className={method === m.id ? 'on' : ''}
                  onClick={() => setMethod(m.id)}
                >
                  {m.label}
                </button>
              ))}
            </div>
            ) : null}
            {!paying.offline ? (
              <div className="rtill-cash">
                <label>
                  <span>Tip (optional)</span>
                  <input
                    aria-label="Tip"
                    inputMode="decimal"
                    value={tip}
                    placeholder="0"
                    onChange={(e) => setTip(e.target.value.replace(/[^0-9.]/g, ''))}
                  />
                </label>
                {Number(tip || 0) > 0 ? (
                  <p className="rtill-tax-note">The tip goes to staff, not into sales. Guest pays {money(Number(paying.total_amount || 0) + Number(tip || 0))}.</p>
                ) : null}
              </div>
            ) : null}
            {parts ? null : method === 'cash' ? (
              <div className="rtill-cash">
                <label>
                  <span>Cash received</span>
                  <input
                    aria-label="Cash received"
                    inputMode="decimal"
                    value={tendered}
                    placeholder={String(Number(paying.total_amount || 0))}
                    onChange={(e) => setTendered(e.target.value.replace(/[^0-9.]/g, ''))}
                  />
                </label>
                <div className="rtill-quick">
                  {quickCash(Number(paying.total_amount || 0)).map((v) => (
                    <button key={v} type="button" aria-label={`Cash received ${v}`} onClick={() => setTendered(String(v))}>
                      {money(v)}
                    </button>
                  ))}
                </div>
                {tendered && Number(tendered) >= Number(paying.total_amount || 0) + Number(tip || 0) ? (
                  <div className="rtill-change">
                    Change <strong>{money(Number(tendered) - Number(paying.total_amount || 0) - Number(tip || 0))}</strong>
                  </div>
                ) : null}
              </div>
            ) : method === 'mobile_money' && !paying.offline ? (
              <div className="rtill-cash">
                <TillMomoPrompt
                  base="/restaurant/till"
                  amount={Number(paying.total_amount || 0)}
                  formatMoney={money}
                  onPaid={(ref) => setMomoRef(ref)}
                />
              </div>
            ) : (
              <p className="rtill-tax-note">Card and wallet are recorded here. Take card payments on the card machine.</p>
            )}
            {paying.offline ? (
              <p className="rtill-tax-note">
                Offline sale. It is kept on this till and booked at today&apos;s menu prices when the connection returns.
              </p>
            ) : null}
            {error ? (
              <div className="rtill-error" role="alert">
                {error}
              </div>
            ) : null}
            <button
              type="button"
              className="rtill-pay big"
              aria-label="Complete payment"
              disabled={busy}
              onClick={() => void takePayment()}
            >
              {busy ? 'Saving…' : `Paid ${money(Number(paying.total_amount || 0) + (paying.offline ? 0 : Number(tip || 0)))}`}
            </button>
          </div>
        </div>
      ) : null}

      {shiftOpen ? (
        <ShiftSheet
          shift={shift}
          storeId={storeId}
          explain={payAfterShift ? 'Open your shift first. The money for this bill goes into your drawer.' : ''}
          pendingOffline={pendingSales(queue).length}
          onClose={() => {
            setShiftOpen(false);
            setPayAfterShift(false);
          }}
          onChange={shiftChanged}
        />
      ) : null}

      {done ? (
        <div className="rtill-sheet" role="dialog" ref={dialogKeys} aria-modal="true" aria-label="Payment taken">
          <div className="rtill-sheet-card rtill-done">
            <div className="rtill-done-tick" aria-hidden>
              ✓
            </div>
            <h2>
              Bill {done.number} paid{done.offline ? ' (offline)' : ''}
            </h2>
            <p>
              {money(done.total)} · {METHODS.find((m) => m.id === done.method)?.label}
            </p>
            {done.offline && done.dishes?.length ? (
              <div className="rtill-offline-kitchen">
                <strong>Tell the kitchen, the screen did not get this order:</strong>
                <ul>
                  {done.dishes.map((d) => (
                    <li key={d}>{d}</li>
                  ))}
                </ul>
              </div>
            ) : null}
            {done.change > 0 ? (
              <div className="rtill-change big">
                Give change <strong>{money(done.change)}</strong>
              </div>
            ) : null}
            <button type="button" className="rtill-pay big" aria-label="Start next order" onClick={() => setDone(null)}>
              Next order
            </button>
          </div>
        </div>
      ) : null}
    </div>
  );
}

function LineEditor({
  line,
  groups,
  onCancel,
  onSave,
}: {
  line: DraftLine;
  groups: Row[];
  onCancel: () => void;
  onSave: (line: DraftLine) => void;
}) {
  const [picked, setPicked] = useState<Set<string>>(new Set(line.modifier_ids));
  const [note, setNote] = useState(line.note);
  const all: Row[] = groups.flatMap((g) => g.modifiers || []);

  function toggle(id: string) {
    setPicked((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  function save() {
    const chosen = all.filter((m) => picked.has(m.id));
    onSave({
      ...line,
      modifier_ids: chosen.map((m) => m.id),
      modifier_names: chosen.map((m) => m.name),
      modifier_total: chosen.reduce((sum, m) => sum + Number(m.price || 0), 0),
      note: note.trim(),
    });
  }

  return (
    <div className="rtill-sheet" role="dialog" ref={dialogKeys} aria-modal="true" aria-label={`Extras for ${line.name}`}>
      <div className="rtill-sheet-card">
        <div className="rtill-sheet-head">
          <h2>{line.name}</h2>
          <button data-dialog-close type="button" className="rtill-link" onClick={onCancel}>
            Cancel
          </button>
        </div>
        {groups.length === 0 ? (
          <p className="rtill-tax-note">No extras set up yet.</p>
        ) : (
          groups.map((g) => (
            <div key={g.id} className="rtill-mod-group">
              <h3>{g.name}</h3>
              <div className="rtill-mods">
                {(g.modifiers || []).map((m: Row) => (
                  <button
                    key={m.id}
                    type="button"
                    className={picked.has(m.id) ? 'on' : ''}
                    aria-pressed={picked.has(m.id)}
                    onClick={() => toggle(m.id)}
                  >
                    {m.name}
                    {Number(m.price || 0) > 0 ? <small>+{formatMoney(Number(m.price))}</small> : null}
                  </button>
                ))}
              </div>
            </div>
          ))
        )}
        <label className="rtill-note">
          <span>Note for the kitchen</span>
          <input
            aria-label="Note for the kitchen"
            placeholder="No onions, extra hot…"
            value={note}
            maxLength={120}
            onChange={(e) => setNote(e.target.value)}
          />
        </label>
        <button type="button" className="rtill-send big" onClick={save}>
          Done
        </button>
      </div>
    </div>
  );
}

const MOVE_WORDS: Record<string, string> = {
  cash_in: 'Cash in',
  cash_out: 'Cash out',
  refund: 'Refund',
};

function ShiftSheet({
  shift,
  storeId,
  explain,
  pendingOffline = 0,
  onClose,
  onChange,
}: {
  shift: Row | null;
  storeId: string;
  explain: string;
  pendingOffline?: number;
  onClose: () => void;
  onChange: (next: Row | null) => void;
}) {
  const [float, setFloat] = useState('');
  const [moveType, setMoveType] = useState<'cash_in' | 'cash_out'>('cash_in');
  const [moveAmount, setMoveAmount] = useState('');
  const [moveReason, setMoveReason] = useState('');
  const [counting, setCounting] = useState(false);
  const [counted, setCounted] = useState('');
  const [notes, setNotes] = useState('');
  const [closed, setClosed] = useState<Row | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  async function run(fn: () => Promise<void>) {
    setBusy(true);
    setError('');
    try {
      await fn();
    } catch (err) {
      setError(detail(err));
    } finally {
      setBusy(false);
    }
  }

  const openShift = () =>
    run(async () => {
      const res = await api('/restaurant/till/shift/open', {
        method: 'POST',
        body: JSON.stringify({ opening_cash: Number(float || 0), store_id: storeId || null }),
      });
      onChange(res?.data || null);
    });

  const moveCash = () =>
    run(async () => {
      if (!(Number(moveAmount) > 0)) throw new Error('Enter how much cash.');
      if (moveReason.trim().length < 3) throw new Error('Say why the cash moved.');
      const res = await api(`/restaurant/till/shift/${shift!.id}/cash`, {
        method: 'POST',
        body: JSON.stringify({ movement_type: moveType, amount: Number(moveAmount), reason: moveReason.trim() }),
      });
      setMoveAmount('');
      setMoveReason('');
      onChange(res?.data || shift);
    });

  const closeShift = () =>
    run(async () => {
      if (pendingOffline > 0) {
        throw new Error(`${pendingOffline} offline sale(s) are not booked yet. Reconnect and send them before closing the shift.`);
      }
      if (counted.trim() === '') throw new Error('Count the cash in the drawer first.');
      const res = await api(`/restaurant/till/shift/${shift!.id}/close`, {
        method: 'POST',
        body: JSON.stringify({ counted_cash: Number(counted), notes: notes.trim() || null }),
      });
      setClosed(res?.data || null);
      onChange(null);
    });

  if (closed) {
    const diff = Number(closed.variance || 0);
    return (
      <div className="rtill-sheet" role="dialog" ref={dialogKeys} aria-modal="true" aria-label="Shift closed">
        <div className="rtill-sheet-card rtill-done">
          <div className="rtill-done-tick" aria-hidden>
            ✓
          </div>
          <h2>Shift {closed.shift_number} closed</h2>
          <dl className="rtill-bill-sum">
            <div>
              <dt>Takings</dt>
              <dd>{money(closed.total_sales)}</dd>
            </div>
            {Number(closed.refunded_sales || 0) > 0 ? (
              <div>
                <dt>Refunded since</dt>
                <dd>{money(closed.refunded_sales)}</dd>
              </div>
            ) : null}
            <div>
              <dt>Cash expected</dt>
              <dd>{money(closed.expected_cash)}</dd>
            </div>
            <div>
              <dt>Cash counted</dt>
              <dd>{money(closed.counted_cash)}</dd>
            </div>
          </dl>
          <div className={`rtill-variance ${diff === 0 ? 'even' : diff > 0 ? 'over' : 'short'}`}>
            {diff === 0 ? 'The drawer is exact' : diff > 0 ? `Over by ${money(diff)}` : `Short by ${money(-diff)}`}
          </div>
          <button data-dialog-close type="button" className="rtill-pay big" onClick={onClose}>
            Done
          </button>
        </div>
      </div>
    );
  }

  return (
    <div className="rtill-sheet" role="dialog" ref={dialogKeys} aria-modal="true" aria-label="Till shift">
      <div className="rtill-sheet-card">
        <div className="rtill-sheet-head">
          <h2>{shift ? `Shift ${shift.shift_number}` : 'Open your shift'}</h2>
          <button data-dialog-close type="button" className="rtill-link" onClick={onClose}>
            Close
          </button>
        </div>
        {explain ? <p className="rtill-explain">{explain}</p> : null}

        {!shift ? (
          <>
            <label className="rtill-note">
              <span>Cash in the drawer now (float)</span>
              <input
                aria-label="Opening cash float"
                inputMode="decimal"
                placeholder="0.00"
                value={float}
                onChange={(e) => setFloat(e.target.value.replace(/[^0-9.]/g, ''))}
              />
            </label>
            {error ? (
              <div className="rtill-error" role="alert">
                {error}
              </div>
            ) : null}
            <button type="button" className="rtill-pay big" aria-label="Start shift" disabled={busy} onClick={() => void openShift()}>
              {busy ? 'Opening…' : 'Start shift'}
            </button>
          </>
        ) : counting ? (
          <>
            <div className="rtill-expect">
              <span>The drawer should hold</span>
              <strong>{money(shift.expected_cash)}</strong>
            </div>
            <label className="rtill-note">
              <span>Cash you counted</span>
              <input
                aria-label="Counted cash"
                inputMode="decimal"
                placeholder="0.00"
                value={counted}
                onChange={(e) => setCounted(e.target.value.replace(/[^0-9.]/g, ''))}
              />
            </label>
            {counted.trim() !== '' ? (
              <div
                className={`rtill-variance ${
                  Number(counted) === Number(shift.expected_cash)
                    ? 'even'
                    : Number(counted) > Number(shift.expected_cash)
                      ? 'over'
                      : 'short'
                }`}
              >
                {Number(counted) === Number(shift.expected_cash)
                  ? 'Exact'
                  : Number(counted) > Number(shift.expected_cash)
                    ? `Over by ${money(Number(counted) - Number(shift.expected_cash))}`
                    : `Short by ${money(Number(shift.expected_cash) - Number(counted))}`}
              </div>
            ) : null}
            <label className="rtill-note">
              <span>Note (optional)</span>
              <input aria-label="Shift close note" value={notes} maxLength={200} onChange={(e) => setNotes(e.target.value)} />
            </label>
            {error ? (
              <div className="rtill-error" role="alert">
                {error}
              </div>
            ) : null}
            <div className="rtill-actions">
              <button type="button" className="rtill-ghost" onClick={() => setCounting(false)}>
                Back
              </button>
              <button type="button" className="rtill-pay" aria-label="Close shift" disabled={busy} onClick={() => void closeShift()}>
                {busy ? 'Closing…' : 'Close shift'}
              </button>
            </div>
          </>
        ) : (
          <>
            <div className="rtill-expect">
              <span>Cash in drawer</span>
              <strong>{money(shift.expected_cash)}</strong>
            </div>
            <div className="rtill-shift-grid">
              <div>
                <span>Bills paid</span>
                <strong>{shift.sale_count}</strong>
              </div>
              <div>
                <span>Takings</span>
                <strong>{money(shift.total_sales)}</strong>
              </div>
              <div>
                <span>Refunded</span>
                <strong>{money(shift.refunded_sales)}</strong>
              </div>
              <div>
                <span>Cash</span>
                <strong>{money(shift.cash_sales)}</strong>
              </div>
              <div>
                <span>Card</span>
                <strong>{money(shift.card_sales)}</strong>
              </div>
              <div>
                <span>MoMo and wallet</span>
                <strong>{money(Number(shift.mobile_money_sales || 0) + Number(shift.wallet_sales || 0))}</strong>
              </div>
            </div>
            <p className="rtill-tax-note">
              Started with {money(shift.opening_cash)}
              {Number(shift.cash_in) ? ` · in ${money(shift.cash_in)}` : ''}
              {Number(shift.cash_out) ? ` · out ${money(shift.cash_out)}` : ''}
              {Number(shift.cash_refunds) ? ` · refunds ${money(shift.cash_refunds)}` : ''}
            </p>

            <div className="rtill-move">
              <div className="rtill-methods two" role="radiogroup" aria-label="Cash in or out">
                {(['cash_in', 'cash_out'] as const).map((kind) => (
                  <button
                    key={kind}
                    type="button"
                    role="radio"
                    aria-checked={moveType === kind}
                    className={moveType === kind ? 'on' : ''}
                    onClick={() => setMoveType(kind)}
                  >
                    {MOVE_WORDS[kind]}
                  </button>
                ))}
              </div>
              <div className="rtill-move-row">
                <input
                  aria-label="Cash amount"
                  inputMode="decimal"
                  placeholder="Amount"
                  value={moveAmount}
                  onChange={(e) => setMoveAmount(e.target.value.replace(/[^0-9.]/g, ''))}
                />
                <input
                  aria-label="Why the cash moved"
                  placeholder={moveType === 'cash_in' ? 'More change' : 'Paid the gas man'}
                  value={moveReason}
                  maxLength={200}
                  onChange={(e) => setMoveReason(e.target.value)}
                />
                <button type="button" className="rtill-send" aria-label="Record cash move" disabled={busy} onClick={() => void moveCash()}>
                  Save
                </button>
              </div>
            </div>
            {(shift.moves || []).length ? (
              <ul className="rtill-moves">
                {(shift.moves || []).slice(0, 5).map((row: Row) => (
                  <li key={row.id}>
                    <span>{MOVE_WORDS[row.movement_type] || row.movement_type}</span>
                    <span>{row.reason}</span>
                    <strong>{row.movement_type === 'cash_in' ? '+' : '−'}{money(row.amount)}</strong>
                  </li>
                ))}
              </ul>
            ) : null}
            {error ? (
              <div className="rtill-error" role="alert">
                {error}
              </div>
            ) : null}
            <button type="button" className="rtill-pay big" aria-label="Count and close shift" onClick={() => setCounting(true)}>
              Count and close shift
            </button>
          </>
        )}
      </div>
    </div>
  );
}
