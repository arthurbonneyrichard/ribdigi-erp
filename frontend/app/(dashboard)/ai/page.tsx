'use client';

import { useEffect, useRef, useState } from 'react';
import Link from 'next/link';
import PageHeader from '../../../components/PageHeader';
import { api, apiFetch } from '../../../lib/api';
import { getMe } from '../../../lib/meCache';
import { isHotelIndustry } from '../../../lib/tenantNav';
import { normalizeIndustry } from '../../../lib/industries';
import { triggerBlobDownload } from '../../../lib/attachments';
import { currencySign, formatWhen, plainLabel } from '../../../lib/format';
import { AmountField } from '../../../components/AmountField';
import { useStoreContext } from '../../../lib/storeContext';
import { useCompanyFormat } from '../../../lib/useCompanyFormat';
import './ai-ui.css';

function amountText(value: unknown): string {
  if (value == null || value === '') return 'not found';
  const n = Number(value);
  if (!Number.isFinite(n)) return String(value);
  const body = n.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  return `${currencySign()} ${body}`;
}

function groupText(counts: Record<string, number> | undefined): string {
  const entries = Object.entries(counts || {});
  if (!entries.length) return 'none yet';
  return entries.map(([key, count]) => `${plainLabel(key)} ${count}`).join(', ');
}

