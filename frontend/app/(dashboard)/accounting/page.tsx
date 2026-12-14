'use client';

import { useEffect, useMemo, useState } from 'react';
import AttachmentPreview from '../../../components/AttachmentPreview';
import BooksHealthPanel from '../../../components/BooksHealthPanel';
import FormModal from '../../../components/FormModal';
import { ApprovalAsk, ApprovalQueue, SendForApproval, approvalAsk } from '../../../components/Approvals';
import PageHeader from '../../../components/PageHeader';
import { api } from '../../../lib/api';
import { hideIfLocked } from '../../../lib/packageLocks';
import { normalizeIndustry } from '../../../lib/industries';
import { getMe } from '../../../lib/meCache';
import { isHotelIndustry } from '../../../lib/tenantNav';
import { downloadAttachment, uploadAttachment } from '../../../lib/attachments';
import { createPaintGet } from '../../../lib/prefetchCache';
import { currencySign, formatWhen, plainLabel } from '../../../lib/format';
import { AmountField } from '../../../components/AmountField';
import { useStoreContext } from '../../../lib/storeContext';
import { useCompanyFormat } from '../../../lib/useCompanyFormat';

function fmtMoney(n: number, currency?: string) {
  const v = Number(n);
  if (!Number.isFinite(v)) return '—';
  const body = v.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  return `${currencySign(currency)} ${body}`;
}

const JOURNAL_SOURCE_LABEL: Record<string, string> = {
  manual: 'Manual journal',
  expense: 'Expense',
  sales_invoice: 'Sales invoice',
  sales_return: 'Sales return',
  sales_return_refund: 'Sales refund',
  customer_payment: 'Customer repayment',
  supplier_payment: 'Supplier payment',
  purchase_invoice: 'Supplier bill',
  purchase_invoice_cancel: 'Bill cancelled',
  purchase_return: 'Purchase return',
  grn: 'Goods received',
  opening_stock: 'Opening stock',
  pos_sale: 'POS sale',
};

function journalSourceLabel(sourceType?: string | null, hotel = false, restaurant = false) {
  const key = String(sourceType || 'manual').toLowerCase();
  if (hotel && key === 'opening_stock') return 'Opening supplies';
  if (hotel && key === 'grn') return 'Supplies received';
  if (hotel && key === 'pos_sale') return 'Shop till sale';
  if (hotel && key === 'sales_invoice') return 'Checkout invoice';
  if (restaurant && key === 'opening_stock') return 'Opening ingredients';
  if (restaurant && key === 'grn') return 'Stock received';
  if (restaurant && key === 'pos_sale') return 'Restaurant till sale';
  if (restaurant && key === 'sales_invoice') return 'Restaurant bill';
  if (JOURNAL_SOURCE_LABEL[key]) return JOURNAL_SOURCE_LABEL[key];
  const plain = key.replace(/_/g, ' ');
  return plain.charAt(0).toUpperCase() + plain.slice(1);
}

function fieldErrorsFromDetail(detail: unknown): Record<string, string> {
  const fields: Record<string, string> = {};
  if (Array.isArray(detail)) {
    for (const item of detail) {
      if (!item || typeof item !== 'object') continue;
      const rec = item as { loc?: unknown; msg?: unknown; message?: unknown };
      const loc = Array.isArray(rec.loc) ? rec.loc : [];
      const field = loc.find((x) => typeof x === 'string' && x !== 'body' && x !== 'query');
      const msg = typeof rec.msg === 'string' ? rec.msg : typeof rec.message === 'string' ? rec.message : '';
      if (typeof field === 'string' && msg) fields[field] = msg.replace(/^Value error,\s*/i, '');
    }
  } else if (detail && typeof detail === 'object') {
    for (const [key, val] of Object.entries(detail as Record<string, unknown>)) {
      if (typeof val === 'string' && key !== 'msg' && key !== 'message') fields[key] = val;
    }
  }
  return fields;
}

function journalSourceHref(sourceType?: string | null): string | null {
  switch (String(sourceType || '').toLowerCase()) {
    case 'expense':
      return '/expenses';
    case 'sales_invoice':
    case 'sales_return':
    case 'sales_return_refund':
      return '/sales';
    case 'customer_payment':
      return '/credit?kind=receivable';
    case 'supplier_payment':
    case 'purchase_invoice':
    case 'purchase_invoice_cancel':
    case 'purchase_return':
    case 'grn':
      return '/purchasing';
    case 'pos_sale':
      return '/pos';
    default:
      return null;
  }
}

type Tab = 'overview' | 'ledger' | 'cash' | 'reconcile' | 'cheques' | 'health';

