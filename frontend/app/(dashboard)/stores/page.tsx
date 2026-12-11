'use client';

import { useEffect, useState } from 'react';
import { useRouter } from 'next/navigation';
import FormModal from '../../../components/FormModal';
import PageHeader from '../../../components/PageHeader';
import { api, apiOptional } from '../../../lib/api';
import { getMe } from '../../../lib/meCache';
import { isHotelIndustry } from '../../../lib/tenantNav';
import {
  formatTransferDate,
  matchesTransferSearch,
  transferProductCount,
  transferQtyTotal,
} from '../../../lib/stockTransfers';

type DayHours = { open?: string; close?: string; closed?: boolean };
type OperatingHours = Partial<Record<'mon' | 'tue' | 'wed' | 'thu' | 'fri' | 'sat' | 'sun', DayHours>>;
type Store = {
  id: string;
  code: string;
  name: string;
  address?: string;
  phone?: string | null;
  manager_id?: string | null;
  branch_id?: string | null;
  is_active?: boolean;
  operating_hours?: OperatingHours | null;
  drawer_mode?: string;
  drawer_host?: string | null;
  drawer_port?: number;
  drawer_open_on_cash?: boolean;
};
type Branch = {
  id: string;
  code: string;
  name: string;
  address?: string | null;
  phone?: string | null;
  email?: string | null;
  manager_id?: string | null;
  is_active?: boolean;
};
type Department = {
  id: string;
  code: string;
  name: string;
  branch_id?: string | null;
  head_user_id?: string | null;
  is_active?: boolean;
};

const WEEKDAYS: { key: keyof OperatingHours; label: string }[] = [
  { key: 'mon', label: 'Mon' },
  { key: 'tue', label: 'Tue' },
  { key: 'wed', label: 'Wed' },
  { key: 'thu', label: 'Thu' },
  { key: 'fri', label: 'Fri' },
  { key: 'sat', label: 'Sat' },
  { key: 'sun', label: 'Sun' },
];

function defaultHours(): OperatingHours {
  const openDay = { open: '09:00', close: '18:00', closed: false };
  return {
    mon: { ...openDay },
    tue: { ...openDay },
    wed: { ...openDay },
    thu: { ...openDay },
    fri: { ...openDay },
    sat: { closed: true },
    sun: { closed: true },
  };
}

function summarizeHours(hours?: OperatingHours | null): string {
  if (!hours) return '—';
  // Days in a row with the same hours read as one range: "Mon–Fri 09:00–18:00 · Sat–Sun closed".
  const label = (d?: { open?: string; close?: string; closed?: boolean }) =>
    !d ? null : d.closed ? 'closed' : d.open && d.close ? `${d.open}–${d.close}` : null;
  const runs: { from: string; to: string; text: string }[] = [];
  for (const { key, label: day } of WEEKDAYS) {
    const text = label(hours[key]);
    if (!text) continue;
    const last = runs[runs.length - 1];
    if (last && last.text === text) last.to = day;
    else runs.push({ from: day, to: day, text });
  }
  return runs.length
    ? runs.map((r) => `${r.from === r.to ? r.from : `${r.from}–${r.to}`} ${r.text}`).join(' · ')
    : '—';
}
type Warehouse = {
  id: string;
  code: string;
  name: string;
  warehouse_type?: string;
  manager_id?: string | null;
  address?: string | null;
  capacity?: number | null;
  store_id?: string | null;
  is_active?: boolean;
};
type UserRow = { id: string; email?: string; full_name?: string; name?: string };
type Product = { id: string; name: string; sku: string; stock_qty: number; is_active?: boolean };
type Transfer = {
  id: string;
  transfer_number: string;
  from_store_id: string;
  to_store_id: string;
  status: string;
  awaiting_approval?: string | null;
  fully_approved?: boolean;
  can_ship?: boolean;
  rejection_reason?: string | null;
  items: { product_id: string; quantity: number }[];
  item_count?: number;
  quantity_total?: number;
  created_at?: string | null;
};

type MsTab = 'stores' | 'transfers' | 'warehouses' | 'branches' | 'departments' | 'settings';
const MS_TABS: [MsTab, string][] = [
  ['stores', 'Stores'],
  ['transfers', 'Move stock'],
  ['warehouses', 'Warehouses'],
  ['branches', 'Branches'],
  ['departments', 'Departments'],
  ['settings', 'Settings'],
];