export default function Page() {
  const { storeId: ctxStoreId, setStoreId: setCtxStoreId } = useStoreContext();
  const [hotelOps, setHotelOps] = useState(false);
  const [restaurantOps, setRestaurantOps] = useState(false);
  const [q, setQ] = useState('');
  const [thread, setThread] = useState<{ who: 'me' | 'ai'; text: string }[]>([]);
  const [pending, setPending] = useState(0);
  const chatRef = useRef<HTMLElement>(null);
  const threadRef = useRef<HTMLDivElement>(null);
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');
  const [digestBusy, setDigestBusy] = useState(false);
  const [predBusy, setPredBusy] = useState(false);
  const [draftPrBusy, setDraftPrBusy] = useState(false);
  const [lastAtRisk, setLastAtRisk] = useState<any[]>([]);
  const [includeOpenPr, setIncludeOpenPr] = useState(false);
  const [predictionNotes, setPredictionNotes] = useState('');
  const [predictionRiskReason, setPredictionRiskReason] = useState('');
  const [minConfidence, setMinConfidence] = useState('');
  const [lastDocExtract, setLastDocExtract] = useState<any | null>(null);
  const [documentType, setDocumentType] = useState<'auto' | 'receipt' | 'invoice' | 'purchase_order'>('auto');
  const [expectedAmount, setExpectedAmount] = useState('');
  const [draftExpenseBusy, setDraftExpenseBusy] = useState(false);
  const [draftPiBusy, setDraftPiBusy] = useState(false);
  const [tmplName, setTmplName] = useState('');
  const [reportPeriod, setReportPeriod] = useState('');
  const [analysisFromDate, setAnalysisFromDate] = useState('');
  const [analysisToDate, setAnalysisToDate] = useState('');
  const [draftDocDate, setDraftDocDate] = useState('');
  const [draftDocDescription, setDraftDocDescription] = useState('');
  const [draftDocCategoryId, setDraftDocCategoryId] = useState('');
  const [draftDocStoreId, setDraftDocStoreId] = useState('');
  const [draftDocBranchId, setDraftDocBranchId] = useState('');
  const [draftDocDepartmentId, setDraftDocDepartmentId] = useState('');
  const [draftDocPurchaseOrderId, setDraftDocPurchaseOrderId] = useState('');
  const [draftDocSupplierId, setDraftDocSupplierId] = useState('');
  const [expenseCategories, setExpenseCategories] = useState<any[]>([]);
  const [stores, setStores] = useState<any[]>([]);
  const [branches, setBranches] = useState<any[]>([]);
  const [departments, setDepartments] = useState<any[]>([]);
  const [suppliers, setSuppliers] = useState<any[]>([]);
  const [customers, setCustomers] = useState<any[]>([]);
  const [assistCustomerId, setAssistCustomerId] = useState('');
  const [chatAvailable, setChatAvailable] = useState(false);
  const [aiStatusNote, setAiStatusNote] = useState('');

  useEffect(() => {
    getMe()
      .then((me) => {
        setHotelOps(isHotelIndustry(me.data?.industry));
        setRestaurantOps(normalizeIndustry(me.data?.industry) === 'restaurant');
      })
      .catch(() => {
        setHotelOps(false);
        setRestaurantOps(false);
      });
  }, []);

  useEffect(() => {
    api('/ai/status')
      .then((r) => {
        setChatAvailable(Boolean(r.data?.chat_available));
        setAiStatusNote(
          r.data?.chat_available
            ? 'Notes from your own records, and you can ask a question below.'
            : 'Notes worked out from your own records. Nothing is sent outside the company.',
        );
      })
      .catch(() => {
        setChatAvailable(false);
        setAiStatusNote('Notes worked out from your own records. Nothing is sent outside the company.');
      });
    api('/expenses/categories')
      .then((r) => setExpenseCategories(r.data || []))
      .catch(() => setExpenseCategories([]));
    api('/stores')
      .then((r) => setStores(r.data || []))
      .catch(() => setStores([]));
    api('/branches')
      .then((r) => setBranches(r.data || []))
      .catch(() => setBranches([]));
    api('/departments')
      .then((r) => setDepartments(r.data || []))
      .catch(() => setDepartments([]));
    api('/suppliers')
      .then((r) => setSuppliers(r.data || []))
      .catch(() => setSuppliers([]));
    api('/customers')
      .then((r) => setCustomers(r.data || []))
      .catch(() => setCustomers([]));
  }, []);

  // Prefer header store for AI draft expense/invoice attribution.
  useEffect(() => {
    if (!ctxStoreId) return;
    setDraftDocStoreId((prev) => prev || ctxStoreId);
  }, [ctxStoreId]);

  useEffect(() => {
    if (!draftDocStoreId) return;
    const st = stores.find((s) => s.id === draftDocStoreId);
    if (st?.branch_id) setDraftDocBranchId(st.branch_id);
  }, [draftDocStoreId, stores]);

  // Every answer on this page arrives as a reply in the conversation.
  function setA(text: string) {
    if (text) setThread((t) => [...t, { who: 'ai', text }]);
  }

  async function ask(question: string, task: () => Promise<void>) {
    setThread((t) => [...t, { who: 'me', text: question }]);
    setPending((n) => n + 1);
    chatRef.current?.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
    try {
      await task();
    } finally {
      setPending((n) => n - 1);
    }
  }

  function send() {
    const text = q.trim();
    if (!text || pending) return;
    setQ('');
    void ask(text, go);
  }

  useEffect(() => {
    const el = threadRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [thread, pending, error, message]);

  async function go() {
    const message = q.trim();
    if (!message) {
      setError('AI chat message is required.');
      setMessage('');
      setA('');
      return;
    }
    setError('');
    setMessage('');
    setA('');
    try {
      const r = await api('/ai/chat', { method: 'POST', body: JSON.stringify({ message }) });
      setA(r.data?.answer || r.data?.reply || JSON.stringify(r.data));
    } catch (err: any) {
      setError(err.message || 'AI assistant unavailable');
    }
  }

  async function loadInsights() {
    setError('');
    setMessage('');
    try {
      const r = await api('/ai/insights');
      const signals = r.data?.signals || [];
      if (signals.length) {
        setA(
          signals
            .map((s: any) => {
              const detail = s.detail ? ` — ${s.detail}` : '';
              return `• ${s.headline || ''}${detail}`;
            })
            .join('\n')
        );
      } else {
        setA((r.data?.insights || []).join('\n'));
      }
      setMessage(
        signals.some((s: any) => s.kind === 'action' || s.kind === 'sales_spike' || s.kind === 'sales_drop' || s.kind === 'expense_anomaly')
          ? hotelOps
            ? 'Loaded composed rule-based insights (sales, expenses, supply reorder actions).'
            : restaurantOps
              ? 'Loaded composed rule-based insights (bills, costs, ingredient reorder actions).'
              : 'Loaded composed rule-based insights (sales, expenses, restock actions).'
          : 'Loaded rule-based insights.'
      );
    } catch (err: any) {
      setError(err.message || 'Unable to load insights');
    }
  }

  async function emailInsightDigest() {
    setError('');
    setMessage('');
    setDigestBusy(true);
    try {
      const r = await api('/ai/insights/digest', { method: 'POST', body: '{}' });
      const data = r.data || {};
      setA((data.insights || []).join('\n'));
      setMessage(
        data.sent
          ? 'Weekly AI insight digest emailed to your account.'
          : 'Digest generated, but email delivery is disabled or unavailable.'
      );
    } catch (err: any) {
      setError(err.message || 'Unable to email the insight digest');
    } finally {
      setDigestBusy(false);
    }
  }

  async function loadSecurityAlerts() {
    setError('');
    setMessage('');
    try {
      const r = await api('/ai/security/alerts?scan=true');
      const rows = r.data?.alerts || [];
      setA(
        rows
          .map((x: any) => `${x.title || plainLabel(x.kind)} (risk ${x.risk_score ?? '—'})`)
          .join('\n') || 'No security alerts'
      );
    } catch (err: any) {
      setError(err.message || 'Unable to load security alerts');
    }
  }

  async function loadInventoryPredictions() {
    setError('');
    setMessage('');
    setPredBusy(true);
    try {
      const r = await api('/ai/inventory/low-stock-prediction?days_ahead=14');
      const lines = r.data?.at_risk || [];
      setLastAtRisk(lines);
      setA(
        lines.length
          ? lines
              .slice(0, 20)
              .map(
                (x: any) =>
                  `${x.sku || x.product_name || (hotelOps ? 'Supply' : restaurantOps ? 'Ingredient' : 'Product')}: about ${x.days_to_stockout ?? '—'} ${hotelOps ? 'days on hand' : restaurantOps ? 'days of ingredients left' : 'days of stock left'}. Suggested order ${x.suggested_order_qty ?? '—'}. ${plainLabel(x.risk_reason)}`
              )
              .join('\n')
          : hotelOps
            ? 'No at-risk supplies in the prediction window'
            : restaurantOps
              ? 'No at-risk ingredients in the prediction window'
              : 'No at-risk products in the prediction window'
      );
      if (!lines.length) {
        setMessage('No at-risk lines — nothing to turn into draft PRs yet.');
      }
    } catch (err: any) {
      setError(err.message || 'Unable to load inventory predictions');
    } finally {
      setPredBusy(false);
    }
  }

  async function createDraftPrsFromPredictions() {
    setError('');
    setMessage('');
    setDraftPrBusy(true);
    try {
      const body: Record<string, unknown> = {
        days_ahead: 14,
        notes: predictionNotes.trim() || null,
        include_open: includeOpenPr,
      };
      const mc = minConfidence.trim() === '' ? null : Number(minConfidence);
      if (mc != null && Number.isFinite(mc)) {
        body.min_confidence = mc;
      } else if (minConfidence.trim() !== '') {
        setError('Min confidence must be a number from 0 to 1');
        return;
      }
      // Prefer lines already loaded so the UI matches what the user saw.
      // Slim to AiLowStockPredictionLine allow-list (extra=forbid on API).
      if (lastAtRisk.length) {
        body.lines = lastAtRisk.map((x: any) => ({
          product_id: String(x.product_id || '').trim(),
          confidence: x.confidence,
          suggested_order_qty: x.suggested_order_qty,
          recommended_order_qty: x.recommended_order_qty,
          warehouse_id: x.warehouse_id ? String(x.warehouse_id).trim() : null,
          preferred_supplier_id: x.preferred_supplier_id
            ? String(x.preferred_supplier_id).trim()
            : null,
          notes: String(x.notes || '').trim() || null,
          // Optional UI override; else prediction risk_reason; blank → null (omit).
          risk_reason:
            predictionRiskReason.trim() ||
            (typeof x.risk_reason === 'string' ? x.risk_reason.trim() : '') ||
            null,
        }));
      }
      if (!window.confirm('Create draft purchase request(s) from these predictions?')) {
        return;
      }
      const r = await api('/ai/inventory/low-stock-prediction/requests', {
        method: 'POST',
        body: JSON.stringify(body),
      });
      const created = r.data?.created || [];
      const skipped = r.data?.skipped || [];
      const nums = created.map((p: any) => p.request_number).filter(Boolean).join(', ');
      if (created.length) {
        setMessage(
          `Created draft PR(s): ${nums || created.length}. Open Purchasing → Requests to submit.`
        );
        setPredictionNotes('');
        setPredictionRiskReason('');
        setA(
          [
            `Draft purchase request(s) created: ${nums || created.length}`,
            skipped.length ? `Skipped ${skipped.length} line(s)` : '',
          ]
            .filter(Boolean)
            .join('\n')
        );
      } else {
        setMessage(r.message || 'No draft purchase requests created (nothing eligible).');
        setA(
          skipped.length
            ? skipped
                .slice(0, 10)
                .map((row: any) => `${row.sku || row.product_name || 'A product'}: ${plainLabel(row.reason || row.message || 'not eligible')}`)
                .join('\n')
            : 'No at-risk lines eligible for draft PRs'
        );
      }
    } catch (err: any) {
      const detail = err.detail;
      const skipped = detail?.skipped || [];
      if (skipped.length) {
        setA(
          skipped
            .slice(0, 20)
            .map((s: any) => `${s.sku || s.product_name || 'A product'}: ${plainLabel(s.reason)}`)
            .join('\n')
        );
        setError(
          `${detail?.message || err.message || 'No lines eligible'}. Tick “Include items already on an open purchase request” to add them anyway.`
        );
      } else {
        setError(err.message || 'Unable to create draft purchase requests');
      }
    } finally {
      setDraftPrBusy(false);
    }
  }

  async function loadSalesAnalysis() {
    setError('');
    setMessage('');
    try {
      const params = new URLSearchParams();
      if (analysisFromDate) params.set('from_date', analysisFromDate);
      if (analysisToDate) params.set('to_date', analysisToDate);
      const qs = params.toString() ? `?${params.toString()}` : '';
      const r = await api(`/ai/sales/analysis${qs}`);
      const d = r.data || {};
      setA(
        [
          `Next month forecast: ${amountText(d.trend?.forecast_next_month)}`,
          `Customers reviewed: ${d.rfm?.customer_count ?? 0}. Groups: ${groupText(d.rfm?.segment_counts)}`,
          `${hotelOps ? 'Supplies' : restaurantOps ? 'Menu items' : 'Products'} often bought together: ${(d.affinity || []).length}`,
          `Busiest hours: ${(d.peaks?.hours || []).map((h: any) => `${String(h.hour).padStart(2, '0')}:00`).filter(Boolean).join(', ') || 'none yet'}`,
        ].join('\n')
      );
    } catch (err: any) {
      setError(err.message || 'Unable to load sales analysis');
    }
  }

  async function loadExpenseAnalysis() {
    setError('');
    setMessage('');
    try {
      const params = new URLSearchParams();
      if (analysisFromDate) params.set('from_date', analysisFromDate);
      if (analysisToDate) params.set('to_date', analysisToDate);
      const qs = params.toString() ? `?${params.toString()}` : '';
      const r = await api(`/ai/expenses/analysis${qs}`);
      const d = r.data || {};
      setA(
        [
          `Budget alerts: ${(d.budget_variance_alerts || []).length}`,
          `Unusual: ${(d.unusual_expenses || []).length}`,
          ...(d.cost_optimization_suggestions || []).slice(0, 5),
        ].join('\n')
      );
    } catch (err: any) {
      setError(err.message || 'Unable to load expense analysis');
    }
  }

  async function generateReport() {
    setError('');
    setMessage('');
    try {
      const prompt = q.trim() || 'monthly sales for this month';
      const period = reportPeriod.trim() ? reportPeriod.trim() : null;
      const r = await api('/ai/reports/generate', {
        method: 'POST',
        body: JSON.stringify({ prompt, format: 'csv', period }),
      });
      const d = r.data || {};
      if (d.mapped === false) {
        const options = (d.closest || d.supported || [])
          .map((row: { label?: string; report_type?: string }) => row.label || row.report_type)
          .filter(Boolean)
          .join(', ');
        setA([d.follow_up || d.message, options].filter(Boolean).join('\n'));
        setMessage(d.message || 'Choose a supported report');
        return;
      }
      setA(
        [
          `${plainLabel(d.report_type) || 'Report'} for ${d.period_label || 'this period'}. ${d.row_count ?? 0} rows.`,
          'Use Export CSV for the full file.',
        ].join('\n')
      );
    } catch (err: any) {
      setError(err.message || 'Unable to generate report');
    }
  }

  async function exportReport() {
    setError('');
    setMessage('');
    try {
      const prompt = q.trim() || 'monthly sales for this month';
      const period = reportPeriod.trim() ? reportPeriod.trim() : null;
      const res = await apiFetch('/ai/reports/export', {
        method: 'POST',
        body: JSON.stringify({ prompt, format: 'csv', period }),
      });
      if (!res.ok) {
        const body = await res.json().catch(() => ({}));
        const detail = body.detail;
        throw new Error(
          typeof detail === 'string'
            ? detail
            : Array.isArray(detail)
              ? detail.map((d: any) => (typeof d === 'string' ? d : d.msg || 'Check the report request and try again.')).join('; ')
              : body.message || 'Export failed'
        );
      }
      const blob = await res.blob();
      const cd = res.headers.get('Content-Disposition') || '';
      const match = cd.match(/filename="?([^"]+)"?/);
      const filename = match?.[1] || 'ai-report.csv';
      triggerBlobDownload(blob, filename);
      setMessage(`AI report CSV downloaded (${filename})`);
      setA(`Downloaded ${filename}.`);
    } catch (err: any) {
      setError(err.message || 'Unable to export AI report');
    }
  }

  async function saveReportTemplate() {
    const name = tmplName.trim();
    if (!name) {
      setError('AI report template name is required.');
      setMessage('');
      return;
    }
    const prompt = q.trim();
    if (!prompt) {
      setError('AI report prompt is required.');
      setMessage('');
      return;
    }
    setError('');
    setMessage('');
    try {
      const r = await api('/ai/reports/templates', {
        method: 'POST',
        body: JSON.stringify({ name, prompt, format: 'csv' }),
      });
      const d = r.data || {};
      setMessage(`Saved “${d.name}”.`);
      setA(`Saved “${d.name}” as a ${plainLabel(d.report_type) || 'report'} template.`);
    } catch (err: any) {
      setError(err.message || 'Unable to save report template');
    }
  }

  async function customerAssist() {
    setError('');
    setMessage('');
    try {
      const prompt = q.trim() || 'overview of best customers and churn';
      const r = await api('/ai/customer/assist', {
        method: 'POST',
        body: JSON.stringify({
          query: prompt,
          customer_id: assistCustomerId.trim() || null,
        }),
      });
      const d = r.data || {};
      setA(
        [
          d.answer || '',
          `Strong customers: ${(d.best_customers || []).length}. High chance of leaving: ${(d.churn_risks || []).filter((c: any) => c.risk_level === 'high').length}. Offers: ${(d.promotions || []).length}.`,
        ].join('\n')
      );
    } catch (err: any) {
      setError(err.message || 'Unable to run customer assistant');
    }
  }

  async function analyzeDocument(file: File) {
    setError('');
    setMessage('');
    setLastDocExtract(null);
    setDraftDocPurchaseOrderId('');
    setDraftDocSupplierId('');
    try {
      const fd = new FormData();
      fd.append('file', file);
      fd.append('document_type', documentType);
      const amt = expectedAmount.trim();
      if (amt !== '') {
        const n = Number(amt);
        if (!Number.isFinite(n)) {
          setError('Expected amount must be a finite number');
          return;
        }
        fd.append('expected_amount', String(n));
      }
      const r = await api('/ai/documents/analyze', { method: 'POST', body: fd });
      const d = r.data || {};
      setLastDocExtract(d);
      const rawDate = String(d.extracted?.expense_date || '').trim();
      setDraftDocDate(rawDate.length >= 10 ? rawDate.slice(0, 10) : '');
      setDraftDocDescription(String(d.extracted?.description || '').trim());
      setDraftDocCategoryId(
        String(d.extracted?.category_id || d.category_suggestion?.category_id || '').trim(),
      );
      setDraftDocPurchaseOrderId(
        String(d.matches?.purchase_orders?.[0]?.purchase_order_id || '').trim(),
      );
      setDraftDocSupplierId(
        String(d.matches?.purchase_orders?.[0]?.supplier_id || '').trim(),
      );
      setA(
        [
          `Read as ${plainLabel(d.document_type) || 'a document'}.`,
          `Amount ${amountText(d.extracted?.amount)}. Date ${formatWhen(d.extracted?.expense_date) || 'not found'}. Payee ${d.extracted?.payee || 'not found'}.`,
          `Category ${d.extracted?.category || d.category_suggestion?.category || 'not found'}.`,
          `Matched ${(d.matches?.parties || []).length} supplier or customer and ${(d.matches?.purchase_orders || []).length} purchase order.`,
          `Checks: ${(d.discrepancies || []).map((x: any) => plainLabel(x.code || x.message)).filter(Boolean).join(', ') || 'none'}.`,
          d.apply_hint || '',
        ].join('\n')
      );
    } catch (err: any) {
      setError(err.message || 'Unable to analyze document');
    }
  }

  async function createDraftExpenseFromDoc() {
    if (!lastDocExtract?.extracted) {
      setError('Analyze a receipt/invoice first');
      return;
    }
    const ex = lastDocExtract.extracted;
    if (ex.amount == null || Number(ex.amount) <= 0) {
      setError('Extracted amount is missing — cannot create draft expense');
      return;
    }
    setError('');
    setMessage('');
    setDraftExpenseBusy(true);
    try {
      const expenseDate = draftDocDate.trim() || String(ex.expense_date || '').trim() || null;
      const r = await api('/ai/documents/create-expense', {
        method: 'POST',
        body: JSON.stringify({
          amount: Number(ex.amount),
          payee: String(ex.payee || '').trim() || null,
          description: draftDocDescription.trim() || null,
          reference: String(ex.reference || '').trim() || null,
          expense_date: expenseDate,
          category_id: draftDocCategoryId.trim() || null,
          category:
            String(ex.category || lastDocExtract.category_suggestion?.category || '').trim() ||
            null,
          payment_method: 'cash',
          store_id: draftDocStoreId.trim() || null,
          branch_id: draftDocBranchId.trim() || null,
          department_id: draftDocDepartmentId.trim() || null,
        }),
      });
      const exp = r.data?.expense || r.data;
      setMessage(
        `Draft expense ${exp?.reference || exp?.id || ''} created (${exp?.status || 'pending'}) — open Expenses to review/approve.`
      );
    } catch (err: any) {
      setError(err.message || 'Unable to create draft expense');
    } finally {
      setDraftExpenseBusy(false);
    }
  }

  async function createDraftPurchaseInvoiceFromDoc() {
    const poId = draftDocPurchaseOrderId.trim();
    if (!poId) {
      setError('No matched purchase order — analyze an invoice that references a PO number first');
      return;
    }
    const poMatch =
      (lastDocExtract?.matches?.purchase_orders || []).find(
        (m: any) => String(m.purchase_order_id) === poId,
      ) || lastDocExtract?.matches?.purchase_orders?.[0];
    const ex = lastDocExtract?.extracted || {};
    setError('');
    setMessage('');
    setDraftPiBusy(true);
    try {
      const invoiceDate = draftDocDate.trim() || String(ex.expense_date || '').trim() || null;
      const r = await api('/ai/documents/create-purchase-invoice', {
        method: 'POST',
        body: JSON.stringify({
          purchase_order_id: poId,
          supplier_id: draftDocSupplierId.trim() || null,
          supplier_invoice_number: String(ex.reference || '').trim() || null,
          notes: String(ex.description || '').trim() || null,
          invoice_date: invoiceDate,
          is_reverse_charge: false,
        }),
      });
      const inv = r.data?.purchase_invoice || r.data;
      const poNum = r.data?.po_number || poMatch?.po_number || '';
      setMessage(
        `Draft purchase invoice ${inv?.invoice_number || inv?.id || ''} created from ${poNum} (${inv?.status || 'draft'}) — open Purchasing → Invoices to review/approve.`
      );
    } catch (err: any) {
      setError(err.message || 'Unable to create draft purchase invoice');
    } finally {
      setDraftPiBusy(false);
    }
  }

  const hasPoMatch = Boolean(draftDocPurchaseOrderId.trim());

  return (
    <div className="ai-ui">
      <PageHeader
        title="AI Assistant"
        subtitle={aiStatusNote || 'Notes worked out from your own records. Nothing is sent outside the company.'}
      />
      <div className="ai-layout">
      <section className="ai-chat" aria-label="Assistant conversation" ref={chatRef}>
        <div className="ai-chat-head">
          <span className="ai-avatar" aria-hidden="true">AI</span>
          <strong>Your assistant</strong>
          {thread.length > 0 && (
            <button
              type="button"
              className="ai-chat-clear"
              onClick={() => {
                setThread([]);
                setError('');
                setMessage('');
              }}
            >
              Clear chat
            </button>
          )}
        </div>
        <div className="ai-chat-thread" ref={threadRef} role="log" aria-live="polite">
          <div className="ai-bubble">
            {chatAvailable
              ? 'Hello. Type a question below, or tap one of the buttons.'
              : hotelOps
                ? 'Hello. Tap a button below. I can show sales that jumped or dropped, costs out of line, and supplies to restock.'
                : restaurantOps
                  ? 'Hello. Tap a button below. I can show sales that jumped or dropped, costs out of line, and ingredients to restock.'
                  : 'Hello. Tap a button below. I can show sales that jumped or dropped, costs out of line, and stock to reorder.'}
          </div>
          {thread.map((line, i) => (
            <div key={i} className={line.who === 'me' ? 'ai-bubble is-me' : 'ai-bubble'}>
              {line.text}
            </div>
          ))}
          {pending > 0 && <div className="ai-bubble ai-typing">Working on it…</div>}
          {error && <p className="ai-bubble ai-ui-alert" role="alert">{error}</p>}
          {message && <p className="ai-bubble ai-ui-ok" role="status">{message}</p>}
        </div>
        <div className="ai-chat-foot">
          <div className="ai-chips">
            <button type="button" aria-label="Load AI insights" disabled={pending > 0} onClick={() => void ask('Show my notes', loadInsights)}>
              Show my notes
            </button>
            <button type="button" disabled={pending > 0} onClick={() => void ask('What should I reorder?', loadInventoryPredictions)}>
              What should I reorder?
            </button>
            <button type="button" disabled={pending > 0} onClick={() => void ask('How are sales doing?', loadSalesAnalysis)}>
              How are sales doing?
            </button>
            <button type="button" disabled={pending > 0} onClick={() => void ask('Check my expenses', loadExpenseAnalysis)}>
              Check my expenses
            </button>
            <button type="button" aria-label="Email AI insight digest" onClick={() => void ask('Email my notes to me', emailInsightDigest)} disabled={digestBusy || pending > 0}>
              {digestBusy ? 'Emailing digest…' : 'Email digest to me'}
            </button>
          </div>
          {chatAvailable ? (
            <form
              className="ai-composer"
              onSubmit={(e) => {
                e.preventDefault();
                send();
              }}
            >
              <textarea
                rows={1}
                value={q}
                onChange={(e) => setQ(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
                    e.preventDefault();
                    send();
                  }
                }}
                placeholder="Ask about sales, costs, stock or customers…"
                aria-label="AI chat message"
              />
              <button type="submit" className="btn-primary" aria-label="Ask AI chat" disabled={!q.trim() || pending > 0}>
                Send
              </button>
            </form>
          ) : (
            <p className="muted ai-chat-hint">Typing your own questions needs AI chat to be switched on.</p>
          )}
        </div>
      </section>
      <div className="ai-tools">
      <h2>More tools</h2>
      <details className="card ai-ui-advanced">
        <summary>Reports</summary>
        <div className="ai-ui-form">
          <button onClick={() => void ask('Generate a report', generateReport)} aria-label="Generate AI report">
            Generate report
          </button>
          <button onClick={() => void ask('Export the report as CSV', exportReport)} aria-label="Export AI report">
            Export CSV
          </button>
          <input
            value={reportPeriod}
            onChange={(e) => setReportPeriod(e.target.value)}
            placeholder="Period, for example this month"
            aria-label="AI report period"
            style={{ minWidth: 160 }}
          />
          <input
            value={tmplName}
            onChange={(e) => setTmplName(e.target.value)}
            placeholder="Template name"
            aria-label="AI report template name"
            style={{ minWidth: 140 }}
          />
          <button
            onClick={() => void ask('Save this report as a template', saveReportTemplate)}
            aria-label="Save AI report template"
            disabled={!tmplName.trim()}
          >
            Save template
          </button>
        </div>
      </details>
      <details className="card ai-ui-advanced">
        <summary>Customer assist</summary>
        <div className="ai-ui-form">
          <select
            value={assistCustomerId}
            onChange={(e) => setAssistCustomerId(e.target.value)}
            aria-label="AI customer assist customer"
            title="Leave blank to review all customers"
          >
            <option value="">All customers / overview</option>
            {customers
              .filter((c) => c.is_active !== false)
              .map((c) => (
                <option key={c.id} value={c.id}>
                  {c.code ? `${c.code} — ${c.name}` : c.name || c.id}
                </option>
              ))}
          </select>
          <button onClick={() => void ask('Tell me about my customers', customerAssist)} aria-label="Customer assist">
            Customer assist
          </button>
        </div>
      </details>
      <details className="card ai-ui-advanced">
        <summary>Read a document</summary>
        <div className="ai-ui-form">
          <label className="ai-ui-file">
            Document type
            <select
              aria-label="Document type"
              value={documentType}
              onChange={(e) =>
                setDocumentType(e.target.value as 'auto' | 'receipt' | 'invoice' | 'purchase_order')
              }
            >
              <option value="auto">Auto</option>
              <option value="receipt">Receipt</option>
              <option value="invoice">Invoice</option>
              <option value="purchase_order">Purchase order</option>
            </select>
          </label>
          <AmountField
            inline
            type="number"
            step="any"
            value={expectedAmount}
            onChange={(e) => setExpectedAmount(e.target.value)}
            placeholder="Expected amount (optional)"
            title="Optional expected amount for discrepancy checks (finite money)"
            aria-label="AI document expected amount"
          />
          <label style={{ display: 'inline-flex', gap: 6, alignItems: 'center', cursor: 'pointer' }}>
            <span style={{ border: '1px solid #ccc', padding: '6px 10px', borderRadius: 4 }}>Analyze document</span>
            <input
              type="file"
              accept="application/pdf,image/*"
              style={{ display: 'none' }}
              aria-label="AI analyze document file"
              onChange={(e) => {
                const f = e.target.files?.[0];
                if (f) void ask(`Read this document: ${f.name}`, () => analyzeDocument(f));
                e.target.value = '';
              }}
            />
          </label>
          <input
            type="date"
            value={draftDocDate}
            onChange={(e) => setDraftDocDate(e.target.value)}
            title="Draft expense / purchase invoice date"
            aria-label="AI document draft date"
          />
          <input
            value={draftDocDescription}
            onChange={(e) => setDraftDocDescription(e.target.value)}
            placeholder="Expense description (optional)"
            title="Optional AI draft expense description"
            aria-label="AI document expense description"
            style={{ minWidth: 200 }}
          />
          <select
            value={draftDocCategoryId}
            onChange={(e) => setDraftDocCategoryId(e.target.value)}
            aria-label="AI document expense category"
            title="Leave blank if the category is not known"
          >
            <option value="">No category</option>
            {expenseCategories
              .filter((c) => c.is_active !== false)
              .map((c) => (
                <option key={c.id} value={c.id}>
                  {c.code} — {c.name}
                </option>
              ))}
          </select>
          <select
            value={draftDocStoreId}
            onChange={(e) => {
              const next = e.target.value;
              setDraftDocStoreId(next);
              if (next) setCtxStoreId(next);
            }}
            aria-label="AI document expense store"
            title={hotelOps ? 'Leave blank if this expense is not for a location' : 'Leave blank if this expense is not for a store'}
          >
            <option value="">{hotelOps ? 'No location' : 'No store'}</option>
            {stores
              .filter((s) => s.is_active !== false)
              .filter((s) => !draftDocBranchId || s.branch_id === draftDocBranchId)
              .map((s) => (
                <option key={s.id} value={s.id}>
                  {s.code} — {s.name}
                </option>
              ))}
          </select>
          <select
            value={draftDocBranchId}
            onChange={(e) => {
              setDraftDocBranchId(e.target.value);
              setDraftDocStoreId('');
              setDraftDocDepartmentId('');
            }}
            aria-label="AI document expense branch"
            title="Leave blank if this expense is not for a branch"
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
          <select
            value={draftDocDepartmentId}
            onChange={(e) => setDraftDocDepartmentId(e.target.value)}
            aria-label="AI document expense department"
            title="Leave blank if this expense is not for a department"
          >
            <option value="">No department</option>
            {departments
              .filter((d) => d.is_active !== false)
              .filter((d) => !draftDocBranchId || !d.branch_id || d.branch_id === draftDocBranchId)
              .map((d) => (
                <option key={d.id} value={d.id}>
                  {d.code} — {d.name}
                </option>
              ))}
          </select>
          <button
            type="button"
            onClick={() => void ask('Create a draft expense', createDraftExpenseFromDoc)}
            disabled={draftExpenseBusy || !lastDocExtract?.extracted?.amount}
            title="Creates a pending expense from the last Analyze document result (requires expenses:write)"
            aria-label="Create draft expense"
          >
            {draftExpenseBusy ? 'Creating draft expense…' : 'Create draft expense'}
          </button>
          <select
            value={draftDocPurchaseOrderId}
            onChange={(e) => {
              const next = e.target.value;
              setDraftDocPurchaseOrderId(next);
              const match = (lastDocExtract?.matches?.purchase_orders || []).find(
                (m: any) => String(m.purchase_order_id) === next,
              );
              setDraftDocSupplierId(String(match?.supplier_id || '').trim());
            }}
            aria-label="AI document purchase order"
            title="Purchase order matched from the document"
          >
            <option value="">Select matched PO</option>
            {(lastDocExtract?.matches?.purchase_orders || []).map((m: any) => (
              <option key={m.purchase_order_id} value={m.purchase_order_id}>
                {m.po_number || m.purchase_order_id}
              </option>
            ))}
          </select>
          <select
            value={draftDocSupplierId}
            onChange={(e) => setDraftDocSupplierId(e.target.value)}
            aria-label="AI document supplier"
            title="Supplier on the purchase order"
          >
            <option value="">PO default supplier</option>
            {suppliers
              .filter((s) => s.is_active !== false)
              .map((s) => (
                <option key={s.id} value={s.id}>
                  {s.code ? `${s.code} — ${s.name}` : s.name}
                </option>
              ))}
          </select>
          <button
            type="button"
            onClick={() => void ask('Create a draft purchase invoice', createDraftPurchaseInvoiceFromDoc)}
            disabled={draftPiBusy || !hasPoMatch}
            title="Creates a draft purchase invoice by copying lines from the selected matched PO (requires purchasing:write)"
            aria-label="Create draft purchase invoice"
          >
            {draftPiBusy ? 'Creating draft PI…' : 'Create draft purchase invoice'}
          </button>
        </div>
      </details>
      <details className="card ai-ui-advanced">
        <summary>{hotelOps ? 'Supply predictions' : restaurantOps ? 'Ingredient predictions' : 'Stock predictions'}</summary>
        <div className="ai-ui-form">
          <button
            onClick={() => void ask(hotelOps ? 'Supply predictions' : restaurantOps ? 'Ingredient predictions' : 'Stock predictions', loadInventoryPredictions)}
            disabled={predBusy}
            aria-label={hotelOps ? 'Supply predictions' : restaurantOps ? 'Ingredient predictions' : 'Inventory predictions'}
          >
            {predBusy ? 'Loading predictions…' : (hotelOps ? 'Supply predictions' : restaurantOps ? 'Ingredient predictions' : 'Inventory predictions')}
          </button>
          <button
            onClick={() => void ask('Create draft purchase requests', createDraftPrsFromPredictions)}
            disabled={draftPrBusy}
            title="Creates draft purchase requests from at-risk prediction lines (requires purchasing:write)"
            aria-label="Create draft purchase requests from predictions"
          >
            {draftPrBusy ? 'Creating draft purchase requests…' : 'Create draft purchase requests'}
          </button>
          <input
            value={minConfidence}
            onChange={(e) => setMinConfidence(e.target.value)}
            placeholder="Min confidence 0–1"
            aria-label="AI prediction min confidence"
            title="Only include suggestions at least this certain (0 to 1, optional)"
            style={{ width: 140 }}
          />
          <input
            value={predictionNotes}
            onChange={(e) => setPredictionNotes(e.target.value)}
            placeholder="Prediction notes (optional)"
            aria-label="AI low-stock prediction notes"
            title="Notes for the purchase request (optional)"
            style={{ minWidth: 200 }}
          />
          <input
            value={predictionRiskReason}
            onChange={(e) => setPredictionRiskReason(e.target.value)}
            placeholder="Risk reason override (optional)"
            aria-label="AI prediction risk reason"
            title="Reason shown on each suggested line (optional)"
            style={{ minWidth: 200 }}
          />
          <label
            style={{ display: 'inline-flex', gap: 4, alignItems: 'center', fontSize: 13 }}
            title={hotelOps
              ? 'Allow creating another draft purchase request even if the supply is already on an open request'
              : restaurantOps
                ? 'Allow creating another draft purchase request even if the ingredient is already on an open request'
                : 'Allow creating another draft PR even if the product is already on an open request'}
          >
            <input
              type="checkbox"
              checked={includeOpenPr}
              onChange={(e) => setIncludeOpenPr(e.target.checked)}
              aria-label="Include open purchase requests"
            />
            Include items already on an open purchase request
          </label>
        </div>
      </details>
      <details className="card ai-ui-advanced">
        <summary>Sales and expenses</summary>
        <div className="ai-ui-form">
          <input
            type="date"
            value={analysisFromDate}
            onChange={(e) => setAnalysisFromDate(e.target.value)}
            title="Analysis from date"
            aria-label="AI analysis from date"
          />
          <input
            type="date"
            value={analysisToDate}
            onChange={(e) => setAnalysisToDate(e.target.value)}
            title="Analysis to date"
            aria-label="AI analysis to date"
          />
          <button onClick={() => void ask('Sales analysis', loadSalesAnalysis)} aria-label="Sales analysis">
            Sales analysis
          </button>
          <button onClick={() => void ask('Expense analysis', loadExpenseAnalysis)} aria-label="Expense analysis">
            Expense analysis
          </button>
        </div>
      </details>
      <details className="card ai-ui-advanced">
        <summary>Security alerts</summary>
        <div className="ai-ui-form">
          <button aria-label="Load AI security alerts" onClick={() => void ask('Show security alerts', loadSecurityAlerts)}>Security alerts</button>
        </div>
      </details>
        <p className="muted ai-ui-note">
          Every Monday at 07:00 (GMT) the owner and admins get these notes by email. Email digest to me sends you a copy now.
        </p>
      </div>
      </div>
    </div>
  );
}