export default function Page() {
  const currency = '';
  const [hotelOps, setHotelOps] = useState(false);
  const [restaurantOps, setRestaurantOps] = useState(false);
  const [tab, setTab] = useState<Tab>('overview');
  useEffect(() => {
    getMe()
      .then((r) => {
        setHotelOps(isHotelIndustry(r.data?.industry));
        setRestaurantOps(normalizeIndustry(r.data?.industry) === 'restaurant');
      })
      .catch(() => undefined);
  }, []);
  const [journalPrefix, setJournalPrefix] = useState('');
  const [journalNext, setJournalNext] = useState('');
  const [xferNumPrefix, setXferNumPrefix] = useState('');
  const [xferNumNext, setXferNumNext] = useState('');
  const [accounts, setAccounts] = useState<any[]>([]);
  const [accountManageFilter, setAccountManageFilter] = useState<'all' | 'active' | 'inactive'>('all');
  const [liquid, setLiquid] = useState<any[]>([]);
  const [journals, setJournals] = useState<any[]>([]);
  const [journalManageFilter, setJournalManageFilter] = useState<'all' | 'posted' | 'unposted'>(
    'all'
  );
  const [transfers, setTransfers] = useState<any[]>([]);
  const [trial, setTrial] = useState<any>(null);
  const [pnl, setPnl] = useState<any>(null);
  const [statements, setStatements] = useState<any[]>([]);
  const [statementManageFilter, setStatementManageFilter] = useState<
    'all' | 'draft' | 'in_progress' | 'reconciled'
  >('all');
  const [selected, setSelected] = useState<any>(null);
  const [cheques, setCheques] = useState<any[]>([]);
  const [chequeDirection, setChequeDirection] = useState('');
  const [chequeStatus, setChequeStatus] = useState('');
  const [chequeActionReason, setChequeActionReason] = useState('');
  const [unpostReason, setUnpostReason] = useState('');
  const [error, setError] = useState('');
  const [attachPreview, setAttachPreview] = useState<{ apiPath: string; title: string } | null>(null);
  type ManualLine = { account_id: string; debit: string; credit: string; description: string };
  const emptyManualLine = (): ManualLine => ({
    account_id: '',
    debit: '',
    credit: '',
    description: '',
  });
  const [manualLines, setManualLines] = useState<ManualLine[]>([emptyManualLine(), emptyManualLine()]);
  const [description, setDescription] = useState('Manual adjusting entry');
  const [journalRef, setJournalRef] = useState('');
  const [entryDate, setEntryDate] = useState('');
  const [message, setMessage] = useState('');
  const [reconAccountId, setReconAccountId] = useState('');
  const [opening, setOpening] = useState('0');
  const [closing, setClosing] = useState('0');
  const [lineAmount, setLineAmount] = useState('100');
  const [lineDesc, setLineDesc] = useState('Deposit');
  const [lineExternalRef, setLineExternalRef] = useState('');
  const [stmtNotes, setStmtNotes] = useState('');
  const [stmtDate, setStmtDate] = useState(() => new Date().toISOString().slice(0, 10));
  const [lineTxnDate, setLineTxnDate] = useState(() => new Date().toISOString().slice(0, 10));
  const [pickBank, setPickBank] = useState<string[]>([]);
  const [pickBook, setPickBook] = useState<string[]>([]);
  const [clearGroupNotes, setClearGroupNotes] = useState('');
  const [importFile, setImportFile] = useState<File | null>(null);
  const [connections, setConnections] = useState<any[]>([]);
  const [connectionManageFilter, setConnectionManageFilter] = useState<'all' | 'active' | 'inactive'>('all');
  const [connName, setConnName] = useState('Operating account feed');
  const [connProvider, setConnProvider] = useState('mock');
  const [connFeedUrl, setConnFeedUrl] = useState('');
  const [connAccessToken, setConnAccessToken] = useState('');
  const [connExtId, setConnExtId] = useState('demo-acct-1');
  const [xferKind, setXferKind] = useState('transfer');
  const [xferKindManageFilter, setXferKindManageFilter] = useState<
    'all' | 'transfer' | 'deposit' | 'withdrawal'
  >('all');
  const [xferFrom, setXferFrom] = useState('');
  const [xferTo, setXferTo] = useState('');
  const [xferAmount, setXferAmount] = useState('100');
  const [xferRef, setXferRef] = useState('');
  const [xferNotes, setXferNotes] = useState('');
  const [newAcctCode, setNewAcctCode] = useState('');
  const [newAcctName, setNewAcctName] = useState('');
  const [newAcctKind, setNewAcctKind] = useState('cash');
  const [newAcctType, setNewAcctType] = useState('asset');
  const [newAcctParent, setNewAcctParent] = useState('');
  const [newBankName, setNewBankName] = useState('');
  const [newAcctNumber, setNewAcctNumber] = useState('');
  const [newBankBranch, setNewBankBranch] = useState('');
  const [acctFormOpen, setAcctFormOpen] = useState(false);
  const [acctSaveBusy, setAcctSaveBusy] = useState(false);
  const [acctFieldErrors, setAcctFieldErrors] = useState<Record<string, string>>({});
  const [loading, setLoading] = useState(true);
  const [coaOpenAccountId, setCoaOpenAccountId] = useState('');
  const [coaOpenAmount, setCoaOpenAmount] = useState('0');
  const [coaOpenLines, setCoaOpenLines] = useState<
    { id: string; code: string; amount: string }[]
  >([]);
  const [coaOpenRef, setCoaOpenRef] = useState('');
  const [coaOpenNotes, setCoaOpenNotes] = useState('');
  const [coaOpenStatus, setCoaOpenStatus] = useState<any>(null);
  const [editAcctId, setEditAcctId] = useState('');
  const [editAcctName, setEditAcctName] = useState('');
  const [pnlFrom, setPnlFrom] = useState('');
  const [pnlTo, setPnlTo] = useState('');
  const { storeId: headerStoreId, stores: ctxStores } = useStoreContext();
  const [pnlStoreId, setPnlStoreId] = useState('');
  const [pnlBranchId, setPnlBranchId] = useState('');
  const [stores, setStores] = useState<any[]>([]);
  const [branches, setBranches] = useState<any[]>([]);
  const storeOptions = (ctxStores.length ? ctxStores : stores).filter((s: any) => s?.is_active !== false);
  const [period, setPeriod] = useState<any>(null);
  const [closeThrough, setCloseThrough] = useState('');
  const [periodReason, setPeriodReason] = useState('');
  const [tbAsOf, setTbAsOf] = useState('');
  const [balanceSheet, setBalanceSheet] = useState<any>(null);
  const [cashFlow, setCashFlow] = useState<any>(null);
  /** OpenAPI: omit | prior_period | prior_year (blank → no compare). */
  const [bsCompare, setBsCompare] = useState('');
  const [arAging, setArAging] = useState<any>(null);
  const [apAging, setApAging] = useState<any>(null);
  const [journalBusy, setJournalBusy] = useState(false);

  function pnlQuery() {
    const params = new URLSearchParams();
    if (pnlFrom) params.set('from_date', pnlFrom);
    if (pnlTo) params.set('to_date', pnlTo);
    // Prefer local P&L store filter; fall back to header store context.
    // trim so P&L (UuidIdValue Query store_id/branch_id) do not 422
    const storeTrim = (pnlStoreId.trim() || headerStoreId.trim());
    const branchTrim = pnlBranchId.trim();
    if (storeTrim) params.set('store_id', storeTrim);
    if (branchTrim) params.set('branch_id', branchTrim);
    const s = params.toString();
    return s ? `?${s}` : '';
  }

  function trialQuery(asOf?: string) {
    const params = new URLSearchParams();
    if (asOf) params.set('as_of', asOf);
    // Header store scopes trial balance when set (same as P&L fallback).
    const storeTrim = headerStoreId.trim();
    if (storeTrim) params.set('store_id', storeTrim);
    const s = params.toString();
    return s ? `?${s}` : '';
  }

  async function loadPnl() {
    const p = await api(`/accounting/profit-loss${pnlQuery()}`);
    setPnl(p.data);
  }

  async function loadTrial() {
    const t = await api(`/accounting/trial-balance${trialQuery(tbAsOf)}`);
    setTrial(t.data);
  }

  function balanceSheetQuery() {
    const params = new URLSearchParams();
    if (tbAsOf) params.set('as_of', tbAsOf);
    if (bsCompare === 'prior_period' || bsCompare === 'prior_year') params.set('compare', bsCompare);
    // Header store scopes balance sheet when set (same as trial balance).
    // trim so BS (UuidIdValue Query store_id/branch_id) do not 422
    const storeTrim = headerStoreId.trim();
    const branchTrim = pnlBranchId.trim();
    if (storeTrim) params.set('store_id', storeTrim);
    if (branchTrim) params.set('branch_id', branchTrim);
    const s = params.toString();
    return s ? `?${s}` : '';
  }

  function cashFlowQuery() {
    // Same date + location filters as P&L (reports cash-flow API).
    return pnlQuery();
  }

  async function loadBalanceSheet() {
    try {
      const b = await api(`/accounting/balance-sheet${balanceSheetQuery()}`);
      setBalanceSheet(b.data);
    } catch {
      setBalanceSheet(null);
    }
  }

  async function loadCashFlow() {
    // Soft-fail when reports module / reports:read is unavailable.
    try {
      const c = await api(`/reports/cash-flow${cashFlowQuery()}`);
      setCashFlow(c.data);
    } catch {
      setCashFlow(null);
    }
  }

  async function loadCheques(direction = chequeDirection, status = chequeStatus) {
    const params = new URLSearchParams();
    if (direction) params.set('direction', direction);
    if (status) params.set('status', status);
    const q = params.toString();
    const chq = await api(`/accounting/cheques${q ? `?${q}` : ''}`);
    setCheques(chq.data || []);
  }

  const paintGet = useMemo(() => createPaintGet(), []);

  async function refresh() {
    const get = paintGet.get;
    const [a, j, t, p, liq, stmts, conns, xfers, openSt, st, br, per, ar, ap] = await Promise.all([
      get('/accounting/accounts'),
      get('/accounting/journal-entries'),
      get(`/accounting/trial-balance${trialQuery()}`),
      get(`/accounting/profit-loss${pnlQuery()}`),
      get('/accounting/liquid-accounts'),
      get('/accounting/bank-statements'),
      get('/accounting/bank-connections').catch(() => ({ data: [] })),
      get('/accounting/transfers').catch(() => ({ data: [] })),
      get('/accounting/opening-balances').catch(() => ({ data: null })),
      get('/stores').catch(() => ({ data: [] })),
      get('/branches').catch(() => ({ data: [] })),
      get('/accounting/period').catch(() => ({ data: null })),
      get('/credit/aging?kind=receivable').catch(() => ({ data: null })),
      get('/credit/aging?kind=payable').catch(() => ({ data: null })),
    ]);
    paintGet.done();
    setAccounts(a.data || []);
    setCoaOpenAccountId((prev) => {
      if (prev) return prev;
      const list = a.data || [];
      const cash = list.find((x: any) => x.code === '1000') || list.find((x: any) => x.is_active !== false);
      return cash?.id || '';
    });
    setJournals(j.data || []);
    setTrial(t.data);
    setPnl(p.data);
    setLiquid(liq.data || []);
    setStatements(stmts.data || []);
    await loadCheques();
    setConnections(conns.data || []);
    setTransfers(xfers.data || []);
    setCoaOpenStatus(openSt.data || null);
    setStores(st.data || []);
    setBranches(br.data || []);
    setPeriod(per.data || null);
    setArAging(ar.data || null);
    setApAging(ap.data || null);
    if (!closeThrough && per.data?.books_closed_through) {
      setCloseThrough(per.data.books_closed_through);
    }
    if (!reconAccountId && liq.data?.length) setReconAccountId(liq.data[0].id);
    if (!xferFrom && liq.data?.length) setXferFrom(liq.data[0].id);
    if (!xferTo && liq.data?.length > 1) setXferTo(liq.data[1].id);
    else if (!xferTo && liq.data?.length) setXferTo(liq.data[0].id);
  }

  async function closeBooks() {
    setError('');
    setMessage('');
    try {
      if (!closeThrough) throw new Error('Choose a close-through date');
      const reason = periodReason.trim();
      if (!reason) {
        setError('Enter a close reason before closing the books');
        return;
      }
      await api('/accounting/period/close', {
        method: 'POST',
        body: JSON.stringify({ through_date: closeThrough, reason }),
      });
      setMessage(`Books closed through ${closeThrough}`);
      setPeriodReason('');
      await refresh();
    } catch (err: any) {
      setError(err.message);
    }
  }

  async function reopenBooks() {
    setError('');
    setMessage('');
    try {
      const reason = periodReason.trim();
      if (!reason) {
        setError('Enter a reopen reason before reopening the books');
        return;
      }
      await api('/accounting/period/reopen', {
        method: 'POST',
        body: JSON.stringify({ through_date: null, reason }),
      });
      setMessage('Books reopened (closed date cleared)');
      setPeriodReason('');
      await refresh();
    } catch (err: any) {
      setError(err.message);
    }
  }

  useEffect(() => {
    setLoading(true);
    refresh()
      .catch((err) => setError(err.message))
      .finally(() => setLoading(false));
  }, []);

  useEffect(() => {
    Promise.all([
      api(`/accounting/profit-loss${pnlQuery()}`),
      api(`/accounting/trial-balance${trialQuery(tbAsOf)}`),
      // Balance sheet and cash flow are package features; the rest of the page works without them.
      api(`/accounting/balance-sheet${balanceSheetQuery()}`).catch(hideIfLocked),
      api(`/reports/cash-flow${cashFlowQuery()}`).catch(hideIfLocked),
    ])
      .then(([pl, tbRes, bs, cf]) => {
        setPnl(pl.data);
        setTrial(tbRes.data);
        setBalanceSheet(bs.data);
        setCashFlow(cf.data);
      })
      .catch((e: any) => setError(e.message));
  }, [headerStoreId]);

  const [journalAsk, setJournalAsk] = useState<ApprovalAsk | null>(null);
  // A changed form is a different request: drop the offer to send the old one.
  useEffect(() => {
    setJournalAsk(null);
  }, [manualLines, description, journalRef, entryDate]);

  async function postManual() {
    if (journalBusy) return;
    setError('');
    setMessage('');
    setJournalBusy(true);
    try {
      const lines = manualLines.map((l) => ({
        account_id: l.account_id.trim() || null,
        debit: Math.max(0, Number(l.debit) || 0),
        credit: Math.max(0, Number(l.credit) || 0),
        description: l.description.trim() || null,
      }));
      if (lines.length < 2) {
        throw new Error('Journal entry requires at least two lines');
      }
      for (const line of lines) {
        if (!line.account_id) throw new Error('Each line needs an account');
        if (line.debit <= 0 && line.credit <= 0) {
          throw new Error('Each line needs a debit or credit amount');
        }
        if (line.debit > 0 && line.credit > 0) {
          throw new Error('A line cannot have both debit and credit');
        }
      }
      const debitTotal = lines.reduce((s, l) => s + l.debit, 0);
      const creditTotal = lines.reduce((s, l) => s + l.credit, 0);
      if (Math.abs(debitTotal - creditTotal) > 0.01) {
        throw new Error(
          `Entry is unbalanced (debit ${debitTotal.toFixed(2)} ≠ credit ${creditTotal.toFixed(2)})`,
        );
      }
      const entry = {
        description: description.trim(),
        reference: journalRef.trim() || null,
        entry_date: entryDate.trim() || null,
        lines,
      };
      await api('/accounting/journal-entries', { method: 'POST', body: JSON.stringify(entry) }).catch((e) => {
        setJournalAsk(approvalAsk(e, '/approvals/requests/journal', { entry }));
        throw e;
      });
      setMessage('Journal posted');
      setManualLines([emptyManualLine(), emptyManualLine()]);
      setEntryDate('');
      setJournalRef('');
      setDescription('Manual adjusting entry');
      await refresh();
    } catch (err: any) {
      setError(err.message);
    } finally {
      setJournalBusy(false);
    }
  }

  async function unpostJournal(id: string) {
    setError('');
    setMessage('');
    const reason = unpostReason.trim();
    if (!reason) {
      setError('Enter an unpost reason before unposting a journal');
      return;
    }
    try {
      await api(`/accounting/journal-entries/${id}/unpost`, {
        method: 'POST',
        body: JSON.stringify({ reason }),
      });
      setMessage('Journal unposted');
      setUnpostReason('');
      await refresh();
    } catch (err: any) {
      setError(err.message);
    }
  }

  async function uploadJournalAttachment(id: string, file: File) {
    setError('');
    try {
      await uploadAttachment(`/accounting/journal-entries/${id}/attachment`, file);
      setMessage('Supporting document uploaded');
      await refresh();
    } catch (err: any) {
      setError(typeof err.message === 'string' ? err.message : 'Upload failed');
    }
  }

  async function downloadJournalAttachment(id: string) {
    setError('');
    try {
      await downloadAttachment(`/accounting/journal-entries/${id}/attachment`, 'journal-attachment');
    } catch (err: any) {
      setError(err.message);
    }
  }

  async function removeJournalAttachment(id: string) {
    setError('');
    try {
      await api(`/accounting/journal-entries/${id}/attachment`, { method: 'DELETE' });
      setMessage('Attachment removed');
      await refresh();
    } catch (err: any) {
      setError(err.message);
    }
  }

  function openAddAccount(kind = '') {
    setEditAcctId('');
    setEditAcctName('');
    setNewAcctCode('');
    setNewAcctName('');
    setNewAcctKind(kind);
    setNewAcctType(kind === 'cash' || kind === 'bank' ? 'asset' : 'asset');
    setNewAcctParent('');
    setNewBankName('');
    setNewAcctNumber('');
    setNewBankBranch('');
    setAcctFieldErrors({});
    setError('');
    setMessage('');
    setAcctFormOpen(true);
  }

  function openEditAccount(row: any) {
    setEditAcctId(row.id);
    setEditAcctName(row.name || '');
    setNewAcctCode(row.code || '');
    setNewAcctName(row.name || '');
    setNewAcctKind(row.is_cash_account ? 'cash' : row.is_bank_account ? 'bank' : '');
    setNewAcctType(row.account_type || 'asset');
    setNewAcctParent(row.parent_id || '');
    setNewBankName(row.bank_name || '');
    setNewAcctNumber(row.account_number || '');
    setNewBankBranch(row.bank_branch || '');
    setAcctFieldErrors({});
    setError('');
    setMessage('');
    setAcctFormOpen(true);
  }

  async function createLiquidAccount() {
    if (acctSaveBusy) return;
    setError('');
    setMessage('');
    setAcctFieldErrors({});
    const code = newAcctCode.trim();
    const name = (editAcctId ? editAcctName : newAcctName).trim();
    if (!editAcctId && !code) {
      setAcctFieldErrors({ code: 'Enter an account code' });
      setError('Enter an account code');
      return;
    }
    if (!name) {
      setAcctFieldErrors({ name: 'Enter an account name' });
      setError('Enter an account name');
      return;
    }
    setAcctSaveBusy(true);
    try {
      if (editAcctId) {
        const patch: Record<string, unknown> = { name };
        if (newAcctKind === 'bank') {
          const trimmedBank = newBankName.trim();
          if (trimmedBank) patch.bank_name = trimmedBank;
          patch.account_number = newAcctNumber.trim() || null;
          patch.bank_branch = newBankBranch.trim() || null;
        }
        if (newAcctParent.trim()) patch.parent_id = newAcctParent.trim();
        const r = await api(`/accounting/accounts/${editAcctId}`, {
          method: 'PATCH',
          body: JSON.stringify(patch),
        });
        setMessage(`Updated ${r.data.code}`);
      } else {
        const body: Record<string, unknown> = {
          code,
          name: newAcctName.trim(),
          account_type: newAcctType,
        };
        if (newAcctKind === 'cash' || newAcctKind === 'bank') {
          body.liquid_kind = newAcctKind;
          body.account_type = 'asset';
        }
        if (newAcctKind === 'bank') {
          // Blank bank_name → schema 422 (BankNameValue); omit only when empty so
          // service required-name 400 still covers intentional omit.
          const trimmedBank = newBankName.trim();
          if (trimmedBank) body.bank_name = trimmedBank;
          body.account_number = newAcctNumber.trim() || null;
          body.bank_branch = newBankBranch.trim() || null;
        }
        if (newAcctParent.trim()) body.parent_id = newAcctParent.trim();
        const r = await api('/accounting/accounts', { method: 'POST', body: JSON.stringify(body) });
        setMessage(`Account ${r.data.code} created`);
        setNewAcctCode('');
        setNewAcctName('');
        setNewBankName('');
        setNewAcctNumber('');
        setNewBankBranch('');
        setNewAcctParent('');
      }
      setAcctFormOpen(false);
      await refresh();
    } catch (err: any) {
      setAcctFieldErrors(fieldErrorsFromDetail(err.detail));
      setError(err.message);
    } finally {
      setAcctSaveBusy(false);
    }
  }

  function addCoaOpenLine() {
    if (!coaOpenAccountId || !coaOpenAmount || Number(coaOpenAmount) <= 0) return;
    const acct = accounts.find((a) => a.id === coaOpenAccountId && a.is_active !== false);
    if (!acct) return;
    setCoaOpenLines((prev) => [
      ...prev,
      { id: coaOpenAccountId, code: acct.code, amount: coaOpenAmount },
    ]);
    setCoaOpenAmount('0');
  }

  async function postCoaOpening() {
    setError('');
    setMessage('');
    if (!coaOpenLines.length) {
      setError('Add at least one opening balance line');
      return;
    }
    try {
      const r = await api('/accounting/opening-balances', {
        method: 'POST',
        body: JSON.stringify({
          reference: coaOpenRef.trim() || null,
          notes: coaOpenNotes.trim() || null,
          lines: coaOpenLines.map((l) => ({
            account_id: l.id.trim(),
            amount: Number(l.amount),
          })),
        }),
      });
      const plug =
        r.data.equity_plug_amount && Math.abs(r.data.equity_plug_amount) > 0.009
          ? ` · equity plug ${r.data.equity_plug_amount}`
          : '';
      setMessage(
        `Opening balances posted (${r.data.journal_number})${plug}. Dr ${r.data.total_debit} / Cr ${r.data.total_credit}`,
      );
      setCoaOpenLines([]);
      setCoaOpenNotes('');
      await refresh();
    } catch (err: any) {
      setError(err.message);
    }
  }

  async function saveAccountName() {
    setError('');
    setMessage('');
    setAcctFieldErrors({});
    if (!editAcctId || !editAcctName.trim()) return;
    try {
      const r = await api(`/accounting/accounts/${editAcctId}`, {
        method: 'PATCH',
        body: JSON.stringify({ name: editAcctName.trim() }),
      });
      setMessage(`Updated ${r.data.code}`);
      setEditAcctId('');
      setEditAcctName('');
      await refresh();
    } catch (err: any) {
      setAcctFieldErrors(fieldErrorsFromDetail(err.detail));
      setError(err.message);
    }
  }

  async function setAccountActive(id: string, isActive: boolean) {
    setError('');
    setMessage('');
    try {
      await api(`/accounting/accounts/${id}`, {
        method: 'PATCH',
        body: JSON.stringify({ is_active: isActive }),
      });
      setMessage(isActive ? 'Account activated' : 'Account deactivated');
      await refresh();
    } catch (err: any) {
      setError(err.message);
    }
  }

  async function postTransfer() {
    setError('');
    setMessage('');
    try {
      const body: Record<string, unknown> = {
        kind: xferKind,
        amount: Number(xferAmount),
        reference: xferRef.trim() || null,
        notes: xferNotes.trim() || null,
      };
      if (xferKind === 'transfer' || xferKind === 'withdrawal') body.from_account_id = xferFrom.trim() || null;
      if (xferKind === 'transfer' || xferKind === 'deposit') body.to_account_id = xferTo.trim() || null;
      const r = await api('/accounting/transfers', { method: 'POST', body: JSON.stringify(body) });
      setMessage(`${r.data.kind} posted for ${r.data.amount}`);
      setXferNotes('');
      await refresh();
    } catch (err: any) {
      setError(err.message);
    }
  }

  async function createStatement() {
    setError('');
    setMessage('');
    try {
      const amt = Number(lineAmount);
      const desc = lineDesc.trim() || null;
      const r = await api('/accounting/bank-statements', {
        method: 'POST',
        body: JSON.stringify({
          account_id: reconAccountId.trim(),
          statement_date: stmtDate || undefined,
          opening_balance: Number(opening),
          closing_balance: Number(closing),
          notes: stmtNotes.trim() || null,
          lines: [
            {
              txn_date: lineTxnDate || undefined,
              amount: amt,
              description: desc,
              external_ref: lineExternalRef.trim() || null,
            },
          ],
        }),
      });
      setMessage('Statement created');
      setSelected(r.data);
      setStmtNotes('');
      setLineExternalRef('');
      await refresh();
      const detail = await api(`/accounting/bank-statements/${r.data.id}`);
      setSelected(detail.data);
    } catch (err: any) {
      setError(err.message);
    }
  }

  async function importFeed() {
    if (!reconAccountId || !importFile) return;
    setError('');
    setMessage('');
    try {
      const qs = new URLSearchParams({
        account_id: reconAccountId,
        opening_balance: String(Number(opening) || 0),
      });
      if (closing !== '' && closing != null) qs.set('closing_balance', String(Number(closing)));
      if (stmtDate) qs.set('statement_date', stmtDate);
      // omit blank so BankStatementNotesValue Query notes does not 422
      const notesTrim = stmtNotes.trim();
      if (notesTrim) qs.set('notes', notesTrim);
      const body = await uploadAttachment(
        `/accounting/bank-statements/import?${qs}`,
        importFile,
      );
      setMessage(
        `Imported ${body.data?.import?.format?.toUpperCase() || 'feed'} (${body.data?.import?.line_count || 0} lines)`,
      );
      setImportFile(null);
      setSelected(body.data);
      await refresh();
      if (body.data?.id) {
        const detail = await api(`/accounting/bank-statements/${body.data.id}`);
        setSelected(detail.data);
      }
    } catch (err: any) {
      setError(typeof err.message === 'string' ? err.message : 'Import failed');
    }
  }

  async function createConnection() {
    if (!reconAccountId) return;
    const displayName = connName.trim();
    setError('');
    setMessage('');
    try {
      await api('/accounting/bank-connections', {
        method: 'POST',
        body: JSON.stringify({
          // trim so Connect (UuidIdValue account_id) does not 422 on whitespace
          account_id: reconAccountId.trim(),
          provider: connProvider,
          display_name: displayName || null,
          external_account_id: connExtId.trim() || null,
          feed_url:
            connProvider === 'http_json' ? connFeedUrl.trim() || null : null,
          access_token:
            connProvider === 'http_json' && connAccessToken.trim()
              ? connAccessToken.trim()
              : null,
          auto_sync: true,
          auto_match_after_sync: true,
        }),
      });
      setMessage('Bank connection created');
      await refresh();
    } catch (err: any) {
      setError(err.message);
    }
  }

  async function syncConnection(id: string) {
    setError('');
    setMessage('');
    try {
      const r = await api(`/accounting/bank-connections/${id}/sync`, { method: 'POST', body: '{}' });
      const imported = r.data?.imported ?? 0;
      setMessage(
        imported
          ? `Synced ${imported} new lines`
          : r.data?.message || 'Sync complete (no new lines)',
      );
      await refresh();
      if (r.data?.statement_id) {
        const detail = await api(`/accounting/bank-statements/${r.data.statement_id}`);
        setSelected(detail.data);
      }
    } catch (err: any) {
      setError(err.message);
    }
  }

  async function removeConnection(id: string) {
    setError('');
    try {
      await api(`/accounting/bank-connections/${id}`, { method: 'DELETE' });
      setMessage('Bank connection removed');
      await refresh();
    } catch (err: any) {
      setError(err.message);
    }
  }

  async function setConnectionActive(id: string, isActive: boolean) {
    setError('');
    setMessage('');
    try {
      await api(`/accounting/bank-connections/${id}`, {
        method: 'PATCH',
        body: JSON.stringify({ is_active: isActive }),
      });
      setMessage(isActive ? 'Bank connection activated' : 'Bank connection deactivated');
      await refresh();
    } catch (err: any) {
      setError(err.message);
    }
  }

  async function openStatement(id: string) {
    setError('');
    try {
      const r = await api(`/accounting/bank-statements/${id}`);
      setSelected(r.data);
      setPickBank([]);
      setPickBook([]);
    } catch (err: any) {
      setError(err.message);
    }
  }

  async function matchLine(lineId: string, journalLineId: string) {
    if (!selected?.id) return;
    setError('');
    try {
      await api(`/accounting/bank-statements/${selected.id}/lines/${lineId}/match`, {
        method: 'POST',
        // trim so Match (UuidIdValue journal_line_id) does not 422 on whitespace
        body: JSON.stringify({ journal_line_id: String(journalLineId).trim() }),
      });
      setMessage('Matched');
      await openStatement(selected.id);
      await refresh();
    } catch (err: any) {
      setError(err.message);
    }
  }

  async function ignoreLine(lineId: string) {
    if (!selected?.id) return;
    try {
      await api(`/accounting/bank-statements/${selected.id}/lines/${lineId}/ignore`, {
        method: 'POST',
      });
      await openStatement(selected.id);
    } catch (err: any) {
      setError(err.message);
    }
  }

  async function completeStatement() {
    if (!selected?.id) return;
    setError('');
    try {
      const r = await api(`/accounting/bank-statements/${selected.id}/complete`, { method: 'POST' });
      setMessage('Statement reconciled');
      setSelected(r.data);
      await refresh();
    } catch (err: any) {
      setError(err.message);
    }
  }

  async function autoClear(minConfidence: 'high' | 'medium' | 'low' = 'high') {
    if (!selected?.id) return;
    setError('');
    try {
      const r = await api(`/accounting/bank-statements/${selected.id}/auto-clear`, {
        method: 'POST',
        body: JSON.stringify({ min_confidence: minConfidence, date_window_days: 7 }),
      });
      setSelected(r.data);
      setMessage(`Auto-cleared ${r.data?.auto_clear?.applied_count ?? 0} line(s) (${minConfidence}+)`);
      await refresh();
    } catch (err: any) {
      setError(err.message);
    }
  }

  async function chequeAction(id: string, action: 'deposit' | 'clear' | 'bounce' | 'cancel') {
    setError('');
    setMessage('');
    if (action === 'bounce' || action === 'cancel') {
      const reason = chequeActionReason.trim();
      if (!reason) {
        setError(`Enter a reason before ${action === 'bounce' ? 'bouncing' : 'cancelling'} a cheque`);
        return;
      }
    }
    try {
      const reason = chequeActionReason.trim();
      const opts: RequestInit = { method: 'POST' };
      if (action === 'bounce' || action === 'cancel') {
        opts.body = JSON.stringify({ reason });
      }
      await api(`/accounting/cheques/${id}/${action}`, opts);
      if (action === 'bounce' || action === 'cancel') {
        setChequeActionReason('');
      }
      setMessage(`Cheque ${action} ok`);
      await refresh();
    } catch (err: any) {
      setError(err.message);
    }
  }

  function applySuggestion(s: any) {
    matchLine(s.statement_line_id, s.journal_line_id);
  }

  function togglePick(list: string[], id: string, setter: (v: string[]) => void) {
    setter(list.includes(id) ? list.filter((x) => x !== id) : [...list, id]);
  }

  async function clearGroup() {
    if (!selected?.id || !pickBank.length || !pickBook.length) return;
    setError('');
    try {
      const r = await api(`/accounting/bank-statements/${selected.id}/clear-group`, {
        method: 'POST',
                  body: JSON.stringify({
          // trim so Clear group (list[UuidIdValue]) does not 422 on whitespace
          statement_line_ids: pickBank.map((id) => String(id).trim()),
          journal_line_ids: pickBook.map((id) => String(id).trim()),
          notes: clearGroupNotes.trim() || null,
        }),
      });
      setSelected(r.data);
      setPickBank([]);
      setPickBook([]);
      setClearGroupNotes('');
      setMessage(
        r.data?.clear_result?.mode === 'group'
          ? `Cleared group (${r.data.clear_result.group.bank_total})`
          : 'Matched 1:1',
      );
      await refresh();
    } catch (err: any) {
      setError(err.message);
    }
  }

  async function dissolveGroup(groupId: string) {
    if (!selected?.id) return;
    setError('');
    try {
      const r = await api(
        `/accounting/bank-statements/${selected.id}/clear-groups/${groupId}/dissolve`,
        { method: 'POST' },
      );
      setSelected(r.data);
      setMessage('Clearing group dissolved');
      await refresh();
    } catch (err: any) {
      setError(err.message);
    }
  }

  const managedConnections = connections.filter((c) => {
    if (connectionManageFilter === 'all') return true;
    const active = c.is_active !== false;
    return connectionManageFilter === 'inactive' ? !active : active;
  });
  const managedStatements = statements.filter((s) => {
    if (statementManageFilter === 'all') return true;
    return (s.status || 'draft') === statementManageFilter;
  });
  const managedJournals = journals.filter((j) => {
    if (journalManageFilter === 'all') return true;
    return (j.status || 'posted') === journalManageFilter;
  });
  const managedTransfers = transfers.filter((t) => {
    if (xferKindManageFilter === 'all') return true;
    return (t.kind || 'transfer') === xferKindManageFilter;
  });

  const manualDebitTotal = manualLines.reduce((s, l) => s + (Number(l.debit) || 0), 0);
  const manualCreditTotal = manualLines.reduce((s, l) => s + (Number(l.credit) || 0), 0);
  const manualBalanced = Math.abs(manualDebitTotal - manualCreditTotal) <= 0.01;
  const managedAccounts = accounts.filter((a) => {
    if (accountManageFilter === 'all') return true;
    const active = a.is_active !== false;
    return accountManageFilter === 'inactive' ? !active : active;
  });
  const activeAccounts = accounts.filter((a) => a.is_active !== false);

  async function saveAccountingNumbering() {
    const pack = (prefix: string, next: string) => {
      const p = prefix.trim();
      const n = next.trim();
      if (!p && !n) return undefined;
      const out: { prefix?: string; next_number?: number } = {};
      if (p) out.prefix = p;
      if (n) out.next_number = Number(n);
      return out;
    };
    const body: Record<string, unknown> = {};
    const journal = pack(journalPrefix, journalNext);
    const transfer = pack(xferNumPrefix, xferNumNext);
    if (journal) body.journal_numbering = journal;
    if (transfer) body.cash_transfer_numbering = transfer;
    await api('/accounting/settings', { method: 'PATCH', body: JSON.stringify(body) });
    setMessage('Accounting numbering saved');
  }

  return (
    <div className="work acc-page">
      <PageHeader
        title="Accounting"
        subtitle={
          hotelOps
            ? 'Checkout invoices, hotel expenses, and supplier bills post here. Guest folio payments stay on Billing until checkout.'
            : restaurantOps
              ? 'Restaurant till bills, restaurant expenses, and supplier bills post here. Table orders stay on the restaurant desk.'
              : 'Sales, expenses and supplier bills post here automatically. Use the tabs for accounts, cash and bank, bank matching and cheques.'
        }
      />
      <details className="page-settings">
        <summary>Numbering</summary>
      <div className="card" style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
        <input value={journalPrefix} onChange={(e) => setJournalPrefix(e.target.value)} aria-label="Journal number prefix" placeholder="Journal prefix" />
        <input value={journalNext} onChange={(e) => setJournalNext(e.target.value)} aria-label="Journal next number" placeholder="Next #" />
        <input value={xferNumPrefix} onChange={(e) => setXferNumPrefix(e.target.value)} aria-label="Cash transfer number prefix" placeholder="Transfer prefix" />
        <input value={xferNumNext} onChange={(e) => setXferNumNext(e.target.value)} aria-label="Cash transfer next number" placeholder="Next #" />
        <button type="button" aria-label="Save accounting numbering" onClick={() => saveAccountingNumbering().catch((err) => setError(err.message || 'Could not save numbering'))}>
          Save numbering
        </button>
      </div>
      </details>
      {loading && <p className="muted">Loading accounting…</p>}
      {error && <p className="erp-banner err" role="alert">{error}</p>}
      {message && <p className="erp-banner ok" role="status">{message}</p>}

      <div className="erp-tabs" role="tablist" aria-label="Accounting sections">
        <button
          onClick={() => setTab('overview')}
          disabled={tab === 'overview'}
          aria-label="Show accounting overview"
        >
          Overview
        </button>
        <button
          onClick={() => setTab('ledger')}
          disabled={tab === 'ledger'}
          aria-label="Show accounting ledger tab"
        >
          Accounts and reports
        </button>
        <button
          onClick={() => setTab('cash')}
          disabled={tab === 'cash'}
          aria-label="Show accounting cash and bank tab"
        >
          Cash and bank
        </button>
        <button
          onClick={() => setTab('reconcile')}
          disabled={tab === 'reconcile'}
          aria-label="Show accounting reconcile tab"
        >
          Bank match
        </button>
        <button
          onClick={() => setTab('cheques')}
          disabled={tab === 'cheques'}
          aria-label="Show accounting cheques tab"
        >
          Cheques
        </button>
        <button
          onClick={() => setTab('health')}
          disabled={tab === 'health'}
          aria-label="Show accounting books health tab"
        >
          Books health
        </button>
      </div>

      {tab === 'health' && <BooksHealthPanel />}

      {tab === 'overview' && (
        <>
          <div className="erp-kpis">
            <div className="card">
              <div className="muted">Income</div>
              <div className="kpi">{loading && !pnl ? '—' : fmtMoney(Number(pnl?.revenue ?? pnl?.income ?? 0))}</div>
            </div>
            <div className="card">
              <div className="muted">Expenses</div>
              <div className="kpi">
                {loading && !pnl ? '—' : fmtMoney(Number(pnl?.operating_expenses ?? pnl?.expense ?? 0))}
              </div>
            </div>
            <div className="card">
              <div className="muted">Customers owe us</div>
              <div className="kpi">{loading && !arAging ? '—' : fmtMoney(Number(arAging?.total_due ?? 0))}</div>
            </div>
            <div className="card">
              <div className="muted">We owe suppliers</div>
              <div className="kpi">{loading && !apAging ? '—' : fmtMoney(Number(apAging?.total_due ?? 0))}</div>
            </div>
            <div className="card">
              <div className="muted">Cash and bank</div>
              <div className="kpi">
                {loading && !liquid.length
                  ? '—'
                  : fmtMoney(
                      liquid.reduce((s: number, a: any) => s + Number(a.balance ?? a.current_balance ?? 0), 0),
                    )}
              </div>
            </div>
          </div>
          <div className="card">
            <h3>Recent activity</h3>
            <table className="table compact">
              <thead>
                <tr>
                  <th>Entry</th>
                  <th>What happened</th>
                  <th>From</th>
                  <th className="col-num">Amount</th>
                </tr>
              </thead>
              <tbody>
                {journals.slice(0, 12).map((j: any) => {
                  const href = journalSourceHref(j.source_type);
                  return (
                    <tr key={j.id}>
                      <td>{j.entry_number}</td>
                      <td>{j.description}</td>
                      <td>
                        {href ? (
                          <a href={href}>{journalSourceLabel(j.source_type, hotelOps, restaurantOps)}</a>
                        ) : (
                          journalSourceLabel(j.source_type, hotelOps, restaurantOps)
                        )}
                      </td>
                      <td className="col-num">{fmtMoney(Number(j.total_debit || 0))}</td>
                    </tr>
                  );
                })}
                {!journals.length && (
                  <tr>
                    <td colSpan={4} className="muted">
                      {loading ? 'Loading…' : 'No entries yet'}
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </>
      )}

      {tab === 'ledger' && (
        <>
          <ApprovalQueue kinds={['journal']} onChanged={() => void refresh()} />
          <p className="muted">
            Accounts, starting balances, and entries. Totals come from saved entries.
          </p>
          <div className="card" style={{ marginBottom: 16, display: 'grid', gap: 8 }}>
            <h3>Close the books</h3>
            <p className="muted" style={{ margin: 0 }}>
              Closing through a date stops new entries on or before that date.
              {period?.current_fiscal_start
                ? ` This year starts ${formatWhen(period.current_fiscal_start)}.`
                : ''}
            </p>
            <p style={{ margin: 0 }}>
              Closed through:{' '}
              <strong>
                {period?.books_closed_through ? formatWhen(period.books_closed_through) : 'Open'}
              </strong>
            </p>
            <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', alignItems: 'center' }}>
              <input
                type="date"
                value={closeThrough}
                onChange={(e) => setCloseThrough(e.target.value)}
                placeholder="Through date YYYY-MM-DD"
                aria-label="Period close through date"
                title="Period close through date"
              />
              <input
                value={periodReason}
                onChange={(e) => setPeriodReason(e.target.value)}
                placeholder="Required close / reopen reason"
                style={{ minWidth: 280 }}
                title="Required close/reopen reason"
                aria-label="Period close or reopen reason"
              />
              <button type="button" className="btn-danger" onClick={closeBooks} aria-label="Close books">
                Close books
              </button>
              {period?.books_closed_through && (
                <button type="button" className="btn-ok" onClick={reopenBooks} aria-label="Reopen books">
                  Reopen (clear)
                </button>
              )}
            </div>
            <p className="muted" style={{ margin: 0 }}>
              A reason is required. It is kept with the record.
            </p>
          </div>

          <div className="card" style={{ marginBottom: 16 }}>
            <h3>Manual journal</h3>
            <p className="muted" style={{ marginTop: 0 }}>
              Use at least two lines. Debit and credit must match. Each line is either a debit or a credit.
            </p>
            <div style={{ display: 'grid', gap: 8 }}>
              <input
                value={description}
                onChange={(e) => setDescription(e.target.value)}
                placeholder="Description"
                aria-label="Journal description"
                title="Journal description"
              />
              <input
                value={journalRef}
                onChange={(e) => setJournalRef(e.target.value)}
                placeholder="Reference (optional)"
                aria-label="Journal reference"
                title="Optional reference"
              />
              <input
                type="date"
                value={entryDate}
                onChange={(e) => setEntryDate(e.target.value)}
                placeholder="Entry date YYYY-MM-DD (optional)"
                aria-label="Journal entry date"
                title="Entry date (optional; today if blank)"
              />
              <table className="table" aria-label="Manual journal lines">
                <thead>
                  <tr>
                    <th>Account</th>
                    <th>Debit</th>
                    <th>Credit</th>
                    <th>Line desc</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {manualLines.map((line, idx) => (
                    <tr key={idx}>
                      <td>
                        <select
                          value={line.account_id}
                          onChange={(e) =>
                            setManualLines((prev) =>
                              prev.map((row, i) =>
                                i === idx ? { ...row, account_id: e.target.value } : row,
                              ),
                            )
                          }
                          aria-label={`Journal line ${idx + 1} account`}
                          title="Account"
                        >
                          <option value="">Select account</option>
                          {activeAccounts.map((a) => (
                            <option key={a.id} value={a.id}>
                              {a.code} — {a.name}
                            </option>
                          ))}
                        </select>
                      </td>
                      <td>
                        <AmountField
                          inline
                          value={line.debit}
                          onChange={(e) =>
                            setManualLines((prev) =>
                              prev.map((row, i) =>
                                i === idx ? { ...row, debit: e.target.value, credit: '' } : row,
                              ),
                            )
                          }
                          placeholder="0"
                          aria-label={`Journal line ${idx + 1} debit`}
                        />
                      </td>
                      <td>
                        <AmountField
                          inline
                          value={line.credit}
                          onChange={(e) =>
                            setManualLines((prev) =>
                              prev.map((row, i) =>
                                i === idx ? { ...row, credit: e.target.value, debit: '' } : row,
                              ),
                            )
                          }
                          placeholder="0"
                          aria-label={`Journal line ${idx + 1} credit`}
                        />
                      </td>
                      <td>
                        <input
                          value={line.description}
                          onChange={(e) =>
                            setManualLines((prev) =>
                              prev.map((row, i) =>
                                i === idx ? { ...row, description: e.target.value } : row,
                              ),
                            )
                          }
                          placeholder="Optional"
                          style={{ width: 140 }}
                          aria-label={`Journal line ${idx + 1} description`}
                          title="Optional line description"
                        />
                      </td>
                      <td>
                        <button
                          type="button"
                          disabled={manualLines.length <= 2}
                          onClick={() =>
                            setManualLines((prev) => prev.filter((_, i) => i !== idx))
                          }
                          title={
                            manualLines.length <= 2
                              ? 'Journal requires at least two lines'
                              : 'Remove line'
                          }
                          aria-label={`Remove journal line ${idx + 1}`}
                        >
                          Remove
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', alignItems: 'center' }}>
                <button
                  type="button"
                  onClick={() => setManualLines((prev) => [...prev, emptyManualLine()])}
                  aria-label="Add journal line"
                >
                  Add line
                </button>
                <span className="muted" style={{ fontSize: 13 }}>
                  Debit {manualDebitTotal.toFixed(2)} · Credit {manualCreditTotal.toFixed(2)}
                  {manualBalanced ? ' · balanced' : ' · unbalanced'}
                </span>
              </div>
              <button
                type="button"
                className="btn-ok"
                onClick={postManual}
                disabled={!manualBalanced || journalBusy}
                aria-label="Post balanced entry"
              >
                {journalBusy ? 'Posting…' : 'Post balanced entry'}
              </button>
              <SendForApproval ask={journalAsk} onSent={() => { setJournalAsk(null); setError(''); setMessage('Sent for approval. Nothing is posted until someone approves it.'); }} />
            </div>
          </div>

          <div className="card" style={{ marginBottom: 16, display: 'grid', gap: 8 }}>
            <h3>Starting balances</h3>
            <p className="muted" style={{ margin: 0 }}>
              Enter the balances this company already had when it started here. Money the company
              owns or has spent goes in Debit. Money it owes or has earned goes in Credit. Any
              difference is added to Owner&apos;s equity.
            </p>
            {coaOpenStatus?.posted ? (
              <p style={{ color: 'var(--brand, #4AB012)', margin: 0 }}>
                Already posted: {coaOpenStatus.journal_number}
                {coaOpenStatus.reference ? ` (${coaOpenStatus.reference})` : ''}
              </p>
            ) : (
              <>
                <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', alignItems: 'center' }}>
                  <select
                    value={coaOpenAccountId}
                    onChange={(e) => setCoaOpenAccountId(e.target.value)}
                    aria-label="Opening balance account"
                    title="Account"
                  >
                    {activeAccounts.map((a) => (
                      <option key={a.id} value={a.id}>
                        {a.code} — {a.name} ({a.account_type})
                      </option>
                    ))}
                  </select>
                  <AmountField
                    inline
                    value={coaOpenAmount}
                    onChange={(e) => setCoaOpenAmount(e.target.value)}
                    placeholder="Amount"
                    aria-label="Opening balance amount"
                  />
                  <button type="button" aria-label="Add opening balance line" onClick={addCoaOpenLine}>
                    Add line
                  </button>
                </div>
                <input
                  value={coaOpenRef}
                  onChange={(e) => setCoaOpenRef(e.target.value)}
                  placeholder="Reference (e.g. FY2026-OPEN)"
                  aria-label="Opening balance reference"
                  title="Leave blank to number this automatically"
                />
                <input
                  value={coaOpenNotes}
                  onChange={(e) => setCoaOpenNotes(e.target.value)}
                  placeholder="Notes (optional)"
                  aria-label="Opening balance notes"
                  title="Optional notes"
                />
                {coaOpenLines.length > 0 && (
                  <ul style={{ margin: 0, paddingLeft: 18 }}>
                    {coaOpenLines.map((l, i) => (
                      <li key={`${l.id}-${i}`}>
                        {l.code}: {l.amount}{' '}
                        <button
                          type="button"
                          onClick={() =>
                            setCoaOpenLines((prev) => prev.filter((_, idx) => idx !== i))
                          }
                          aria-label={`Remove opening balance line ${l.code}`}
                        >
                          Remove
                        </button>
                      </li>
                    ))}
                  </ul>
                )}
                <button
                  type="button"
                  className="btn-ok"
                  onClick={postCoaOpening}
                  disabled={!coaOpenLines.length}
                  aria-label="Post opening balances"
                >
                  Post opening balances
                </button>
              </>
            )}
          </div>

          <div className="card" style={{ marginBottom: 16, display: 'grid', gap: 8 }}>
            <h3>Edit account name</h3>
            <p className="muted" style={{ margin: 0 }}>
              Quick rename. For type, parent, or bank details, use Edit on the chart below.
            </p>
            <select
              value={editAcctId}
              onChange={(e) => {
                const id = e.target.value;
                const a = accounts.find((x) => x.id === id);
                if (a) openEditAccount(a);
                else {
                  setEditAcctId('');
                  setEditAcctName('');
                }
              }}
              aria-label="Edit account"
              title="Account to rename"
            >
              <option value="">Select account</option>
              {accounts.map((a) => (
                <option key={a.id} value={a.id}>
                  {a.code} — {a.name}
                </option>
              ))}
            </select>
            <input
              value={editAcctName}
              onChange={(e) => setEditAcctName(e.target.value)}
              placeholder="Display name"
              disabled={!editAcctId}
              aria-label="Edit account name"
              title="Account display name"
            />
            <button
              type="button"
              onClick={saveAccountName}
              disabled={!editAcctId || acctSaveBusy}
              aria-label="Save account name"
            >
              Save name
            </button>
          </div>

          <div className="card" style={{ marginBottom: 16 }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', gap: 12, flexWrap: 'wrap', alignItems: 'flex-start' }}>
              <div>
                <h3 style={{ marginTop: 0 }}>Chart of accounts</h3>
                <p className="muted" style={{ margin: 0 }}>
                  These are the groups money is recorded in: what the company owns, owes, earns, and spends.
                  Adding a group does not record a transaction by itself.
                </p>
              </div>
              <button type="button" className="list-btn-primary" onClick={() => openAddAccount('')}>
                Add account
              </button>
            </div>
            <select
              value={accountManageFilter}
              onChange={(e) =>
                setAccountManageFilter(e.target.value as 'all' | 'active' | 'inactive')
              }
              title="Filter manage chart of accounts by status"
              aria-label="Account status filter"
              style={{ margin: '12px 0 8px' }}
            >
              <option value="all">All statuses</option>
              <option value="active">Active only</option>
              <option value="inactive">Inactive only</option>
            </select>
            {loading ? (
              <p className="muted">Loading accounts…</p>
            ) : (
              <div className={restaurantOps ? 'list-table-wrap rest-coa-table' : 'table-wrap'}>
                <table className="table">
                  {restaurantOps ? (
                    <colgroup>
                      <col style={{ width: '34%' }} />
                      <col style={{ width: '14%' }} />
                      <col style={{ width: '15%' }} />
                      <col style={{ width: '15%' }} />
                      <col style={{ width: '22%' }} />
                    </colgroup>
                  ) : null}
                  <thead>
                    <tr>
                      {restaurantOps ? <th>Account</th> : <th>Code</th>}
                      {restaurantOps ? null : <th>Name</th>}
                      {restaurantOps ? <th>Group</th> : <th>Type</th>}
                      {restaurantOps ? null : <th>Parent</th>}
                      {restaurantOps ? null : <th>Liquid</th>}
                      <th>Opening</th>
                      <th>Balance</th>
                      {restaurantOps ? null : <th>Active</th>}
                      {restaurantOps ? <th>Actions</th> : <th />}
                    </tr>
                  </thead>
                  <tbody>
                    {managedAccounts.length === 0 && (
                      <tr>
                        <td colSpan={restaurantOps ? 5 : 9} className="muted">
                          {accounts.length === 0
                            ? restaurantOps
                              ? 'No accounts yet. Add an account when you are ready to group money.'
                              : 'No accounts for this filter'
                            : restaurantOps
                              ? 'No accounts for this filter. Choose All statuses to see every account.'
                              : 'No accounts for this filter'}
                        </td>
                      </tr>
                    )}
                    {managedAccounts.map((r) => {
                      const parent = accounts.find((x) => x.id === r.parent_id);
                      return (
                        <tr key={r.id}>
                          {restaurantOps ? (
                            <td data-label="Account">
                              {r.name}
                              {r.is_system ? ' · Built in' : ''}
                              {r.is_active === false ? ' · Not in use' : ''}
                              <span className="list-secondary" style={{ display: 'block', fontWeight: 600 }}>
                                {r.code}
                                {' · '}
                                {parent ? `Under ${parent.code}` : 'Top level'}
                                {r.is_cash_account ? ' · Cash' : r.is_bank_account ? ' · Bank' : ''}
                              </span>
                            </td>
                          ) : (
                            <td>{r.code}</td>
                          )}
                          {restaurantOps ? null : (
                          <td>
                            {r.name}
                            {r.is_system ? ' · system' : ''}
                            {r.is_active === false ? (
                              <span className="muted" style={{ marginLeft: 6, fontSize: 12 }}>
                                [inactive]
                              </span>
                            ) : null}
                          </td>
                          )}
                          <td data-label={restaurantOps ? 'Group' : 'Type'}>
                            {restaurantOps
                              ? r.account_type === 'asset'
                                ? 'Owns'
                                : r.account_type === 'liability'
                                  ? 'Owes'
                                  : r.account_type === 'equity'
                                    ? 'Equity'
                                    : r.account_type === 'income'
                                      ? 'Earns'
                                      : r.account_type === 'expense'
                                        ? 'Spends'
                                        : r.account_type
                              : r.account_type}
                          </td>
                          {restaurantOps ? null : <td>{parent ? `${parent.code}` : '—'}</td>}
                          {restaurantOps ? null : (
                          <td>{r.is_cash_account ? 'cash' : r.is_bank_account ? 'bank' : '—'}</td>
                          )}
                          <td data-label="Opening">{r.opening_balance ?? 0}</td>
                          <td data-label="Balance">{r.balance}</td>
                          {restaurantOps ? null : <td>{r.is_active === false ? 'no' : 'yes'}</td>}
                          <td data-label="Actions" style={restaurantOps ? undefined : { whiteSpace: 'nowrap' }}>
                            <button type="button" onClick={() => openEditAccount(r)} aria-label={`Edit account ${r.code}`}>
                              Edit
                            </button>{' '}
                            {r.is_active === false ? (
                              <button type="button" className="btn-ok" onClick={() => setAccountActive(r.id, true)} aria-label={`Activate account ${r.id}`}>
                                Activate
                              </button>
                            ) : (
                              <button
                                type="button"
                                className="btn-danger"
                                onClick={() => setAccountActive(r.id, false)}
                                aria-label={`Deactivate account ${r.id}`}
                              >
                                Deactivate
                              </button>
                            )}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </div>

          <div className="grid" style={{ marginTop: 16 }}>
            <div className="card">
              <h3>Trial balance</h3>
              <p className="muted" style={{ marginTop: 0 }}>
                Checks that debits equal credits. Set a date, or leave it blank for current balances, then Generate.
              </p>
              <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', marginBottom: 8 }}>
                <input
                  type="date"
                  value={tbAsOf}
                  onChange={(e) => setTbAsOf(e.target.value)}
                  title="As of (empty = live balances)"
                  aria-label="Trial balance as of date"
                />
                <button
                  type="button"
                  onClick={() => loadTrial().catch((err) => setError(err.message))}
                  aria-label="Apply trial balance filters"
                >
                  Generate
                </button>
              </div>
              <p className="muted">
                {trial?.mode === 'journals'
                  ? `As of ${formatWhen(trial?.as_of) || '—'}`
                  : 'Current balances'}
                {' · '}
                {trial?.balanced ? 'Balanced' : 'Not balanced'}
                {' · '}
                Debit {fmtMoney(trial?.total_debit)} · Credit {fmtMoney(trial?.total_credit)}
              </p>
              {!trial?.rows?.length && !loading ? (
                <p className="muted">No balances yet. Add entries, then generate.</p>
              ) : null}
              {!!trial?.rows?.length && (
                <table className="table" style={{ marginTop: 8 }}>
                  <thead>
                    <tr>
                      <th>Code</th>
                      <th>Name</th>
                      <th>Debit</th>
                      <th>Credit</th>
                    </tr>
                  </thead>
                  <tbody>
                    {trial.rows.slice(0, 40).map((r: any) => (
                      <tr key={r.account_id || r.code}>
                        <td>{r.code}</td>
                        <td>{r.name}</td>
                        <td>{r.debit}</td>
                        <td>{r.credit}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </div>
            <div className="card">
              <h3>Profit &amp; Loss</h3>
              <p className="muted" style={{ marginTop: 0 }}>
                {hotelOps
                  ? 'Income minus expenses for a period. Set the dates and location, then Generate.'
                  : 'Income minus expenses for a period. Filters work like Reports: set dates/store, then Generate.'}
              </p>
              <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', marginBottom: 8 }}>
                <input
                  type="date"
                  value={pnlFrom}
                  onChange={(e) => setPnlFrom(e.target.value)}
                  title="From date"
                  aria-label="P&L from date"
                />
                <input
                  type="date"
                  value={pnlTo}
                  onChange={(e) => setPnlTo(e.target.value)}
                  title="To date"
                  aria-label="P&L to date"
                />
                <select
                  value={pnlBranchId}
                  onChange={(e) => setPnlBranchId(e.target.value)}
                  aria-label="P&L branch filter"
                >
                  <option value="">All branches</option>
                  {branches.map((b) => (
                    <option key={b.id} value={b.id}>
                      {b.code} — {b.name}
                    </option>
                  ))}
                </select>
            <select
              value={pnlStoreId || headerStoreId}
              onChange={(e) => setPnlStoreId(e.target.value)}
              aria-label="P&L store filter"
              title={
                !pnlStoreId.trim() && headerStoreId.trim()
                  ? hotelOps
                    ? "Using header location — clear to All locations"
                    : "Using header store context — clear to All stores"
                  : undefined
              }
            >
              <option value="">{hotelOps ? 'All locations' : 'All stores'}</option>
              {stores
                .filter((s) => !pnlBranchId || s.branch_id === pnlBranchId)
                .map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.code} — {s.name}
                  </option>
                ))}
            </select>
                <button
                  type="button"
                  onClick={() =>
                    loadPnl().catch((err: any) => setError(err.message || String(err)))
                  }
                  aria-label="Apply profit and loss filters"
                >
                  Generate
                </button>
              </div>
              <p className="muted" style={{ marginTop: 0 }}>
                {pnl?.mode === 'journals'
                  ? 'For the dates and location you chose'
                  : 'All-time balances'}
              </p>
              <p>Revenue: {fmtMoney(pnl?.revenue ?? pnl?.income)}</p>
              <p>{hotelOps ? 'Cost of supplies' : restaurantOps ? 'Cost of ingredients' : 'Cost of goods'}: {fmtMoney(pnl?.cogs ?? 0)}</p>
              <p>Gross profit: {fmtMoney(pnl?.gross_profit ?? (pnl?.income ?? 0) - (pnl?.cogs ?? 0))}</p>
              <p>Operating expenses: {fmtMoney(pnl?.operating_expenses ?? pnl?.expense)}</p>
              <div className="kpi">{fmtMoney(pnl?.net_profit)}</div>
              <p className="muted" style={{ margin: 0 }}>
                Net profit
              </p>
            </div>
          </div>

          <div className="card" style={{ marginTop: 12 }}>
          <h3 style={{ marginTop: 0 }}>Balance sheet</h3>
          <p className="muted" style={{ fontSize: 13, marginTop: 0 }}>
            What the company owns and owes on the date you choose.
          </p>
          <div className="row" style={{ gap: 8, flexWrap: 'wrap', alignItems: 'flex-end' }}>
            <div>
              <label className="muted" style={{ fontSize: 12, display: 'block' }}>As of</label>
              <input
                type="date"
                value={tbAsOf}
                onChange={(e) => setTbAsOf(e.target.value)}
                aria-label="Balance sheet as of date"
              />
            </div>
            <div>
              <label className="muted" style={{ fontSize: 12, display: 'block' }}>Compare</label>
              <select
                value={bsCompare}
                onChange={(e) => setBsCompare(e.target.value)}
                aria-label="Balance sheet compare"
              >
                <option value="">None</option>
                <option value="prior_period">Prior period</option>
                <option value="prior_year">Prior year</option>
              </select>
            </div>
            <button type="button" className="btn" onClick={() => void loadBalanceSheet()} aria-label="Apply balance sheet filters">
              Generate
            </button>
          </div>
          {balanceSheet ? (
            <>
              <div className="kpis" style={{ marginTop: 12 }}>
                <div className="kpi"><span className="muted">Assets</span><strong>{fmtMoney(Number(balanceSheet.total_assets || 0), currency)}</strong></div>
                <div className="kpi"><span className="muted">Liabilities</span><strong>{fmtMoney(Number(balanceSheet.total_liabilities || 0), currency)}</strong></div>
                <div className="kpi"><span className="muted">Equity</span><strong>{fmtMoney(Number(balanceSheet.total_equity || 0), currency)}</strong></div>
              </div>
              {Array.isArray(balanceSheet.assets) && balanceSheet.assets.length > 0 ? (
                <div className="table-wrap" style={{ marginTop: 8 }}>
                  <table>
                    <thead>
                      <tr>
                        <th>Account</th>
                        <th>Balance</th>
                        {bsCompare ? <th>Prior</th> : null}
                        {bsCompare ? <th>Delta</th> : null}
                      </tr>
                    </thead>
                    <tbody>
                      {(balanceSheet.assets as any[]).slice(0, 12).map((row: any) => (
                        <tr key={String(row.account_id || row.code || row.name)}>
                          <td>{String(row.code || '')} {String(row.name || '')}</td>
                          <td>{fmtMoney(Number(row.balance || 0), currency)}</td>
                          {bsCompare ? <td>{fmtMoney(Number(row.prior_balance || 0), currency)}</td> : null}
                          {bsCompare ? <td>{fmtMoney(Number(row.delta || 0), currency)}</td> : null}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : null}
              <p className="muted" style={{ fontSize: 12, marginBottom: 0 }}>
                {(headerStoreId || pnlBranchId)
                  ? (hotelOps ? 'Limited to the selected location or branch.' : 'Limited to the selected store or branch.')
                  : 'Whole company.'}
              </p>
            </>
          ) : (
            <p className="muted" style={{ marginBottom: 0 }}>Loading balance sheet…</p>
          )}
        </div>

        <div className="card" style={{ marginTop: 12 }}>
          <h3 style={{ marginTop: 0 }}>Cash flow</h3>
          <p className="muted" style={{ fontSize: 13, marginTop: 0 }}>
            Cash in and cash out for the dates you choose.
          </p>
          <div className="row" style={{ gap: 8, flexWrap: 'wrap', alignItems: 'flex-end' }}>
            <div>
              <label className="muted" style={{ fontSize: 12, display: 'block' }}>From</label>
              <input
                type="date"
                value={pnlFrom}
                onChange={(e) => setPnlFrom(e.target.value)}
                aria-label="Cash flow from date"
              />
            </div>
            <div>
              <label className="muted" style={{ fontSize: 12, display: 'block' }}>To</label>
              <input
                type="date"
                value={pnlTo}
                onChange={(e) => setPnlTo(e.target.value)}
                aria-label="Cash flow to date"
              />
            </div>
            <button type="button" className="btn" onClick={() => void loadCashFlow()} aria-label="Apply cash flow filters">
              Generate
            </button>
          </div>
          {cashFlow ? (
            <>
              <div className="kpis" style={{ marginTop: 12 }}>
                <div className="kpi"><span className="muted">Inflows</span><strong>{fmtMoney(Number(cashFlow.inflows || 0), currency)}</strong></div>
                <div className="kpi"><span className="muted">Outflows</span><strong>{fmtMoney(Number(cashFlow.outflows || 0), currency)}</strong></div>
                <div className="kpi"><span className="muted">Net</span><strong>{fmtMoney(Number(cashFlow.net || 0), currency)}</strong></div>
              </div>
              {Array.isArray(cashFlow.lines) && cashFlow.lines.length > 0 ? (
                <div className="table-wrap" style={{ marginTop: 8 }}>
                  <table>
                    <thead>
                      <tr>
                        <th>Line</th>
                        <th>Inflow</th>
                        <th>Outflow</th>
                      </tr>
                    </thead>
                    <tbody>
                      {(cashFlow.lines as any[]).slice(0, 12).map((row: any, i: number) => (
                        <tr key={`${String(row.label || row.account || i)}-${i}`}>
                          <td>{String(row.label || row.account || row.name || '—')}</td>
                          <td>{fmtMoney(Number(row.inflow || 0), currency)}</td>
                          <td>{fmtMoney(Number(row.outflow || 0), currency)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : null}
              <p className="muted" style={{ fontSize: 12, marginBottom: 0 }}>
                {(headerStoreId || pnlBranchId)
                  ? (hotelOps ? 'Limited to the selected location or branch.' : 'Limited to the selected store or branch.')
                  : 'Whole company.'}
              </p>
            </>
          ) : (
            <p className="muted" style={{ marginBottom: 0 }}>
              Loading cash flow… (hidden if you lack reports:read)
            </p>
          )}
        </div>

        <h3 style={{ marginTop: 16 }}>Entries</h3>
          <p className="muted">
            Saved entries for this company. You can undo a manual entry while the books are still open.
            Attach a file to any entry.
          </p>
          <select
            value={journalManageFilter}
            onChange={(e) =>
              setJournalManageFilter(e.target.value as 'all' | 'posted' | 'unposted')
            }
            title="Filter journal list by status"
            aria-label="Journal status filter"
            style={{ marginBottom: 12 }}
          >
            <option value="all">All statuses</option>
            <option value="posted">Posted only</option>
            <option value="unposted">Unposted only</option>
          </select>
          <label style={{ display: 'block', marginBottom: 8 }}>
            Unpost reason{' '}
            <input
              value={unpostReason}
              onChange={(e) => setUnpostReason(e.target.value)}
              placeholder="Required before Unpost"
              title="Reason for undoing this entry"
              aria-label="Journal unpost reason"
              style={{ minWidth: 280 }}
            />
          </label>
          <p className="muted" style={{ marginTop: 0 }}>
            The reason is kept with the entry.
          </p>
          <div className={restaurantOps ? 'list-table-wrap rest-acc-table' : undefined}>
          <table className="table">
            {restaurantOps ? (
              <colgroup>
                <col style={{ width: '32%' }} />
                <col style={{ width: '14%' }} />
                <col style={{ width: '16%' }} />
                <col style={{ width: '16%' }} />
                <col style={{ width: '22%' }} />
              </colgroup>
            ) : null}
            <thead>
              <tr>
                <th>Entry</th>
                {restaurantOps ? null : <th>Description</th>}
                {restaurantOps ? null : <th>Source</th>}
                <th>Status</th>
                <th>Debit</th>
                <th>Credit</th>
                <th>Actions</th>
              </tr>
            </thead>
            <tbody>
              {managedJournals.length === 0 ? (
                <tr>
                  <td colSpan={restaurantOps ? 5 : 7} className="muted">
                    {journals.length === 0
                      ? restaurantOps
                        ? 'No entries yet. Bills, costs, and supplier bills show here when they are posted.'
                        : 'No entries yet'
                      : restaurantOps
                        ? 'No entries for this filter. Choose All statuses to see every entry.'
                        : 'No journals for this filter'}
                  </td>
                </tr>
              ) : (
                managedJournals.map((j) => (
                <tr key={j.id}>
                  <td data-label="Entry">
                    {j.entry_number}
                    {restaurantOps ? (
                      <span className="list-secondary" style={{ display: 'block', fontWeight: 600 }}>
                        {j.description || 'No description'}
                        {' · '}
                        {journalSourceLabel(j.source_type, hotelOps, restaurantOps)}
                      </span>
                    ) : null}
                  </td>
                  {restaurantOps ? null : <td data-label="Description">{j.description}</td>}
                  {restaurantOps ? null : (
                  <td data-label="Source">
                    {(() => {
                      const href = journalSourceHref(j.source_type);
                      const label = journalSourceLabel(j.source_type, hotelOps, restaurantOps);
                      return href ? <a href={href}>{label}</a> : label;
                    })()}
                  </td>
                  )}
                  <td data-label="Status">
                    {restaurantOps
                      ? j.status === 'posted'
                        ? 'Posted'
                        : j.status === 'unposted'
                          ? 'Not posted'
                          : (j.status || '—')
                      : j.status}
                  </td>
                  <td data-label="Debit">{j.total_debit}</td>
                  <td data-label="Credit">{j.total_credit}</td>
                  <td data-label="Actions">
                    <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', alignItems: 'center' }}>
                      {j.can_unpost && j.status === 'posted' && (
                        <button
                          type="button"
                          className="btn-danger"
                          onClick={() => unpostJournal(j.id)}
                          aria-label={`Unpost journal ${j.id}`}
                        >
                          Unpost
                        </button>
                      )}
                      <label style={{ cursor: 'pointer' }}>
                        <span className="muted" style={{ textDecoration: 'underline' }}>
                          Attach
                        </span>
                        <input
                          type="file"
                          style={{ display: 'none' }}
                          aria-label={`Attach journal file ${j.id}`}
                          onChange={(e) => {
                            const f = e.target.files?.[0];
                            if (f) uploadJournalAttachment(j.id, f);
                            e.target.value = '';
                          }}
                        />
                      </label>
                      {j.has_attachment && (
                        <>
                          <button
                            type="button"
                            onClick={() =>
                              setAttachPreview({
                                apiPath: `/accounting/journal-entries/${j.id}/attachment`,
                                title: `Journal attachment — ${j.entry_number || j.id.slice(0, 8)}`,
                              })
                            }
                            aria-label={`Preview journal attachment ${j.id}`}
                          >
                            Preview
                          </button>
                          <button
                            type="button"
                            onClick={() => downloadJournalAttachment(j.id)}
                            aria-label="Download journal attachment"
                          >
                            Download
                          </button>
                          <button
                            type="button"
                            onClick={() => removeJournalAttachment(j.id)}
                            aria-label={`Remove journal attachment ${j.id}`}
                          >
                            Remove file
                          </button>
                        </>
                      )}
                    </div>
                  </td>
                </tr>
                ))
              )}
            </tbody>
          </table>
          </div>
        </>
      )}

      {tab === 'cash' && (
        <>
          <div className="card" style={{ marginBottom: 16, display: 'grid', gap: 8 }}>
            <h3>Cash and bank accounts</h3>
            <p className="muted" style={{ margin: 0 }}>
              Cash and bank accounts used when you record a payment. A bank account needs a bank name.
              For other accounts, use Accounts and reports, then Add account.
            </p>
            <button
              type="button"
              className="list-btn-primary"
              onClick={() => openAddAccount('cash')}
            >
              Add cash or bank account
            </button>
          </div>

          <div className="card" style={{ marginBottom: 16, display: 'grid', gap: 8 }}>
            <h3>Move money</h3>
            <p className="muted" style={{ margin: 0 }}>
              A transfer moves money between cash and bank. A deposit adds money. A withdrawal takes money out.
            </p>
            <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', alignItems: 'center' }}>
              <select
                value={xferKind}
                onChange={(e) => setXferKind(e.target.value)}
                aria-label="Cash transfer kind"
              >
                <option value="transfer">Transfer</option>
                <option value="deposit">Deposit</option>
                <option value="withdrawal">Withdrawal</option>
              </select>
              {(xferKind === 'transfer' || xferKind === 'withdrawal') && (
                <select
                  value={xferFrom}
                  onChange={(e) => setXferFrom(e.target.value)}
                  aria-label="Cash transfer from account"
                >
                  <option value="">From</option>
                  {liquid.map((a) => (
                    <option key={a.id} value={a.id}>
                      {a.code} — {a.name} ({a.balance})
                    </option>
                  ))}
                </select>
              )}
              {(xferKind === 'transfer' || xferKind === 'deposit') && (
                <select
                  value={xferTo}
                  onChange={(e) => setXferTo(e.target.value)}
                  aria-label="Cash transfer to account"
                >
                  <option value="">To</option>
                  {liquid.map((a) => (
                    <option key={a.id} value={a.id}>
                      {a.code} — {a.name} ({a.balance})
                    </option>
                  ))}
                </select>
              )}
              <AmountField
                inline
                value={xferAmount}
                onChange={(e) => setXferAmount(e.target.value)}
                placeholder="Amount"
                aria-label="Cash transfer amount"
              />
              <input
                value={xferRef}
                onChange={(e) => setXferRef(e.target.value)}
                placeholder="Reference"
                aria-label="Cash transfer reference"
              />
              <input
                value={xferNotes}
                onChange={(e) => setXferNotes(e.target.value)}
                placeholder="Notes"
                aria-label="Cash transfer notes"
                title="Optional notes"
              />
              <button type="button" className="btn-ok" onClick={postTransfer} aria-label="Post cash transfer">
                Post
              </button>
            </div>
          </div>

          <h3>Cash and bank</h3>
          <div className={restaurantOps ? 'list-table-wrap rest-cash-table' : undefined}>
          <table className="table">
            {restaurantOps ? (
              <colgroup>
                <col style={{ width: '56%' }} />
                <col style={{ width: '18%' }} />
                <col style={{ width: '26%' }} />
              </colgroup>
            ) : null}
            <thead>
              <tr>
                {restaurantOps ? <th>Account</th> : <th>Code</th>}
                {restaurantOps ? null : <th>Name</th>}
                <th>Kind</th>
                {restaurantOps ? null : <th>Bank</th>}
                <th>Balance</th>
              </tr>
            </thead>
            <tbody>
              {liquid.length === 0 ? (
                restaurantOps ? (
                  <tr>
                    <td colSpan={3} className="muted">
                      No cash or bank accounts yet. Add one when you are ready to record a payment.
                    </td>
                  </tr>
                ) : null
              ) : (
                liquid.map((a) => (
                <tr key={a.id}>
                  {restaurantOps ? (
                    <td data-label="Account">
                      {a.name}
                      <span className="list-secondary" style={{ display: 'block', fontWeight: 600 }}>
                        {a.code}
                        {' · '}
                        {a.bank_name
                          ? `${a.bank_name}${a.bank_branch ? ` / ${a.bank_branch}` : ''}${a.account_number ? ` (#${a.account_number})` : ''}`
                          : 'No bank details'}
                      </span>
                    </td>
                  ) : (
                    <td>{a.code}</td>
                  )}
                  {restaurantOps ? null : <td>{a.name}</td>}
                  <td data-label="Kind">
                    {restaurantOps
                      ? a.is_cash_account
                        ? 'Cash'
                        : a.is_bank_account
                          ? 'Bank'
                          : 'Other'
                      : a.is_cash_account
                        ? 'cash'
                        : a.is_bank_account
                          ? 'bank'
                          : '—'}
                  </td>
                  {restaurantOps ? null : (
                  <td>
                    {a.bank_name || '—'}
                    {a.bank_branch ? ` / ${a.bank_branch}` : ''}
                    {a.account_number ? ` (#${a.account_number})` : ''}
                  </td>
                  )}
                  <td data-label="Balance">{a.balance}</td>
                </tr>
                ))
              )}
            </tbody>
          </table>
          </div>

          <h3 style={{ marginTop: 16 }}>Recent movements</h3>
          <select
            value={xferKindManageFilter}
            onChange={(e) =>
              setXferKindManageFilter(
                e.target.value as 'all' | 'transfer' | 'deposit' | 'withdrawal',
              )
            }
            title="Filter cash movements by kind"
            aria-label="Cash transfer kind filter"
            style={{ marginBottom: 12 }}
          >
            <option value="all">All kinds</option>
            <option value="transfer">Transfer only</option>
            <option value="deposit">Deposit only</option>
            <option value="withdrawal">Withdrawal only</option>
          </select>
          <div className={restaurantOps ? 'list-table-wrap rest-move-table' : undefined}>
          <table className="table">
            {restaurantOps ? (
              <colgroup>
                <col style={{ width: '28%' }} />
                <col style={{ width: '26%' }} />
                <col style={{ width: '26%' }} />
                <col style={{ width: '20%' }} />
              </colgroup>
            ) : null}
            <thead>
              <tr>
                {restaurantOps ? <th>Movement</th> : <th>Kind</th>}
                <th>From</th>
                <th>To</th>
                <th>Amount</th>
                {restaurantOps ? null : <th>Reference</th>}
              </tr>
            </thead>
            <tbody>
              {managedTransfers.length === 0 ? (
                <tr>
                  <td colSpan={restaurantOps ? 4 : 5} className="muted">
                    {transfers.length === 0
                      ? restaurantOps
                        ? 'No movements yet. Post a transfer, deposit, or withdrawal when you are ready.'
                        : 'No transfers for this filter'
                      : restaurantOps
                        ? 'No movements for this filter. Choose All kinds to see every movement.'
                        : 'No transfers for this filter'}
                  </td>
                </tr>
              ) : (
                managedTransfers.map((t) => (
                  <tr key={t.id}>
                    <td data-label={restaurantOps ? 'Movement' : 'Kind'}>
                      {restaurantOps ? (
                        <>
                          {t.kind === 'deposit'
                            ? 'Deposit'
                            : t.kind === 'withdrawal'
                              ? 'Withdrawal'
                              : 'Transfer'}
                          <span className="list-secondary" style={{ display: 'block', fontWeight: 600 }}>
                            {t.reference || 'No reference'}
                          </span>
                        </>
                      ) : (
                        t.kind
                      )}
                    </td>
                    <td data-label="From">
                      {restaurantOps ? (
                        t.from_account ? (
                          <>
                            {t.from_account.name}
                            <span className="list-secondary" style={{ display: 'block', fontWeight: 600 }}>
                              {t.from_account.code}
                            </span>
                          </>
                        ) : (
                          'Not used'
                        )
                      ) : t.from_account ? (
                        `${t.from_account.code} ${t.from_account.name}`
                      ) : (
                        '—'
                      )}
                    </td>
                    <td data-label="To">
                      {restaurantOps ? (
                        t.to_account ? (
                          <>
                            {t.to_account.name}
                            <span className="list-secondary" style={{ display: 'block', fontWeight: 600 }}>
                              {t.to_account.code}
                            </span>
                          </>
                        ) : (
                          'Not used'
                        )
                      ) : t.to_account ? (
                        `${t.to_account.code} ${t.to_account.name}`
                      ) : (
                        '—'
                      )}
                    </td>
                    <td data-label="Amount">{t.amount}</td>
                    {restaurantOps ? null : <td>{t.reference || '—'}</td>}
                  </tr>
                ))
              )}
            </tbody>
          </table>
          </div>
        </>
      )}

      {tab === 'reconcile' && (
        <>
          <p className="muted">
            Match bank statement lines to journal lines. Import a statement or connect a feed, then tick matching rows.
          </p>
          <div className="card" style={{ marginBottom: 16, display: 'grid', gap: 8 }}>
            <h3>New statement</h3>
            <select
              value={reconAccountId}
              onChange={(e) => setReconAccountId(e.target.value)}
              aria-label="Reconcile liquid account"
            >
              {liquid.map((a) => (
                <option key={a.id} value={a.id}>
                  {a.code} — {a.name} ({a.balance})
                </option>
              ))}
            </select>
            <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
              <input
                type="date"
                value={stmtDate}
                onChange={(e) => setStmtDate(e.target.value)}
                title="Statement date"
                aria-label="Statement date"
              />
              <input
                type="date"
                value={lineTxnDate}
                onChange={(e) => setLineTxnDate(e.target.value)}
                title="Statement line txn date"
                aria-label="Statement line txn date"
              />
              <AmountField
                value={opening}
                onChange={(e) => setOpening(e.target.value)}
                placeholder="Opening"
                aria-label="Statement opening balance"
              />
              <AmountField
                value={closing}
                onChange={(e) => setClosing(e.target.value)}
                placeholder="Closing"
                aria-label="Statement closing balance"
              />
              <AmountField
                value={lineAmount}
                onChange={(e) => setLineAmount(e.target.value)}
                placeholder="Line amount (+in/−out)"
                aria-label="Statement line amount"
              />
              <input
                value={lineDesc}
                onChange={(e) => setLineDesc(e.target.value)}
                placeholder="Line desc"
                aria-label="Statement line description"
                title="Optional line description"
              />
              <input
                value={lineExternalRef}
                onChange={(e) => setLineExternalRef(e.target.value)}
                placeholder="Line external ref (optional)"
                aria-label="Statement line external ref"
                title="Optional external ref"
              />
            </div>
            <input
              value={stmtNotes}
              onChange={(e) => setStmtNotes(e.target.value)}
              placeholder="Statement notes (optional)"
              aria-label="Statement notes"
              title="Optional statement notes"
            />
            <button
              onClick={createStatement}
              disabled={!reconAccountId}
              aria-label="Create bank statement"
            >
              Create statement with one line
            </button>
            <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', alignItems: 'center' }}>
              <input
                type="file"
                accept=".csv,.ofx,.qfx,.txt"
                aria-label="Bank statement import file"
                onChange={(e) => setImportFile(e.target.files?.[0] || null)}
              />
              <button
                onClick={importFeed}
                disabled={!reconAccountId || !importFile}
                aria-label="Import bank statement CSV or OFX"
              >
                Import CSV / OFX
              </button>
            </div>
            <p className="muted">
              Bring in a bank file, or match a line by hand. A spreadsheet needs a date and an amount.
            </p>
          </div>

          <div className="card" style={{ marginBottom: 16, display: 'grid', gap: 8 }}>
            <h3>Bank connections</h3>
            <p className="muted">
              Connect a cash or bank account so new bank lines can be brought in. Turning a connection
              off pauses those updates. Remove deletes the connection.
            </p>
            <input aria-label="Bank connection display name" value={connName} onChange={(e) => setConnName(e.target.value)} placeholder="Connection name" />
            <select
              value={connProvider}
              onChange={(e) => setConnProvider(e.target.value)}
              aria-label="Bank connection provider"
            >
              <option value="mock">mock (built-in sample feed)</option>
              <option value="http_json">http_json (GET JSON feed URL)</option>
            </select>
            <input
              aria-label="Bank external account id"
              value={connExtId}
              onChange={(e) => setConnExtId(e.target.value)}
              placeholder="Bank account ID"
              title="The account ID from your bank feed"
            />
            {connProvider === 'http_json' && (
              <>
                <input
                  value={connFeedUrl}
                  onChange={(e) => setConnFeedUrl(e.target.value)}
                  placeholder="https://…/transactions"
                  title="Absolute https feed URL (http only for localhost)"
                  aria-label="Bank feed URL"
                />
                <input
                  type="password"
                  value={connAccessToken}
                  onChange={(e) => setConnAccessToken(e.target.value)}
                  placeholder="Bearer / API token (optional)"
                  title="Optional feed access token (1–128; omit blank to skip)"
                  aria-label="Bank connection access token"
                  autoComplete="off"
                />
              </>
            )}
            <button
              type="button"
              aria-label="Connect bank account"
              onClick={createConnection}
              disabled={!reconAccountId}
            >
              Connect selected liquid account
            </button>
            <select
              value={connectionManageFilter}
              onChange={(e) =>
                setConnectionManageFilter(e.target.value as 'all' | 'active' | 'inactive')
              }
              title="Filter manage bank connection list by status"
              aria-label="Bank connection status filter"
              style={{ marginTop: 8 }}
            >
              <option value="all">All statuses</option>
              <option value="active">Active only</option>
              <option value="inactive">Inactive only</option>
            </select>
            <ul>
              {managedConnections.map((c) => (
                <li key={c.id} style={{ marginBottom: 8 }}>
                  {c.display_name}
                  {c.is_active === false ? (
                    <span className="muted" style={{ marginLeft: 6, fontSize: 12 }}>
                      [inactive]
                    </span>
                  ) : null}{' '}
                  · {c.provider}
                  {c.is_active === false ? ' · inactive' : ' · active'}
                  {c.last_sync_status ? ` · last ${c.last_sync_status}` : ''}{' '}
                  <button
                    type="button"
                    onClick={() => syncConnection(c.id)}
                    disabled={c.is_active === false}
                    title={c.is_active === false ? 'Activate connection before syncing' : undefined}
                    aria-label={`Sync bank connection ${c.id}`}
                  >
                    Sync now
                  </button>{' '}
                  {c.is_active === false ? (
                    <button type="button" className="btn-ok" onClick={() => setConnectionActive(c.id, true)} aria-label={`Activate bank connection ${c.id}`}>
                      Activate
                    </button>
                  ) : (
                    <button
                      type="button"
                      className="btn-danger"
                      onClick={() => setConnectionActive(c.id, false)}
                      aria-label={`Deactivate bank connection ${c.id}`}
                    >
                      Deactivate
                    </button>
                  )}{' '}
                  <button type="button" onClick={() => removeConnection(c.id)} aria-label={`Remove bank connection ${c.id}`}>
                    Remove
                  </button>
                </li>
              ))}
              {!managedConnections.length && (
                <li className="muted">
                  {connections.length ? 'No connections for this filter' : 'No bank connections yet'}
                </li>
              )}
            </ul>
          </div>

          <h3>Statements</h3>
          <select
            value={statementManageFilter}
            onChange={(e) =>
              setStatementManageFilter(
                e.target.value as 'all' | 'draft' | 'in_progress' | 'reconciled'
              )
            }
            title="Filter bank statement list by status"
            aria-label="Bank statement status filter"
            style={{ marginBottom: 12 }}
          >
            <option value="all">All statuses</option>
            <option value="draft">Draft only</option>
            <option value="in_progress">In progress only</option>
            <option value="reconciled">Reconciled only</option>
          </select>
          <div className={restaurantOps ? 'list-table-wrap rest-stmt-table' : undefined}>
          <table className="table">
            {restaurantOps ? (
              <colgroup>
                <col style={{ width: '32%' }} />
                <col style={{ width: '16%' }} />
                <col style={{ width: '16%' }} />
                <col style={{ width: '16%' }} />
                <col style={{ width: '20%' }} />
              </colgroup>
            ) : null}
            <thead>
              <tr>
                {restaurantOps ? <th>Statement</th> : <th>Date</th>}
                {restaurantOps ? null : <th>Status</th>}
                <th>Opening</th>
                <th>Closing</th>
                {restaurantOps ? <th>Left to match</th> : <th>Unmatched</th>}
                {restaurantOps ? <th>Actions</th> : <th />}
              </tr>
            </thead>
            <tbody>
              {managedStatements.map((s) => (
                <tr key={s.id}>
                  {restaurantOps ? (
                    <td data-label="Statement">
                      {formatWhen(s.statement_date) || String(s.statement_date).slice(0, 10)}
                      <span className="list-secondary" style={{ display: 'block', fontWeight: 600 }}>
                        {s.status === 'reconciled'
                          ? 'Matched'
                          : s.status === 'in_progress'
                            ? 'In progress'
                            : s.status === 'draft'
                              ? 'Draft'
                              : s.status || 'Draft'}
                      </span>
                    </td>
                  ) : (
                    <td>{String(s.statement_date).slice(0, 10)}</td>
                  )}
                  {restaurantOps ? null : <td>{s.status}</td>}
                  <td data-label="Opening">{s.opening_balance}</td>
                  <td data-label="Closing">{s.closing_balance}</td>
                  <td data-label={restaurantOps ? 'Left to match' : 'Unmatched'}>{s.unmatched_count}</td>
                  <td data-label={restaurantOps ? 'Actions' : undefined}>
                    <button onClick={() => openStatement(s.id)} aria-label={`Open bank statement ${s.id}`}>Open</button>
                  </td>
                </tr>
              ))}
              {!managedStatements.length && (
                <tr>
                  <td colSpan={restaurantOps ? 5 : 6} className="muted">
                    {statements.length === 0
                      ? restaurantOps
                        ? 'No statements yet. Create a statement when you are ready to match the bank.'
                        : 'No statements for this filter'
                      : restaurantOps
                        ? 'No statements for this filter. Choose All statuses to see every statement.'
                        : 'No statements for this filter'}
                  </td>
                </tr>
              )}
            </tbody>
          </table>
          </div>

          {selected && (
            <div style={{ marginTop: 16 }}>
              <h3>
                Statement {String(selected.statement_date).slice(0, 10)} — {selected.status}
              </h3>
              <button
                onClick={completeStatement}
                disabled={selected.status === 'reconciled'}
                style={{ marginBottom: 12, marginRight: 8 }}
                aria-label="Mark bank statement reconciled"
              >
                Mark reconciled
              </button>
              <button
                onClick={() => autoClear('high')}
                disabled={selected.status === 'reconciled'}
                style={{ marginBottom: 12, marginRight: 8 }}
                aria-label="Auto-clear high confidence matches"
              >
                Auto-clear high confidence
              </button>
              <button
                onClick={() => autoClear('medium')}
                disabled={selected.status === 'reconciled'}
                style={{ marginBottom: 12, marginRight: 8 }}
                aria-label="Auto-clear medium confidence matches"
              >
                Auto-clear medium+
              </button>
              <button
                onClick={() => autoClear('low')}
                disabled={selected.status === 'reconciled'}
                style={{ marginBottom: 12 }}
                aria-label="Auto-clear low confidence matches"
              >
                Auto-clear low+
              </button>

              {(selected.suggestions || []).length > 0 && (
                <div className="card" style={{ marginBottom: 12 }}>
                  <h4>Suggestions</h4>
                  <ul>
                    {(selected.suggestions || []).map((s: any) => (
                      <li key={`${s.statement_line_id}-${s.journal_line_id}`}>
                        [{s.confidence}] {s.entry_number}: bank {s.bank_amount} ↔ book{' '}
                        {s.journal_signed_amount}
                        {s.ref_match ? ' (ref)' : ''} Δ{s.date_delta_days}d{' '}
                        <button onClick={() => applySuggestion(s)} aria-label="Apply bank match suggestion">Apply</button>
                      </li>
                    ))}
                  </ul>
                </div>
              )}

              {(selected.clearing_groups || []).length > 0 && (
                <div className="card" style={{ marginBottom: 12 }}>
                  <h4>Clearing groups</h4>
                  <ul>
                    {(selected.clearing_groups || []).map((g: any) => (
                      <li key={g.id}>
                        {g.statement_line_ids?.length || 0} bank ↔ {g.journal_line_ids?.length || 0}{' '}
                        book = {g.bank_total}{' '}
                        <button onClick={() => dissolveGroup(g.id)} aria-label={`Dissolve clearing group ${g.id}`}>Dissolve</button>
                      </li>
                    ))}
                  </ul>
                </div>
              )}

              <div className="card" style={{ marginBottom: 12 }}>
                <h4>Multi-line clear</h4>
                <p className="muted">
                  Select unmatched bank + book lines whose totals match, then clear as a group.
                </p>
                <p>
                  Bank picked: {pickBank.length} · Book picked: {pickBook.length}
                </p>
                <input
                  value={clearGroupNotes}
                  onChange={(e) => setClearGroupNotes(e.target.value)}
                  placeholder="Clear-group notes (optional)"
                  aria-label="Clear-group notes"
                  title="Optional clear-group notes"
                  style={{ display: 'block', width: '100%', marginBottom: 8 }}
                />
                <button
                  onClick={clearGroup}
                  disabled={!pickBank.length || !pickBook.length}
                  aria-label="Clear selected as group"
                >
                  Clear selected as group
                </button>
              </div>

              <div className="grid">
                <div>
                  <h4>Bank lines</h4>
                  <table className="table">
                    <thead>
                      <tr>
                        <th />
                        <th>Date</th>
                        <th>Amount</th>
                        <th>Desc</th>
                        <th>Status</th>
                        <th />
                      </tr>
                    </thead>
                    <tbody>
                      {(selected.lines || []).map((ln: any) => (
                        <tr key={ln.id}>
                          <td>
                            {ln.status === 'unmatched' && (
                              <input
                                type="checkbox"
                                aria-label={`Bank reconcile pick statement line ${ln.id}`}
                                checked={pickBank.includes(ln.id)}
                                onChange={() => togglePick(pickBank, ln.id, setPickBank)}
                              />
                            )}
                          </td>
                          <td>{String(ln.txn_date).slice(0, 10)}</td>
                          <td>{ln.amount}</td>
                          <td>
                            {ln.description || '—'}
                            {ln.clearing_group_id ? ` [grp]` : ''}
                          </td>
                          <td>{ln.status}</td>
                          <td>
                            {ln.status === 'unmatched' && (
                              <button onClick={() => ignoreLine(ln.id)} aria-label={`Ignore bank statement line ${ln.id}`}>Ignore</button>
                            )}
                            {ln.status === 'matched' && (
                              <button
                                onClick={async () => {
                                  await api(
                                    `/accounting/bank-statements/${selected.id}/lines/${ln.id}/unmatch`,
                                    { method: 'POST' },
                                  );
                                  await openStatement(selected.id);
                                }}
                                aria-label={`Unmatch bank statement line ${ln.id}`}
                              >
                                Unmatch
                              </button>
                            )}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                <div>
                  <h4>Unmatched book lines</h4>
                  <table className="table">
                    <thead>
                      <tr>
                        <th />
                        <th>Entry</th>
                        <th>Signed</th>
                        <th>Desc</th>
                        <th />
                      </tr>
                    </thead>
                    <tbody>
                      {(selected.unmatched_book_lines || []).map((jl: any) => (
                        <tr key={jl.journal_line_id}>
                          <td>
                            <input
                              type="checkbox"
                              checked={pickBook.includes(jl.journal_line_id)}
                              onChange={() =>
                                togglePick(pickBook, jl.journal_line_id, setPickBook)
                              }
                              aria-label={`Bank reconcile pick book line ${jl.journal_line_id}`}
                            />
                          </td>
                          <td>{jl.entry_number}</td>
                          <td>{jl.signed_amount}</td>
                          <td>{jl.description || '—'}</td>
                          <td>
                            {(selected.lines || [])
                              .filter((ln: any) => ln.status === 'unmatched')
                              .slice(0, 1)
                              .map((ln: any) => (
                                <button
                                  key={ln.id}
                                  onClick={() => matchLine(ln.id, jl.journal_line_id)}
                                  aria-label="Match bank line to journal line"
                                >
                                  Match first open
                                </button>
                              ))}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            </div>
          )}
        </>
      )}

      {tab === 'cheques' && (
        <>
          <p className="muted">
            Received cheques are held until you deposit them and they clear. Cheques you issue stay
            outstanding until they clear at the bank.
          </p>
          <div className="card" style={{ marginBottom: 12, display: 'flex', gap: 12, flexWrap: 'wrap', alignItems: 'center' }}>
            <label style={{ display: 'inline-flex', gap: 6, alignItems: 'center' }}>
              Direction
              <select
                aria-label="Cheque direction filter"
                value={chequeDirection}
                onChange={(e) => {
                  const v = e.target.value;
                  setChequeDirection(v);
                  void loadCheques(v, chequeStatus);
                }}
              >
                <option value="">{restaurantOps ? 'All directions' : 'All'}</option>
                <option value="received">{restaurantOps ? 'Received' : 'received'}</option>
                <option value="issued">{restaurantOps ? 'Issued' : 'issued'}</option>
              </select>
            </label>
            <label style={{ display: 'inline-flex', gap: 6, alignItems: 'center' }}>
              Status
              <select
                aria-label="Cheque status filter"
                value={chequeStatus}
                onChange={(e) => {
                  const v = e.target.value;
                  setChequeStatus(v);
                  void loadCheques(chequeDirection, v);
                }}
              >
                <option value="">{restaurantOps ? 'All statuses' : 'All'}</option>
                <option value="pending">{restaurantOps ? 'Waiting' : 'pending'}</option>
                <option value="deposited">{restaurantOps ? 'Deposited' : 'deposited'}</option>
                <option value="cleared">{restaurantOps ? 'Cleared' : 'cleared'}</option>
                <option value="bounced">{restaurantOps ? 'Bounced' : 'bounced'}</option>
                <option value="cancelled">{restaurantOps ? 'Cancelled' : 'cancelled'}</option>
              </select>
            </label>
          </div>
          <div className="card" style={{ marginBottom: 12 }}>
            <label>
              Bounce / Cancel reason{' '}
              <input
                value={chequeActionReason}
                onChange={(e) => setChequeActionReason(e.target.value)}
                placeholder="Required before Bounce or Cancel"
                title="Required bounce/cancel reason"
                aria-label="Cheque bounce cancel reason"
                style={{ minWidth: 280 }}
              />
            </label>
            <p className="muted" style={{ marginTop: 6 }}>
              {restaurantOps
                ? 'A reason is required before you bounce or cancel a cheque. It is kept with the cheque.'
                : 'Appended to cheque notes and journal description (`POST .../bounce|cancel` { reason }).'}
            </p>
          </div>
          <div className={restaurantOps ? 'list-table-wrap rest-cheque-table' : undefined}>
          <table className="table">
            {restaurantOps ? (
              <colgroup>
                <col style={{ width: '40%' }} />
                <col style={{ width: '18%' }} />
                <col style={{ width: '18%' }} />
                <col style={{ width: '24%' }} />
              </colgroup>
            ) : null}
            <thead>
              <tr>
                {restaurantOps ? <th>Cheque</th> : <th>Number</th>}
                {restaurantOps ? null : <th>Dir</th>}
                <th>Status</th>
                <th>Amount</th>
                {restaurantOps ? null : <th>Bank</th>}
                {restaurantOps ? null : <th>Notes</th>}
                <th>Actions</th>
              </tr>
            </thead>
            <tbody>
              {cheques.map((c) => (
                <tr key={c.id}>
                  {restaurantOps ? (
                    <td data-label="Cheque">
                      {c.cheque_number}
                      <span className="list-secondary" style={{ display: 'block', fontWeight: 600 }}>
                        {c.direction === 'issued' ? 'Issued' : 'Received'}
                        {' · '}
                        {c.bank_name || 'No bank name'}
                        {c.notes ? ` · ${c.notes}` : ' · No notes'}
                      </span>
                    </td>
                  ) : (
                    <td>{c.cheque_number}</td>
                  )}
                  {restaurantOps ? null : <td>{c.direction}</td>}
                  <td data-label="Status">
                    {restaurantOps
                      ? c.status === 'deposited'
                        ? 'Deposited'
                        : c.status === 'cleared'
                          ? 'Cleared'
                          : c.status === 'bounced'
                            ? 'Bounced'
                            : c.status === 'cancelled'
                              ? 'Cancelled'
                              : 'Waiting'
                      : c.status}
                  </td>
                  <td data-label="Amount">{c.amount}</td>
                  {restaurantOps ? null : <td>{c.bank_name || '—'}</td>}
                  {restaurantOps ? null : (
                  <td className="muted" style={{ maxWidth: 240, whiteSpace: 'pre-wrap' }}>
                    {c.notes || '—'}
                  </td>
                  )}
                  <td data-label="Actions" style={restaurantOps ? undefined : { display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                    {c.direction === 'received' && c.status === 'pending' && (
                      <button className="btn-ok" onClick={() => chequeAction(c.id, 'deposit')} aria-label={`Deposit cheque ${c.id}`}>Deposit</button>
                    )}
                    {(c.status === 'pending' || c.status === 'deposited') && (
                      <button className="btn-ok" onClick={() => chequeAction(c.id, 'clear')} aria-label={`Clear cheque ${c.id}`}>Clear</button>
                    )}
                    {c.status !== 'bounced' && c.status !== 'cancelled' && (
                      <button
                        className="btn-danger"
                        onClick={() => chequeAction(c.id, 'bounce')}
                        aria-label={`Bounce cheque ${c.id}`}
                      >
                        Bounce
                      </button>
                    )}
                    {c.direction === 'issued' && c.status === 'pending' && (
                      <button
                        className="btn-danger"
                        onClick={() => chequeAction(c.id, 'cancel')}
                        aria-label={`Cancel cheque ${c.id}`}
                      >
                        Cancel
                      </button>
                    )}
                  </td>
                </tr>
              ))}
              {!cheques.length && (
                <tr>
                  <td colSpan={restaurantOps ? 4 : 7} className="muted">
                    {restaurantOps
                      ? 'No cheques yet. A cheque shows here after you record a customer or supplier payment by cheque.'
                      : 'No cheques — record a customer/supplier payment with method cheque'}
                  </td>
                </tr>
              )}
            </tbody>
          </table>
          </div>
        </>
      )}
      {acctFormOpen ? (
        <FormModal
          title={editAcctId ? 'Edit account' : 'Add account'}
          busy={acctSaveBusy}
          dirty={Boolean(
            newAcctCode.trim() ||
              newAcctName.trim() ||
              editAcctName.trim() ||
              newBankName.trim() ||
              newAcctNumber.trim() ||
              newBankBranch.trim() ||
              newAcctParent.trim(),
          )}
          headerClose={false}
          closeLabel="Cancel"
          closeAriaLabel="Cancel account form"
          onClose={() => {
            if (acctSaveBusy) return;
            setAcctFormOpen(false);
          }}
          footer={
            <button
              type="button"
              className="list-btn-primary"
              onClick={createLiquidAccount}
              disabled={acctSaveBusy || (!editAcctId && !newAcctCode.trim()) || !(editAcctId ? editAcctName.trim() : newAcctName.trim())}
              aria-label="Create liquid account"
            >
              {acctSaveBusy ? 'Saving…' : 'Save'}
            </button>
          }
        >
          <p className="muted" style={{ marginTop: 0 }}>
            Code and type cannot be changed after save. Tenant and company come from your sign-in, not this form.
          </p>
          <div className="erp-form-grid">
            <label>
              Code
              <input
                value={newAcctCode}
                onChange={(e) => setNewAcctCode(e.target.value)}
                placeholder="Code (e.g. 1001)"
                style={{ width: '100%' }}
                aria-label="Account code"
                title="Account code"
                disabled={Boolean(editAcctId)}
                aria-invalid={Boolean(acctFieldErrors.code)}
              />
            </label>
            {acctFieldErrors.code ? (
              <p className="list-toast err" role="alert">
                {acctFieldErrors.code}
              </p>
            ) : null}
            <label>
              Name
              <input
                value={editAcctId ? editAcctName : newAcctName}
                onChange={(e) => {
                  setNewAcctName(e.target.value);
                  setEditAcctName(e.target.value);
                }}
                placeholder="Name (e.g. Petty Cash)"
                aria-label="Account name"
                title="Account display name"
                aria-invalid={Boolean(acctFieldErrors.name)}
              />
            </label>
            {acctFieldErrors.name ? (
              <p className="list-toast err" role="alert">
                {acctFieldErrors.name}
              </p>
            ) : null}
            <label>
              Type
              <select
                value={newAcctKind === 'cash' || newAcctKind === 'bank' ? 'asset' : newAcctType}
                onChange={(e) => setNewAcctType(e.target.value)}
                aria-label="Account type"
                disabled={Boolean(editAcctId) || newAcctKind === 'cash' || newAcctKind === 'bank'}
                aria-invalid={Boolean(acctFieldErrors.account_type)}
              >
                <option value="asset">Asset (what you own)</option>
                <option value="liability">Liability (what you owe)</option>
                <option value="equity">Equity (owner&apos;s funds)</option>
                <option value="income">Income</option>
                <option value="expense">Expense</option>
              </select>
            </label>
            {acctFieldErrors.account_type ? (
              <p className="list-toast err" role="alert">
                {acctFieldErrors.account_type}
              </p>
            ) : null}
            <label>
              Cash or bank
              <select
                value={newAcctKind}
                onChange={(e) => {
                  setNewAcctKind(e.target.value);
                  if (e.target.value === 'cash' || e.target.value === 'bank') setNewAcctType('asset');
                }}
                aria-label="Liquid account kind"
                disabled={Boolean(editAcctId)}
              >
                <option value="">Not cash or bank (GL)</option>
                <option value="cash">Cash</option>
                <option value="bank">Bank</option>
              </select>
            </label>
            <label>
              Parent account
              <select
                value={newAcctParent}
                onChange={(e) => setNewAcctParent(e.target.value)}
                aria-label="Parent account"
                aria-invalid={Boolean(acctFieldErrors.parent_id)}
              >
                <option value="">None (top level)</option>
                {activeAccounts
                  .filter((a) => {
                    if (editAcctId && a.id === editAcctId) return false;
                    const t = newAcctKind === 'cash' || newAcctKind === 'bank' ? 'asset' : newAcctType;
                    return !a.account_type || a.account_type === t;
                  })
                  .map((a) => (
                    <option key={a.id} value={a.id}>
                      {a.code} — {a.name}
                    </option>
                  ))}
              </select>
            </label>
            {acctFieldErrors.parent_id ? (
              <p className="list-toast err" role="alert">
                {acctFieldErrors.parent_id}
              </p>
            ) : null}
            {newAcctKind === 'bank' && (
              <>
                <label>
                  Bank name
                  <input
                    value={newBankName}
                    onChange={(e) => setNewBankName(e.target.value)}
                    placeholder="Bank name"
                    aria-label="Bank name"
                    aria-invalid={Boolean(acctFieldErrors.bank_name)}
                  />
                </label>
                {acctFieldErrors.bank_name ? (
                  <p className="list-toast err" role="alert">
                    {acctFieldErrors.bank_name}
                  </p>
                ) : null}
                <label>
                  Account number
                  <input
                    value={newAcctNumber}
                    onChange={(e) => setNewAcctNumber(e.target.value)}
                    placeholder="Account number"
                    aria-label="Bank account number"
                  />
                </label>
                <label>
                  Branch
                  <input
                    value={newBankBranch}
                    onChange={(e) => setNewBankBranch(e.target.value)}
                    placeholder="Branch"
                    aria-label="Bank branch"
                  />
                </label>
              </>
            )}
            {acctFieldErrors.company ? (
              <p className="list-toast err" role="alert">
                {acctFieldErrors.company}
              </p>
            ) : null}
          </div>
        </FormModal>
      ) : null}
      {attachPreview && (
        <AttachmentPreview
          open
          apiPath={attachPreview.apiPath}
          title={attachPreview.title}
          onClose={() => setAttachPreview(null)}
          onError={(msg) => setError(msg)}
        />
      )}
    </div>
  );
}