export default function Page() {
  const [msTab, setMsTab] = useState<MsTab>('stores');
  useEffect(() => {
    // Menu links (#branches, #stores) and ?tab= open the matching tab.
    const pick = () => {
      const want = new URLSearchParams(window.location.search).get('tab') || window.location.hash.replace('#', '');
      const hit = MS_TABS.find(([k]) => k === want);
      if (hit) setMsTab(hit[0]);
    };
    pick();
    window.addEventListener('hashchange', pick);
    return () => window.removeEventListener('hashchange', pick);
  }, []);
  const router = useRouter();
  const [hotelHome, setHotelHome] = useState<boolean | null>(null);
  const [stores, setStores] = useState<Store[]>([]);
  const [branches, setBranches] = useState<Branch[]>([]);
  const [departments, setDepartments] = useState<Department[]>([]);
  const [warehouses, setWarehouses] = useState<Warehouse[]>([]);
  const [users, setUsers] = useState<UserRow[]>([]);
  const [products, setProducts] = useState<Product[]>([]);
  const [transfers, setTransfers] = useState<Transfer[]>([]);
  const [inventory, setInventory] = useState<any[]>([]);
  const [code, setCode] = useState('');
  const [name, setName] = useState('');
  const [address, setAddress] = useState('');
  const [phone, setPhone] = useState('');
  const [managerId, setManagerId] = useState('');
  const [branchId, setBranchId] = useState('');
  const [hours, setHours] = useState<OperatingHours>(defaultHours());
  const [editStoreId, setEditStoreId] = useState('');
  const [editName, setEditName] = useState('');
  const [editAddress, setEditAddress] = useState('');
  const [editPhone, setEditPhone] = useState('');
  const [editManagerId, setEditManagerId] = useState('');
  const [editBranchId, setEditBranchId] = useState('');
  const [editHours, setEditHours] = useState<OperatingHours>(defaultHours());
  const [whCode, setWhCode] = useState('');
  const [whName, setWhName] = useState('');
  const [whType, setWhType] = useState('retail');
  const [whAddress, setWhAddress] = useState('');
  const [whCapacity, setWhCapacity] = useState('');
  const [whManagerId, setWhManagerId] = useState('');
  const [whStoreId, setWhStoreId] = useState('');
  const [editWhId, setEditWhId] = useState('');
  const [brCode, setBrCode] = useState('');
  const [brName, setBrName] = useState('');
  const [brAddress, setBrAddress] = useState('');
  const [brPhone, setBrPhone] = useState('');
  const [brEmail, setBrEmail] = useState('');
  const [brManagerId, setBrManagerId] = useState('');
  const [editBrId, setEditBrId] = useState('');
  const [deptCode, setDeptCode] = useState('');
  const [deptName, setDeptName] = useState('');
  const [deptBranchId, setDeptBranchId] = useState('');
  const [deptHeadId, setDeptHeadId] = useState('');
  const [editDeptId, setEditDeptId] = useState('');
  const [deptBusy, setDeptBusy] = useState(false);
  const [fromStore, setFromStore] = useState('');
  const [toStore, setToStore] = useState('');
  const [productId, setProductId] = useState('');
  const [qty, setQty] = useState('1');
  const [xferSearch, setXferSearch] = useState('');
  const [xferFromFilter, setXferFromFilter] = useState('');
  const [xferToFilter, setXferToFilter] = useState('');
  const [xferConfirming, setXferConfirming] = useState(false);
  const [xferRejectReason, setXferRejectReason] = useState('');
  const [viewStore, setViewStore] = useState('');
  const [reorderProductId, setReorderProductId] = useState('');
  const [reorderLevel, setReorderLevel] = useState('5');
  const [reorderQty, setReorderQty] = useState('20');
  const [fefoStrict, setFefoStrict] = useState(false);
  const [drawerStoreId, setDrawerStoreId] = useState('');
  const [drawerMode, setDrawerMode] = useState('mock');
  const [drawerHost, setDrawerHost] = useState('');
  const [drawerPort, setDrawerPort] = useState('9100');
  const [drawerOnCash, setDrawerOnCash] = useState(true);
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');
  const [storeBusy, setStoreBusy] = useState(false);
  const [storeAddOpen, setStoreAddOpen] = useState(false);
  const [storeManageFilter, setStoreManageFilter] = useState<'all' | 'active' | 'inactive'>('all');
  const [warehouseManageFilter, setWarehouseManageFilter] = useState<'all' | 'active' | 'inactive'>('all');
  const [branchManageFilter, setBranchManageFilter] = useState<'all' | 'active' | 'inactive'>('all');
  const [departmentManageFilter, setDepartmentManageFilter] = useState<'all' | 'active' | 'inactive'>('all');
  const [transferManageFilter, setTransferManageFilter] = useState<
    'all' | 'draft' | 'requested' | 'in_transit' | 'received' | 'cancelled'
  >('all');
  const [entitlement, setEntitlement] = useState<{
    stores_active?: number;
    stores_total?: number;
    stores_remaining?: number | null;
    effective_store_limit?: number | null;
    subscription_store_entitlement?: number | null;
    store_limit?: number | null;
    over_entitlement?: boolean;
    unlimited?: boolean;
    multi_store?: boolean;
  } | null>(null);
  const [storeLimitDraft, setStoreLimitDraft] = useState('');

  type StatusFilter = 'all' | 'active' | 'inactive';
  const byStatus = <T extends { is_active?: boolean }>(rows: T[], filter: StatusFilter) =>
    rows.filter((r) => {
      if (filter === 'all') return true;
      const active = r.is_active !== false;
      return filter === 'inactive' ? !active : active;
    });
  const managedStores = byStatus(stores, storeManageFilter);
  const managedWarehouses = byStatus(warehouses, warehouseManageFilter);
  const managedBranches = byStatus(branches, branchManageFilter);
  const managedDepartments = byStatus(departments, departmentManageFilter);
  const managedTransfers = transfers.filter((t) => {
    if (xferFromFilter && t.from_store_id !== xferFromFilter) return false;
    if (xferToFilter && t.to_store_id !== xferToFilter) return false;
    if (transferManageFilter !== 'all' && (t.status || 'draft') !== transferManageFilter) return false;
    return true;
  });

  async function refresh() {
    const [s, p, t, settings, wh, u, br, dep, ent] = await Promise.all([
      apiOptional('/stores'),
      apiOptional('/products'),
      apiOptional('/stores/transfers'),
      apiOptional('/inventory/settings'),
      apiOptional('/warehouses'),
      apiOptional('/users'),
      apiOptional('/branches'),
      apiOptional('/departments'),
      apiOptional('/stores/entitlement'),
    ]);
    const loadError = [s, p, t].map((x) => x.error).filter(Boolean).join(' ');
    if (loadError) setError(loadError);
    setStores(s.data || []);
    setProducts(p.data || []);
    setTransfers(t.data || []);
    setWarehouses(wh.data || []);
    setUsers(u.data || []);
    setBranches(br.data || []);
    setDepartments(dep.data || []);
    setFefoStrict(!!settings.data?.fefo_strict_warehouse);
    setEntitlement(ent.data || null);
    if (ent.data?.store_limit != null) {
      setStoreLimitDraft(String(ent.data.store_limit));
    } else if (ent.data?.effective_store_limit != null) {
      setStoreLimitDraft('');
    }
    if (!fromStore && s.data?.length) setFromStore(s.data[0].id);
    if (!toStore && s.data?.length > 1) setToStore(s.data[1].id);
    if (!productId && p.data?.length) setProductId(p.data[0].id);
    if (!reorderProductId && p.data?.length) setReorderProductId(p.data[0].id);
    if (!drawerStoreId && s.data?.length) {
      setDrawerStoreId(s.data[0].id);
      setDrawerMode(s.data[0].drawer_mode || 'none');
      setDrawerHost(s.data[0].drawer_host || '');
      setDrawerPort(String(s.data[0].drawer_port || 9100));
      setDrawerOnCash(s.data[0].drawer_open_on_cash !== false);
    }
  }

  // Branches and departments are changed with the user-management permission; others only read them.
  const [canManageOrg, setCanManageOrg] = useState(false);

  useEffect(() => {
    let cancelled = false;
    getMe()
      .then((me) => {
        if (cancelled) return;
        const grants = (me.data?.permissions || {}) as Record<string, string[]>;
        setCanManageOrg(
          ['company_admin', 'super_admin', 'platform_owner'].includes(String(me.data?.role || ''))
            || [...(grants.users || []), ...(grants['*'] || [])].some((x) => x === 'write' || x === '*'),
        );
        if (isHotelIndustry(me.data?.industry)) {
          setHotelHome(true);
          router.replace('/hotel');
        } else {
          setHotelHome(false);
        }
      })
      .catch(() => {
        if (!cancelled) setHotelHome(false);
      });
    return () => {
      cancelled = true;
    };
  }, [router]);

  useEffect(() => {
    if (hotelHome !== false) return;
    refresh().catch((err) => setError(err.message));
  }, [hotelHome]);

  async function createStore() {
    if (storeBusy) return;
    setError('');
    setStoreBusy(true);
    try {
      await api('/stores', {
        method: 'POST',
        body: JSON.stringify({
          code: code.trim(),
          name: name.trim(),
          // Omit blank address so Create does not 422 (AddressValue).
          ...(address.trim() ? { address: address.trim() } : {}),
          phone: phone.trim() || null,
          manager_id: managerId.trim() || null,
          branch_id: branchId.trim() || null,
          operating_hours: hours,
        }),
      });
      setCode('');
      setName('');
      setAddress('');
      setPhone('');
      setManagerId('');
      setBranchId('');
      setHours(defaultHours());
      setMessage('Store created');
      setStoreAddOpen(false);
      await refresh();
    } catch (err: any) {
      const detail = err?.detail || err?.data?.detail;
      if (detail && typeof detail === 'object' && detail.message) {
        setError(detail.message);
      } else {
        setError(err.message);
      }
    } finally {
      setStoreBusy(false);
    }
  }

  async function saveStoreLimit() {
    setError('');
    setMessage('');
    try {
      const raw = storeLimitDraft.trim();
      await api('/tenants/me/store-limit', {
        method: 'PATCH',
        body: JSON.stringify({
          store_limit: raw === '' ? null : Number(raw),
        }),
      });
      setMessage('Store allocation updated');
      await refresh();
    } catch (err: any) {
      setError(err.message || 'Failed to update store allocation');
    }
  }

  function startEditStore(s: Store) {
    setEditStoreId(s.id);
    setEditName(s.name || '');
    setEditAddress(s.address || '');
    setEditPhone(s.phone || '');
    setEditManagerId(s.manager_id || '');
    setEditBranchId(s.branch_id || '');
    setEditHours(s.operating_hours ? { ...defaultHours(), ...s.operating_hours } : defaultHours());
  }

  async function saveStoreEdit() {
    if (!editStoreId) return;
    setError('');
    setMessage('');
    try {
      await api(`/stores/${editStoreId}`, {
        method: 'PATCH',
        body: JSON.stringify({
          name: editName.trim() || undefined,
          // Omit blank address so Save does not 422 (AddressValue); leave prior.
          ...(editAddress.trim() ? { address: editAddress.trim() } : {}),
          // Omit blank phone so Save does not 422 (E164PhoneValue); leave prior value.
          ...(editPhone.trim() ? { phone: editPhone.trim() } : {}),
          manager_id: editManagerId.trim() || null,
          clear_manager: !editManagerId.trim(),
          branch_id: editBranchId.trim() || null,
          clear_branch: !editBranchId.trim(),
          operating_hours: editHours,
        }),
      });
      setMessage('Store updated');
      setEditStoreId('');
      await refresh();
    } catch (err: any) {
      setError(err.message);
    }
  }

  const userLabel = (id: string) => {
    const u = users.find((x) => x.id === id);
    return u?.full_name || u?.name || u?.email || id.slice(0, 8);
  };

  const branchLabel = (id: string) => {
    const b = branches.find((x) => x.id === id);
    return b ? `${b.code} — ${b.name}` : id.slice(0, 8);
  };

  function setDayHours(
    target: 'create' | 'edit',
    day: keyof OperatingHours,
    patch: Partial<DayHours>,
  ) {
    const setter = target === 'create' ? setHours : setEditHours;
    setter((prev) => {
      const cur = prev[day] || {};
      const next = { ...cur, ...patch };
      if (next.closed) return { ...prev, [day]: { closed: true } };
      return {
        ...prev,
        [day]: {
          open: next.open || '09:00',
          close: next.close || '18:00',
          closed: false,
        },
      };
    });
  }

  function HoursEditor({
    value,
    onDay,
  }: {
    value: OperatingHours;
    onDay: (day: keyof OperatingHours, patch: Partial<DayHours>) => void;
  }) {
    return (
      <div className="store-hours" style={{ display: 'grid', gap: 6 }}>
        {WEEKDAYS.map(({ key, label }) => {
          const d = value[key] || { closed: true };
          const closed = !!d.closed;
          return (
            <div key={key} style={{ display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap' }}>
              <span style={{ width: 36 }}>{label}</span>
              <label className="muted" style={{ display: 'flex', gap: 4, alignItems: 'center' }}>
                <input
                  type="checkbox"
                  checked={closed}
                  onChange={(e) => onDay(key, { closed: e.target.checked })}
                  aria-label={`Store ${label} closed`}
                />
                Closed
              </label>
              {!closed && (
                <>
                  <input
                    type="time"
                    value={d.open || '09:00'}
                    onChange={(e) => onDay(key, { open: e.target.value, closed: false })}
                    aria-label={`Store ${label} open time`}
                  />
                  <span className="muted">–</span>
                  <input
                    type="time"
                    value={d.close || '18:00'}
                    onChange={(e) => onDay(key, { close: e.target.value, closed: false })}
                    aria-label={`Store ${label} close time`}
                  />
                </>
              )}
            </div>
          );
        })}
      </div>
    );
  }

  async function createWarehouse() {
    setError('');
    setMessage('');
    try {
      await api('/warehouses', {
        method: 'POST',
        body: JSON.stringify({
          code: whCode.trim(),
          name: whName.trim(),
          warehouse_type: whType,
          // Omit blank address so Create does not 422 (AddressValue).
          ...(whAddress.trim() ? { address: whAddress.trim() } : {}),
          capacity: whCapacity === '' ? null : Number(whCapacity),
          manager_id: whManagerId.trim() || null,
          store_id: whStoreId.trim() || null,
        }),
      });
      setWhCode('');
      setWhName('');
      setWhType('retail');
      setWhAddress('');
      setWhCapacity('');
      setWhManagerId('');
      setWhStoreId('');
      setMessage('Warehouse created');
      await refresh();
    } catch (err: any) {
      setError(err.message);
    }
  }

  async function saveWarehouseEdit() {
    if (!editWhId) return;
    setError('');
    setMessage('');
    try {
      await api(`/warehouses/${editWhId}`, {
        method: 'PATCH',
        body: JSON.stringify({
          name: whName.trim() || undefined,
          warehouse_type: whType,
          // Omit blank address so Save does not 422 (AddressValue); leave prior.
          ...(whAddress.trim() ? { address: whAddress.trim() } : {}),
          capacity: whCapacity === '' ? null : Number(whCapacity),
          clear_capacity: whCapacity === '',
          manager_id: whManagerId.trim() || null,
          clear_manager: !whManagerId.trim(),
          store_id: whStoreId.trim() || null,
          clear_store: !whStoreId.trim(),
        }),
      });
      setEditWhId('');
      setWhCode('');
      setWhName('');
      setWhType('retail');
      setWhAddress('');
      setWhCapacity('');
      setWhManagerId('');
      setWhStoreId('');
      setMessage('Warehouse updated');
      await refresh();
    } catch (err: any) {
      setError(err.message);
    }
  }

  function startEditWarehouse(w: Warehouse) {
    setEditWhId(w.id);
    setWhCode(w.code);
    setWhName(w.name);
    setWhType(w.warehouse_type || 'retail');
    setWhAddress(w.address || '');
    setWhCapacity(w.capacity != null ? String(w.capacity) : '');
    setWhManagerId(w.manager_id || '');
    setWhStoreId(w.store_id || '');
  }

  function resetBranchForm() {
    setEditBrId('');
    setBrCode('');
    setBrName('');
    setBrAddress('');
    setBrPhone('');
    setBrEmail('');
    setBrManagerId('');
  }

  async function createBranch() {
    setError('');
    setMessage('');
    try {
      await api('/branches', {
        method: 'POST',
        body: JSON.stringify({
          code: brCode.trim(),
          name: brName.trim(),
          // Omit blank address so Create does not 422 (AddressValue).
          ...(brAddress.trim() ? { address: brAddress.trim() } : {}),
          phone: brPhone.trim() || null,
          email: brEmail.trim() || null,
          manager_id: brManagerId.trim() || null,
        }),
      });
      resetBranchForm();
      setMessage('Branch created');
      await refresh();
    } catch (err: any) {
      setError(err.message);
    }
  }

  async function saveBranchEdit() {
    if (!editBrId) return;
    setError('');
    setMessage('');
    try {
      await api(`/branches/${editBrId}`, {
        method: 'PATCH',
        body: JSON.stringify({
          name: brName.trim() || undefined,
          // Omit blank address so Save does not 422 (AddressValue); leave prior.
          ...(brAddress.trim() ? { address: brAddress.trim() } : {}),
          // Omit blank phone so Save does not 422 (E164PhoneValue); leave prior value.
          ...(brPhone.trim() ? { phone: brPhone.trim() } : {}),
          email: brEmail.trim() || null,
          manager_id: brManagerId.trim() || null,
          clear_manager: !brManagerId.trim(),
        }),
      });
      resetBranchForm();
      setMessage('Branch updated');
      await refresh();
    } catch (err: any) {
      setError(err.message);
    }
  }

  function startEditBranch(b: Branch) {
    setEditBrId(b.id);
    setBrCode(b.code);
    setBrName(b.name);
    setBrAddress(b.address || '');
    setBrPhone(b.phone || '');
    setBrEmail(b.email || '');
    setBrManagerId(b.manager_id || '');
  }

  async function setBranchActive(branchId: string, isActive: boolean) {
    setError('');
    setMessage('');
    try {
      await api(`/branches/${branchId}`, {
        method: 'PATCH',
        body: JSON.stringify({ is_active: isActive }),
      });
      setMessage(isActive ? 'Branch reactivated' : 'Branch deactivated');
      await refresh();
    } catch (err: any) {
      setError(err.message);
    }
  }

  async function setStoreActive(storeId: string, isActive: boolean) {
    setError('');
    setMessage('');
    try {
      await api(`/stores/${storeId}`, {
        method: 'PATCH',
        body: JSON.stringify({ is_active: isActive }),
      });
      setMessage(isActive ? 'Store reactivated' : 'Store deactivated');
      await refresh();
    } catch (err: any) {
      setError(err.message);
    }
  }

  async function setWarehouseActive(warehouseId: string, isActive: boolean) {
    setError('');
    setMessage('');
    try {
      await api(`/warehouses/${warehouseId}`, {
        method: 'PATCH',
        body: JSON.stringify({ is_active: isActive }),
      });
      setMessage(isActive ? 'Warehouse reactivated' : 'Warehouse deactivated');
      await refresh();
    } catch (err: any) {
      setError(err.message);
    }
  }

  function resetDeptForm() {
    setEditDeptId('');
    setDeptCode('');
    setDeptName('');
    setDeptBranchId('');
    setDeptHeadId('');
  }

  async function createDepartment() {
    if (deptBusy) return;
    const nameTrim = deptName.trim();
    const codeTrim = (deptCode.trim() || nameTrim)
      .toUpperCase()
      .replace(/[^A-Z0-9]+/g, '_')
      .replace(/^_|_$/g, '')
      .slice(0, 40);
    if (!nameTrim || !codeTrim) {
      setError('Department name is required.');
      return;
    }
    setError('');
    setMessage('');
    setDeptBusy(true);
    try {
      const payload: Record<string, string> = {
        code: deptCode.trim() || codeTrim,
        name: nameTrim,
      };
      if (deptBranchId.trim()) payload.branch_id = deptBranchId.trim();
      if (deptHeadId.trim()) payload.head_user_id = deptHeadId.trim();
      const created = await api('/departments', {
        method: 'POST',
        body: JSON.stringify(payload),
      });
      resetDeptForm();
      setMessage('Department created');
      if (created?.data?.id) {
        setDepartments((prev) => {
          const next = prev.filter((d) => d.id !== created.data.id);
          return [created.data, ...next];
        });
      }
      await refresh();
    } catch (err: any) {
      setError(err.message || 'Department was not created');
    } finally {
      setDeptBusy(false);
    }
  }

  async function saveDepartmentEdit() {
    if (!editDeptId) return;
    setError('');
    setMessage('');
    try {
      await api(`/departments/${editDeptId}`, {
        method: 'PATCH',
        body: JSON.stringify({
          name: deptName.trim() || undefined,
          branch_id: deptBranchId.trim() || null,
          clear_branch: !deptBranchId.trim(),
          head_user_id: deptHeadId.trim() || null,
          clear_head: !deptHeadId.trim(),
        }),
      });
      resetDeptForm();
      setMessage('Department updated');
      await refresh();
    } catch (err: any) {
      setError(err.message);
    }
  }

  function startEditDepartment(d: Department) {
    setEditDeptId(d.id);
    setDeptCode(d.code);
    setDeptName(d.name);
    setDeptBranchId(d.branch_id || '');
    setDeptHeadId(d.head_user_id || '');
  }

  async function setDepartmentActive(departmentId: string, isActive: boolean) {
    setError('');
    setMessage('');
    try {
      await api(`/departments/${departmentId}`, {
        method: 'PATCH',
        body: JSON.stringify({ is_active: isActive }),
      });
      setMessage(isActive ? 'Department reactivated' : 'Department deactivated');
      await refresh();
    } catch (err: any) {
      setError(err.message);
    }
  }

  async function saveDrawerSettings() {
    if (!drawerStoreId) return;
    setError('');
    setMessage('');
    if (drawerMode === 'network' && !drawerHost.trim()) {
      setError('Enter a cash drawer host for network mode.');
      return;
    }
    try {
      await api(`/stores/${drawerStoreId}/drawer`, {
        method: 'PATCH',
        body: JSON.stringify({
          drawer_mode: drawerMode,
          // Blank → null (omit clears); garbage rejected by SmtpHostValue → 422.
          drawer_host: drawerHost.trim() || null,
          drawer_port: Number(drawerPort) || 9100,
          drawer_open_on_cash: drawerOnCash,
        }),
      });
      setMessage('Cash drawer settings saved');
      await refresh();
    } catch (err: any) {
      setError(err.message);
    }
  }

  async function loadInventory(storeId: string) {
    setViewStore(storeId);
    setError('');
    try {
      const r = await api(`/stores/${storeId}/inventory?include_zero=true`);
      setInventory(r.data || []);
    } catch (err: any) {
      setError(err.message);
    }
  }

  async function saveReorder() {
    if (!viewStore || !reorderProductId) return;
    setError('');
    setMessage('');
    try {
      await api(`/stores/${viewStore}/reorder-policy`, {
        method: 'PUT',
        body: JSON.stringify({
          // trim so Save policy (UuidIdValue product_id) does not 422
          product_id: reorderProductId.trim(),
          reorder_level: Number(reorderLevel) || 0,
          reorder_qty: Number(reorderQty) || 0,
        }),
      });
      setMessage('Reorder policy saved');
      await loadInventory(viewStore);
    } catch (err: any) {
      setError(err.message);
    }
  }

  async function toggleFefo() {
    setError('');
    try {
      const next = !fefoStrict;
      const r = await api('/inventory/settings', {
        method: 'PATCH',
        body: JSON.stringify({ fefo_strict_warehouse: next }),
      });
      setFefoStrict(!!r.data?.fefo_strict_warehouse);
      setMessage(
        next
          ? 'Earliest-expiry batches are now taken only from each warehouse'
          : 'Earliest-expiry batches can come from any warehouse',
      );
    } catch (err: any) {
      setError(err.message);
    }
  }

  async function createTransfer() {
    setError('');
    if (!fromStore.trim() || !toStore.trim()) {
      setError('Select source and destination stores');
      return;
    }
    if (fromStore.trim() === toStore.trim()) {
      setError('Source and destination stores must be different');
      return;
    }
    if (!productId.trim() || Number(qty) <= 0) {
      setError('Select a product and a positive quantity');
      return;
    }
    if (!xferConfirming) {
      setXferConfirming(true);
      return;
    }
    try {
      const r = await api('/stores/transfers', {
        method: 'POST',
        body: JSON.stringify({
          from_store_id: fromStore.trim(),
          to_store_id: toStore.trim(),
          submit: true,
          items: [{ product_id: productId.trim(), quantity: Number(qty) }],
        }),
      });
      setMessage(`Transfer ${r.data.transfer_number} requested`);
      setXferConfirming(false);
      await refresh();
    } catch (err: any) {
      setError(err.message);
    }
  }

  async function act(id: string, action: string) {
    setError('');
    setMessage('');
    if (action === 'reject' || action === 'cancel') {
      const reason = xferRejectReason.trim();
      if (!reason) {
        setError(
          action === 'cancel'
            ? 'Enter a cancel reason before cancelling a store transfer'
            : 'Enter a reject reason before rejecting a store transfer'
        );
        return;
      }
    }
    try {
      const r = await api(`/stores/transfers/${id}/${action}`, {
        method: 'POST',
        body:
          action === 'reject' || action === 'cancel'
            ? JSON.stringify({ reason: xferRejectReason.trim() })
            : undefined,
      });
      if (action === 'reject' || action === 'cancel') {
        setXferRejectReason('');
      }
      setMessage(`${r.data.transfer_number} → ${r.data.status}`);
      await refresh();
      if (viewStore) await loadInventory(viewStore);
    } catch (err: any) {
      setError(err.message);
    }
  }

  const storeName = (id: string) => stores.find((s) => s.id === id)?.name || id;
  const visibleTransfers = managedTransfers.filter((t) =>
    matchesTransferSearch(t, xferSearch, {
      from: storeName(t.from_store_id),
      to: storeName(t.to_store_id),
    }),
  );

  const canCreateStore =
    Boolean(entitlement?.unlimited) ||
    ((entitlement?.stores_remaining ?? 0) > 0 && !entitlement?.over_entitlement);

  // On a phone the tabs are one swipeable row: bring the open one into sight.
  useEffect(() => {
    const on = document.querySelector<HTMLElement>('.ms-tabs > .on');
    const row = on?.parentElement;
    if (on && row && row.scrollWidth > row.clientWidth) {
      row.scrollLeft += on.getBoundingClientRect().left - row.getBoundingClientRect().left - 40;
    }
  }, [msTab, hotelHome]);

  if (hotelHome !== false) {
    return <p className="muted">{hotelHome ? 'Opening dashboard…' : 'Checking account…'}</p>;
  }

  return (
    <div className="work stores-ui-page">
      <PageHeader
        title="Multi-Store"
        subtitle="Your stores, moving stock between them, and the warehouses, branches and departments behind them."
        actions={
          canCreateStore ? (
            <button type="button" className="list-btn-primary" onClick={() => setStoreAddOpen(true)} aria-label="Create store">
              Create store
            </button>
          ) : undefined
        }
      />
      {error && <p className="erp-banner err" role="alert">{error}</p>}
      {message && <p className="erp-banner ok" role="status">{message}</p>}
      <div className="ms-tabs" role="tablist" aria-label="Multi-store sections">
        {MS_TABS.map(([key, label]) => (
          <button key={key} type="button" role="tab" aria-selected={msTab === key} className={msTab === key ? 'on' : ''} onClick={() => setMsTab(key)}>
            {label}
          </button>
        ))}
      </div>
      {msTab === 'stores' ? (
      <section className="ms-section" aria-label="Your stores">
      <h3 id="stores">Your stores</h3>
      <p className="muted">Manager, branch, opening hours and warehouse. Deactivating hides the store from the till and new sales, and keeps its history.</p>
      {entitlement && (
        <div className="ms-usage">
          <p className="ms-usage-line">
            {entitlement.unlimited
              ? `${entitlement.stores_active ?? 0} ${(entitlement.stores_active ?? 0) === 1 ? 'store' : 'stores'} open · your plan has no store limit`
              : `${entitlement.stores_active ?? 0} of ${entitlement.effective_store_limit} stores used · ${entitlement.stores_remaining ?? 0} left`}
          </p>
          {entitlement.over_entitlement ? (
            <p className="login-error" style={{ marginTop: 6 }} role="status">
              More stores are open than your plan allows. Existing stores keep working; you cannot open or
              reactivate another until one is closed or the plan changes.
            </p>
          ) : null}
          <details className="ms-add">
            <summary>Limit stores for this company</summary>
            <div style={{ display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap' }}>
              <label style={{ display: 'flex', gap: 6, alignItems: 'center' }}>
                <span>Most stores this company may open</span>
                <input
                  type="number"
                  min={0}
                  placeholder="No limit"
                  value={storeLimitDraft}
                  onChange={(e) => setStoreLimitDraft(e.target.value)}
                  style={{ width: 120 }}
                  aria-label="Company store allocation"
                />
              </label>
              <button type="button" onClick={saveStoreLimit} aria-label="Save store limit allocation">
                Save limit
              </button>
              <span className="muted" style={{ fontSize: 12 }}>
                Leave blank to allow everything your plan includes
                {entitlement.subscription_store_entitlement != null
                  ? ` (${entitlement.subscription_store_entitlement})`
                  : ''}
                .
              </span>
            </div>
          </details>
        </div>
      )}
      <select
        value={storeManageFilter}
        onChange={(e) => setStoreManageFilter(e.target.value as 'all' | 'active' | 'inactive')}
        title="Filter manage store list by status"
        aria-label="Store status filter"
        style={{ marginBottom: 8 }}
      >
        <option value="all">All statuses</option>
        <option value="active">Active only</option>
        <option value="inactive">Inactive only</option>
      </select>
      <table className="table">
        <thead>
          <tr>
            <th>Code</th>
            <th>Name</th>
            <th>Manager</th>
            <th>Branch</th>
            <th>Address</th>
            <th>Hours</th>
            <th>Status</th>
            <th></th>
          </tr>
        </thead>
        <tbody>
          {managedStores.map((s) => (
            <tr key={s.id}>
              <td>{s.code}</td>
              <td>
                {s.name}
                {s.is_active === false ? ' [inactive]' : ''}
              </td>
              <td>{s.manager_id ? userLabel(s.manager_id) : '—'}</td>
              <td>{s.branch_id ? branchLabel(s.branch_id) : '—'}</td>
              <td>{s.address || '—'}</td>
              <td style={{ maxWidth: 280, fontSize: 13 }}>{summarizeHours(s.operating_hours)}</td>
              <td>{s.is_active === false ? 'Inactive' : 'Active'}</td>
              <td style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                <button type="button" onClick={() => startEditStore(s)} aria-label={`Edit store ${s.id}`}>
                  Edit
                </button>
                <button onClick={() => loadInventory(s.id)} aria-label={`Open inventory reorder for store ${s.id}`}>Inventory / reorder</button>
                {s.is_active === false ? (
                  canCreateStore ? (
                  <button type="button" className="btn-ok" onClick={() => setStoreActive(s.id, true)} aria-label={`Activate store ${s.id}`}>
                    Activate
                  </button>
                  ) : null
                ) : (
                  <button type="button" className="btn-danger" onClick={() => setStoreActive(s.id, false)} aria-label={`Deactivate store ${s.id}`}>
                    Deactivate
                  </button>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>

      {editStoreId && (
        <div className="card" style={{ marginTop: 16, marginBottom: 16 }}>
          <h3>Edit store · {stores.find((s) => s.id === editStoreId)?.code || editStoreId.slice(0, 8)}</h3>
          <div style={{ display: 'grid', gap: 8, maxWidth: 480 }}>
            <input
              value={editName}
              onChange={(e) => setEditName(e.target.value)}
              placeholder="Name"
              aria-label="Edit store name"
              title="Store name"
            />
            <input
              value={editAddress}
              onChange={(e) => setEditAddress(e.target.value)}
              placeholder="Address"
              aria-label="Store address"
            />
            <input
              value={editPhone}
              onChange={(e) => setEditPhone(e.target.value)}
              placeholder="Phone (optional), e.g. +233 24 123 4567"
              aria-label="Store phone"
            />
            <select
              value={editManagerId}
              onChange={(e) => setEditManagerId(e.target.value)}
              aria-label="Edit store manager"
              title="Store manager (optional tenant user)"
            >
              <option value="">No manager</option>
              {users.map((u) => (
                <option key={u.id} value={u.id}>
                  {u.full_name || u.name || u.email || u.id.slice(0, 8)}
                </option>
              ))}
            </select>
            <select
              value={editBranchId}
              onChange={(e) => setEditBranchId(e.target.value)}
              aria-label="Edit store branch"
              title="Store branch (optional)"
            >
              <option value="">No branch</option>
              {branches
                .filter((b) => b.is_active !== false)
                .map((b) => (
                  <option key={b.id} value={b.id}>
                    {b.code} — {b.name}
                  </option>
                ))}
            </select>
            <label className="muted">Operating hours</label>
            <HoursEditor value={editHours} onDay={(day, patch) => setDayHours('edit', day, patch)} />
            <div style={{ display: 'flex', gap: 8 }}>
              <button
                type="button"
                onClick={saveStoreEdit}
                disabled={!editName.trim()}
                aria-label="Save store"
              >
                Save store
              </button>
              <button
                type="button"
                onClick={() => setEditStoreId('')}
                aria-label="Cancel store edit"
              >
                Cancel
              </button>
            </div>
          </div>
        </div>
      )}

      {viewStore && (
        <div className="card" style={{ marginTop: 16 }}>
          <h3>Inventory · {storeName(viewStore)}</h3>
          <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', marginBottom: 12 }}>
            <select
              value={reorderProductId}
              onChange={(e) => setReorderProductId(e.target.value)}
              aria-label="Store reorder product"
            >
              {products.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </select>
            <input
              value={reorderLevel}
              onChange={(e) => setReorderLevel(e.target.value)}
              placeholder="Reorder level"
              aria-label="Store reorder level"
              style={{ width: 110 }}
            />
            <input
              value={reorderQty}
              onChange={(e) => setReorderQty(e.target.value)}
              placeholder="Reorder qty"
              aria-label="Store reorder qty"
              style={{ width: 110 }}
            />
            <button onClick={saveReorder} aria-label="Save store reorder policy">
              Save policy
            </button>
          </div>
          {inventory.length === 0 && <p className="muted">No warehouse stock / policy rows yet</p>}
          <table className="table">
            <thead>
              <tr>
                <th>Product</th>
                <th>SKU</th>
                <th>Qty</th>
                <th>Reorder</th>
                <th>Suggest</th>
                <th>Status</th>
              </tr>
            </thead>
            <tbody>
              {inventory.map((i) => (
                <tr key={i.product_id}>
                  <td>{i.name}</td>
                  <td>{i.sku || '—'}</td>
                  <td>{i.quantity}</td>
                  <td>
                    {i.reorder_level} / {i.reorder_qty}
                  </td>
                  <td>{i.suggested_order_qty ?? '—'}</td>
                  <td>{i.below_reorder ? 'LOW' : 'ok'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      </section>
      ) : null}
        {storeAddOpen ? (
        <FormModal
          title="New store"
          busy={storeBusy}
          dirty={Boolean(code.trim() || name.trim() || address.trim() || phone.trim())}
          onClose={() => setStoreAddOpen(false)}
        >
          <div style={{ display: 'grid', gap: 8 }}>
            <input
              value={code}
              onChange={(e) => setCode(e.target.value)}
              placeholder="Code"
              aria-label="Store code"
              title="Store code"
            />
            <input
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="Name"
              aria-label="Store name"
              title="Store name"
            />
            <input
              value={address}
              onChange={(e) => setAddress(e.target.value)}
              placeholder="Address"
              aria-label="Store address"
            />
            <input
              value={phone}
              onChange={(e) => setPhone(e.target.value)}
              placeholder="Phone (optional), e.g. +233 24 123 4567"
              aria-label="Store phone"
            />
            <select
              value={managerId}
              onChange={(e) => setManagerId(e.target.value)}
              aria-label="Store manager"
              title="Store manager (optional tenant user)"
            >
              <option value="">Manager (optional)</option>
              {users.map((u) => (
                <option key={u.id} value={u.id}>
                  {u.full_name || u.name || u.email || u.id.slice(0, 8)}
                </option>
              ))}
            </select>
            <select
              value={branchId}
              onChange={(e) => setBranchId(e.target.value)}
              aria-label="Store branch"
              title="Store branch (optional)"
            >
              <option value="">Branch (optional)</option>
              {branches
                .filter((b) => b.is_active !== false)
                .map((b) => (
                  <option key={b.id} value={b.id}>
                    {b.code} — {b.name}
                  </option>
                ))}
            </select>
            <label className="muted">Operating hours</label>
            <HoursEditor value={hours} onDay={(day, patch) => setDayHours('create', day, patch)} />
            <button
              onClick={createStore}
              disabled={storeBusy || !code.trim() || !name.trim()}
              aria-label="Create store"
              aria-busy={storeBusy}
            >
              {storeBusy ? 'Creating store…' : 'Create store'}
            </button>
          </div>
        </FormModal>
        ) : null}
      {msTab === 'transfers' ? (
      <section className="ms-section" aria-label="Move stock between stores">
      <h3>Move stock between stores</h3>
        <div className="card">
          <h3>New transfer</h3>
          <div style={{ display: 'grid', gap: 8 }}>
            <select
              value={fromStore}
              onChange={(e) => {
                setXferConfirming(false);
                setFromStore(e.target.value);
              }}
              aria-label="Stock transfer from store"
              title="Source store for inter-store transfer"
            >
              <option value="">From which store?</option>
              {stores
                .filter((s) => s.is_active !== false)
                .map((s) => (
                <option key={s.id} value={s.id}>
                  From: {s.name}
                </option>
              ))}
            </select>
            <select
              value={toStore}
              onChange={(e) => {
                setXferConfirming(false);
                setToStore(e.target.value);
              }}
              aria-label="Stock transfer to store"
              title="Destination store for inter-store transfer"
            >
              <option value="">To which store?</option>
              {stores
                .filter((s) => s.is_active !== false)
                .map((s) => (
                <option key={s.id} value={s.id}>
                  To: {s.name}
                </option>
              ))}
            </select>
            <select
              value={productId}
              onChange={(e) => setProductId(e.target.value)}
              aria-label="Stock transfer product"
            >
              <option value="">Choose a product</option>
              {products
                .filter((p) => p.is_active !== false)
                .map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name} ({p.stock_qty})
                </option>
              ))}
            </select>
            <input
              value={qty}
              onChange={(e) => setQty(e.target.value)}
              placeholder="Qty"
              aria-label="Stock transfer quantity"
            />
            {xferConfirming ? (
              <p className="ms-confirm" role="status">
                Move {qty} × {products.find((p) => p.id === productId)?.name || 'this product'} from{' '}
                {stores.find((s) => s.id === fromStore)?.name || fromStore} to{' '}
                {stores.find((s) => s.id === toStore)?.name || toStore}?
              </p>
            ) : null}
            <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
              {xferConfirming ? (
                <button type="button" onClick={() => setXferConfirming(false)} aria-label="Edit stock transfer before confirm">
                  Back
                </button>
              ) : null}
              <button
                type="button"
                className="btn-primary"
                onClick={createTransfer}
                aria-label="Create and request stock transfer"
              >
                {xferConfirming ? 'Confirm transfer' : 'Request transfer'}
              </button>
            </div>
          </div>
        </div>
      <p className="muted">
        The sending store's manager and the receiving store's manager both approve, then the stock is shipped and received.
      </p>
      <details className="ms-add" style={{ marginBottom: 12 }}>
        <summary>Reject or cancel a transfer</summary>
      <div className="card">
        <label>
          Reject / Cancel reason{' '}
          <input
            value={xferRejectReason}
            onChange={(e) => setXferRejectReason(e.target.value)}
            placeholder="Required before Reject or Cancel"
            title="Required reject/cancel reason"
            aria-label="Stock transfer reject reason"
            style={{ minWidth: 280 }}
          />
        </label>
        <p className="muted" style={{ marginTop: 6 }}>
          Required when you reject or cancel a transfer.
        </p>
      </div>
      </details>
      <div className="cat-toolbar" style={{ display: 'flex', gap: 8, flexWrap: 'wrap', marginBottom: 12 }}>
        <input
          value={xferSearch}
          onChange={(e) => setXferSearch(e.target.value)}
          placeholder="Search reference, store, status"
          aria-label="Search stock transfers"
        />
        <select
          value={xferFromFilter}
          onChange={(e) => setXferFromFilter(e.target.value)}
          aria-label="Filter by from store"
        >
          <option value="">From store</option>
          {stores.map((s) => (
            <option key={s.id} value={s.id}>
              {s.name}
            </option>
          ))}
        </select>
        <select
          value={xferToFilter}
          onChange={(e) => setXferToFilter(e.target.value)}
          aria-label="Filter by to store"
        >
          <option value="">To store</option>
          {stores.map((s) => (
            <option key={`to-${s.id}`} value={s.id}>
              {s.name}
            </option>
          ))}
        </select>
      <select
        value={transferManageFilter}
        onChange={(e) =>
          setTransferManageFilter(
            e.target.value as
              | 'all'
              | 'draft'
              | 'requested'
              | 'in_transit'
              | 'received'
              | 'cancelled'
          )
        }
        title="Filter stock transfer list by status"
        aria-label="Stock transfer status filter"
        style={{ marginBottom: 12 }}
      >
        <option value="all">All statuses</option>
        <option value="draft">Draft only</option>
        <option value="requested">Requested only</option>
        <option value="in_transit">In transit only</option>
        <option value="received">Received only</option>
        <option value="cancelled">Cancelled only</option>
      </select>
      </div>
      <table className="table">
        <thead>
          <tr>
            <th>From store</th>
            <th>To store</th>
            <th>Products</th>
            <th>Qty</th>
            <th>Reference</th>
            <th>Date</th>
            <th>Status</th>
            <th>Approval</th>
            <th>Actions</th>
          </tr>
        </thead>
        <tbody>
          {visibleTransfers.map((t) => (
            <tr key={t.id}>
              <td>{storeName(t.from_store_id)}</td>
              <td>{storeName(t.to_store_id)}</td>
              <td>{transferProductCount(t)}</td>
              <td>{transferQtyTotal(t)}</td>
              <td>{t.transfer_number}</td>
              <td>{formatTransferDate(t.created_at)}</td>
              <td>
                <span className={`xfer-status xfer-status--${t.status || 'draft'}`}>{t.status}</span>
              </td>
              <td>
                {t.status === 'requested'
                  ? t.fully_approved
                    ? 'Ready to ship'
                    : t.awaiting_approval === 'dest'
                      ? 'Awaiting dest'
                      : 'Awaiting source'
                  : '—'}
              </td>
              <td style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                {t.status === 'draft' && (
                  <button type="button" className="btn-ok" onClick={() => act(t.id, 'submit')} aria-label={`Submit stock transfer ${t.id}`}>
                    Submit
                  </button>
                )}
                {t.status === 'requested' && !t.fully_approved && (
                  <>
                    <button type="button" className="btn-ok" onClick={() => act(t.id, 'approve')} aria-label={`Approve stock transfer ${t.id}`}>
                      Approve {t.awaiting_approval === 'dest' ? 'dest' : 'source'}
                    </button>
                    <button
                      type="button"
                      className="btn-danger"
                      onClick={() => act(t.id, 'reject')}
                      aria-label={`Reject stock transfer ${t.id}`}
                    >
                      Reject
                    </button>
                  </>
                )}
                {t.can_ship && (
                  <button type="button" className="btn-ok" onClick={() => act(t.id, 'ship')} aria-label={`Ship stock transfer ${t.id}`}>
                    Ship
                  </button>
                )}
                {t.status === 'in_transit' && (
                  <button type="button" className="btn-ok" onClick={() => act(t.id, 'receive')} aria-label={`Receive stock transfer ${t.id}`}>
                    Receive
                  </button>
                )}
                {['draft', 'requested', 'in_transit'].includes(t.status) && (
                  <button type="button" className="btn-danger" onClick={() => act(t.id, 'cancel')} aria-label={`Cancel stock transfer ${t.id}`}>
                    Cancel
                  </button>
                )}
              </td>
            </tr>
          ))}
          {visibleTransfers.length === 0 && (
            <tr>
              <td colSpan={9} className="muted">
                {transfers.length === 0
                  ? 'No transfers yet'
                  : 'No stock transfers for this filter'}
              </td>
            </tr>
          )}
        </tbody>
      </table>
      </section>
      ) : null}
      {msTab === 'warehouses' ? (
      <section className="ms-section" aria-label="Warehouses">
      <h3>Warehouses</h3>
      <p className="muted">
        Type, manager, address and capacity. Deactivating hides the warehouse from new stock
        movements and keeps its history.
      </p>
      <select
        value={warehouseManageFilter}
        onChange={(e) => setWarehouseManageFilter(e.target.value as 'all' | 'active' | 'inactive')}
        title="Filter manage warehouse list by status"
        aria-label="Warehouse status filter"
        style={{ marginBottom: 8 }}
      >
        <option value="all">All statuses</option>
        <option value="active">Active only</option>
        <option value="inactive">Inactive only</option>
      </select>
      <table className="table" style={{ marginBottom: 24 }}>
        <thead>
          <tr>
            <th>Code</th>
            <th>Name</th>
            <th>Type</th>
            <th>Manager</th>
            <th>Address</th>
            <th>Capacity</th>
            <th>Status</th>
            <th></th>
          </tr>
        </thead>
        <tbody>
          {managedWarehouses.map((w) => (
            <tr key={w.id}>
              <td>{w.code}</td>
              <td>
                {w.name}
                {w.is_active === false ? ' [inactive]' : ''}
              </td>
              <td>{w.warehouse_type || 'retail'}</td>
              <td>{w.manager_id ? userLabel(w.manager_id) : '—'}</td>
              <td>{w.address || '—'}</td>
              <td>{w.capacity != null ? w.capacity : '—'}</td>
              <td>{w.is_active === false ? 'Inactive' : 'Active'}</td>
              <td style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                <button type="button" onClick={() => startEditWarehouse(w)} aria-label={`Edit warehouse ${w.id}`}>
                  Edit
                </button>
                {w.is_active === false ? (
                  <button
                    type="button"
                    className="btn-ok"
                    onClick={() => setWarehouseActive(w.id, true)}
                    aria-label={`Activate warehouse ${w.id}`}
                  >
                    Activate
                  </button>
                ) : (
                  <button
                    type="button"
                    className="btn-danger"
                    onClick={() => setWarehouseActive(w.id, false)}
                    aria-label={`Deactivate warehouse ${w.id}`}
                  >
                    Deactivate
                  </button>
                )}
              </td>
            </tr>
          ))}
          {managedWarehouses.length === 0 && (
            <tr>
              <td colSpan={8} className="muted">
                No warehouses yet
              </td>
            </tr>
          )}
        </tbody>
      </table>
        <details className="ms-add" open={editWhId ? true : undefined}>
          <summary>Add a warehouse</summary>
        <div className="card">
          <h3>{editWhId ? 'Edit warehouse' : 'New warehouse'}</h3>
          <div style={{ display: 'grid', gap: 8 }}>
            <input
              value={whCode}
              onChange={(e) => setWhCode(e.target.value)}
              placeholder="Code"
              aria-label="Warehouse code"
              title="Warehouse code"
              disabled={!!editWhId}
            />
            <input
              value={whName}
              onChange={(e) => setWhName(e.target.value)}
              placeholder="Name"
              aria-label={editWhId ? 'Edit warehouse name' : 'Warehouse name'}
              title="Warehouse name"
            />
            <select
              value={whType}
              onChange={(e) => setWhType(e.target.value)}
              aria-label="Warehouse type"
              title="Warehouse type"
            >
              <option value="retail">Retail</option>
              <option value="bulk">Bulk</option>
              <option value="cold_storage">Cold storage</option>
              <option value="other">Other</option>
            </select>
            <input
              value={whAddress}
              onChange={(e) => setWhAddress(e.target.value)}
              placeholder="Address"
              aria-label="Warehouse address"
            />
            <input
              value={whCapacity}
              onChange={(e) => setWhCapacity(e.target.value)}
              placeholder="Capacity (optional)"
              aria-label="Warehouse capacity"
            />
            <select
              value={whManagerId}
              onChange={(e) => setWhManagerId(e.target.value)}
              aria-label={editWhId ? 'Edit warehouse manager' : 'Warehouse manager'}
              title="Warehouse manager (optional tenant user)"
            >
              <option value="">Manager (optional)</option>
              {users.map((u) => (
                <option key={u.id} value={u.id}>
                  {u.full_name || u.name || u.email || u.id.slice(0, 8)}
                </option>
              ))}
            </select>
            <select
              value={whStoreId}
              onChange={(e) => setWhStoreId(e.target.value)}
              aria-label={editWhId ? 'Edit warehouse store' : 'Warehouse store'}
              title="Linked store (optional)"
            >
              <option value="">Linked store (optional)</option>
              {stores
                .filter((s) => s.is_active !== false)
                .map((s) => (
                <option key={s.id} value={s.id}>
                  {s.code} — {s.name}
                </option>
              ))}
            </select>
            {editWhId ? (
              <div style={{ display: 'flex', gap: 8 }}>
                <button type="button" onClick={saveWarehouseEdit} disabled={!whName.trim()} aria-label="Save warehouse">
                  Save warehouse
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setEditWhId('');
                    setWhCode('');
                    setWhName('');
                    setWhType('retail');
                    setWhAddress('');
                    setWhCapacity('');
                    setWhManagerId('');
                    setWhStoreId('');
                  }}
                  aria-label="Cancel warehouse edit"
                >
                  Cancel
                </button>
              </div>
            ) : (
              <button
                type="button"
                onClick={createWarehouse}
                disabled={!whCode.trim() || !whName.trim()}
                aria-label="Create warehouse"
              >
                Create warehouse
              </button>
            )}
          </div>
        </div>
        </details>
      </section>
      ) : null}
      {msTab === 'branches' ? (
      <section className="ms-section" aria-label="Branches">
      <h3 id="branches">Branches</h3>
      <p className="muted">Code, manager, address and contact. Deactivating keeps the history.</p>
      <select
        value={branchManageFilter}
        onChange={(e) => setBranchManageFilter(e.target.value as 'all' | 'active' | 'inactive')}
        title="Filter manage branch list by status"
        aria-label="Branch status filter"
        style={{ marginBottom: 8 }}
      >
        <option value="all">All statuses</option>
        <option value="active">Active only</option>
        <option value="inactive">Inactive only</option>
      </select>
      <table className="table" style={{ marginBottom: 24 }}>
        <thead>
          <tr>
            <th>Code</th>
            <th>Name</th>
            <th>Manager</th>
            <th>Phone</th>
            <th>Email</th>
            <th>Address</th>
            <th>Status</th>
            <th></th>
          </tr>
        </thead>
        <tbody>
          {managedBranches.map((b) => (
            <tr key={b.id}>
              <td>{b.code}</td>
              <td>{b.name}</td>
              <td>{b.manager_id ? userLabel(b.manager_id) : '—'}</td>
              <td>{b.phone || '—'}</td>
              <td>{b.email || '—'}</td>
              <td>{b.address || '—'}</td>
              <td>{b.is_active === false ? 'Inactive' : 'Active'}</td>
              <td style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                <span style={{ display: canManageOrg ? 'contents' : 'none' }}>
                <button type="button" onClick={() => startEditBranch(b)} aria-label={`Edit branch ${b.id}`}>
                  Edit
                </button>
                {b.is_active === false ? (
                  <button type="button" className="btn-ok" onClick={() => setBranchActive(b.id, true)} aria-label={`Reactivate branch ${b.id}`}>
                    Reactivate
                  </button>
                ) : (
                  <button type="button" className="btn-danger" onClick={() => setBranchActive(b.id, false)} aria-label={`Deactivate branch ${b.id}`}>
                    Deactivate
                  </button>
                )}
                </span>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
        <details className="ms-add" style={canManageOrg ? undefined : { display: 'none' }} open={editBrId ? true : undefined}>
          <summary>Add a branch</summary>
        <div className="card">
          <h3>{editBrId ? 'Edit branch' : 'New branch'}</h3>
          <div style={{ display: 'grid', gap: 8 }}>
            <input
              value={brCode}
              onChange={(e) => setBrCode(e.target.value)}
              placeholder="Code"
              aria-label="Branch code"
              title="Branch code"
              disabled={!!editBrId}
            />
            <input
              value={brName}
              onChange={(e) => setBrName(e.target.value)}
              placeholder="Name"
              aria-label={editBrId ? 'Edit branch name' : 'Branch name'}
              title="Branch name"
            />
            <input
              value={brAddress}
              onChange={(e) => setBrAddress(e.target.value)}
              placeholder="Address"
              aria-label="Branch address"
            />
            <input
              value={brPhone}
              onChange={(e) => setBrPhone(e.target.value)}
              placeholder="Phone (optional), e.g. +233 24 123 4567"
              aria-label="Branch phone"
            />
            <input
              value={brEmail}
              onChange={(e) => setBrEmail(e.target.value)}
              placeholder="Email"
              aria-label="Branch email"
            />
            <select
              value={brManagerId}
              onChange={(e) => setBrManagerId(e.target.value)}
              aria-label={editBrId ? 'Edit branch manager' : 'Branch manager'}
              title="Branch manager (optional tenant user)"
            >
              <option value="">Manager (optional)</option>
              {users.map((u) => (
                <option key={u.id} value={u.id}>
                  {u.full_name || u.name || u.email || u.id.slice(0, 8)}
                </option>
              ))}
            </select>
            {editBrId ? (
              <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
                <button type="button" onClick={saveBranchEdit} disabled={!brName.trim()} aria-label="Save branch">
                  Save branch
                </button>
                <button type="button" onClick={resetBranchForm} aria-label="Cancel branch edit">
                  Cancel
                </button>
              </div>
            ) : (
              <button
                type="button"
                onClick={createBranch}
                disabled={!brCode.trim() || !brName.trim()}
                aria-label="Create branch"
              >
                Create branch
              </button>
            )}
          </div>
        </div>
        </details>
      </section>
      ) : null}
      {msTab === 'departments' ? (
      <section className="ms-section" aria-label="Departments">
      <h3>Departments</h3>
      <p className="muted">Code, branch (optional) and department head. Deactivating keeps the history.</p>
      <select
        value={departmentManageFilter}
        onChange={(e) => setDepartmentManageFilter(e.target.value as 'all' | 'active' | 'inactive')}
        title="Filter manage department list by status"
        aria-label="Department status filter"
        style={{ marginBottom: 8 }}
      >
        <option value="all">All statuses</option>
        <option value="active">Active only</option>
        <option value="inactive">Inactive only</option>
      </select>
      <table className="table" style={{ marginBottom: 24 }}>
        <thead>
          <tr>
            <th>Code</th>
            <th>Name</th>
            <th>Branch</th>
            <th>Head</th>
            <th>Status</th>
            <th></th>
          </tr>
        </thead>
        <tbody>
          {managedDepartments.map((d) => (
            <tr key={d.id}>
              <td>{d.code}</td>
              <td>{d.name}</td>
              <td>{d.branch_id ? branchLabel(d.branch_id) : '—'}</td>
              <td>{d.head_user_id ? userLabel(d.head_user_id) : '—'}</td>
              <td>{d.is_active === false ? 'Inactive' : 'Active'}</td>
              <td style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                <span style={{ display: canManageOrg ? 'contents' : 'none' }}>
                <button type="button" onClick={() => startEditDepartment(d)} aria-label={`Edit department ${d.id}`}>
                  Edit
                </button>
                {d.is_active === false ? (
                  <button
                    type="button"
                    className="btn-ok"
                    onClick={() => setDepartmentActive(d.id, true)}
                    aria-label={`Reactivate department ${d.id}`}
                  >
                    Reactivate
                  </button>
                ) : (
                  <button
                    type="button"
                    className="btn-danger"
                    onClick={() => setDepartmentActive(d.id, false)}
                    aria-label={`Deactivate department ${d.id}`}
                  >
                    Deactivate
                  </button>
                )}
                </span>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
        <details className="ms-add" style={canManageOrg ? undefined : { display: 'none' }} open={editDeptId ? true : undefined}>
          <summary>Add a department</summary>
        <div className="card">
          <h3>{editDeptId ? 'Edit department' : 'New department'}</h3>
          <div style={{ display: 'grid', gap: 8 }}>
            <input
              value={deptCode}
              onChange={(e) => setDeptCode(e.target.value)}
              placeholder="Code"
              aria-label="Department code"
              title="Department code"
              disabled={!!editDeptId}
            />
            <input
              value={deptName}
              onChange={(e) => setDeptName(e.target.value)}
              placeholder="Name (e.g. Sales)"
              aria-label={editDeptId ? 'Edit department name' : 'Department name'}
              title="Department name"
            />
            <select
              value={deptBranchId}
              onChange={(e) => setDeptBranchId(e.target.value)}
              aria-label={editDeptId ? 'Edit department branch' : 'Department branch'}
              title="Department branch (optional)"
            >
              <option value="">Branch (optional)</option>
              {branches
                .filter((b) => b.is_active !== false)
                .map((b) => (
                  <option key={b.id} value={b.id}>
                    {b.code} — {b.name}
                  </option>
                ))}
            </select>
            <select
              value={deptHeadId}
              onChange={(e) => setDeptHeadId(e.target.value)}
              aria-label={editDeptId ? 'Edit department head' : 'Department head'}
              title="Department head (optional tenant user)"
            >
              <option value="">Department head (optional)</option>
              {users.map((u) => (
                <option key={u.id} value={u.id}>
                  {u.full_name || u.name || u.email || u.id.slice(0, 8)}
                </option>
              ))}
            </select>
            {editDeptId ? (
              <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
                <button type="button" onClick={saveDepartmentEdit} disabled={!deptName.trim()} aria-label="Save department">
                  Save department
                </button>
                <button type="button" onClick={resetDeptForm} aria-label="Cancel department edit">
                  Cancel
                </button>
              </div>
            ) : (
              <button
                type="button"
                onClick={createDepartment}
                disabled={deptBusy || !deptName.trim()}
                aria-label="Create department"
              >
                {deptBusy ? 'Saving…' : 'Create department'}
              </button>
            )}
          </div>
        </div>
        </details>
      </section>
      ) : null}
      {msTab === 'settings' ? (
      <details className="page-settings ms-settings" open>
        <summary>Store settings: expiry-first selling and cash drawer</summary>
        <div className="ms-settings-body">
      <div className="card">
        <label className="muted">
          <input type="checkbox" checked={fefoStrict} onChange={() => toggleFefo()} aria-label="FEFO strict warehouse" /> Sell
          earliest-expiry batches from the same warehouse only (FEFO)
        </label>
      </div>
        <div className="card">
          <h3>Cash drawer</h3>
          <div className="ms-drawer-fields" style={{ display: 'grid', gap: 8 }}>
            <select
              value={drawerStoreId}
              onChange={(e) => {
                const id = e.target.value;
                setDrawerStoreId(id);
                const s = stores.find((x) => x.id === id);
                if (s) {
                  setDrawerMode(s.drawer_mode || 'none');
                  setDrawerHost(s.drawer_host || '');
                  setDrawerPort(String(s.drawer_port || 9100));
                  setDrawerOnCash(s.drawer_open_on_cash !== false);
                }
              }}
              aria-label="Cash drawer store"
              title="Store for cash drawer settings"
            >
              {stores
                .filter((s) => s.is_active !== false)
                .map((s) => (
                <option key={s.id} value={s.id}>
                  {s.name} ({s.drawer_mode || 'none'})
                </option>
              ))}
            </select>
            <select
              value={drawerMode}
              onChange={(e) => setDrawerMode(e.target.value)}
              aria-label="Cash drawer mode"
            >
              <option value="none">none (disabled)</option>
              <option value="mock">mock (log pulse)</option>
              <option value="network">network (ESC/POS TCP)</option>
              <option value="browser_bridge">browser_bridge (return kick bytes)</option>
            </select>
            {drawerMode === 'network' && (
              <>
                <input
                  value={drawerHost}
                  onChange={(e) => setDrawerHost(e.target.value)}
                  placeholder="Host (e.g. 127.0.0.1)"
                  aria-label="Cash drawer host"
                />
                <input
                  value={drawerPort}
                  onChange={(e) => setDrawerPort(e.target.value)}
                  placeholder="Port (9100)"
                  aria-label="Cash drawer port"
                />
              </>
            )}
            <label>
              <input
                type="checkbox"
                aria-label="Cash drawer open on cash sale"
                checked={drawerOnCash}
                onChange={(e) => setDrawerOnCash(e.target.checked)}
              />{' '}
              Open on cash POS sales
            </label>
            <button
              onClick={saveDrawerSettings}
              disabled={!drawerStoreId}
              aria-label="Save drawer settings"
            >
              Save drawer settings
            </button>
          </div>
        </div>
        </div>
      </details>
      ) : null}
    </div>
  );
}
