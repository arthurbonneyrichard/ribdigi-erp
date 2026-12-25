/** Shared types and small helpers for the Ribdigi House CRM screens. */

export const CRM = '/platform/crm';

export const CRM_STAFF_ROLES = ['crm_manager', 'crm_supervisor', 'crm_sales', 'crm_support', 'crm_engineer', 'crm_marketing'];

export function isCrmStaffRole(role: string | null | undefined): boolean {
  return CRM_STAFF_ROLES.includes(role || '');
}

export type Me = { id: string; role: string; label: string; capabilities: string[] };
export type Staff = { id: string; full_name: string; role: string; capabilities: string[] };

export type Conversation = {
  id: string; contact_id: string; name: string; business_name: string | null; phone: string | null; category: string;
  status: string; assignee_id: string | null; assignee: string | null; department: string; topic: string; priority: string;
  unread_count: number; last_preview: string | null; last_message_at: string | null; window_open: boolean; is_new: boolean;
  ai_paused: boolean; ai_note: string | null;
};

export type Message = {
  id: string; direction: 'in' | 'out' | 'note'; kind: string; body: string | null; status: string; error: string | null;
  has_media: boolean; media_mime: string | null; media_name: string | null; wa_message_id: string | null;
  reply_to: string | null; template_name: string | null; sent_by: string | null; created_at: string;
};

export type Contact = {
  id: string; name: string; business_name: string | null; phone: string | null; alt_phone: string | null; email: string | null;
  address: string | null; location: string | null; industry: string | null; category: string; source: string; status: string;
  linked_tenant_id: string | null; linked_party_id: string | null; linked_prospect_id: string | null;
  sales_owner_id: string | null; sales_owner: string | null; support_owner_id: string | null; support_owner: string | null;
  marketing_consent: boolean; opted_out: boolean; notes: string | null; tags: string[]; last_contact_at: string | null;
};

export type Ticket = {
  id: string; reference: string; subject: string; category: string; category_label: string; priority: string; status: string;
  source: string; customer: string | null; contact_id: string | null; assignee_user_id: string | null; assignee: string | null;
  created_at: string; response_due_at: string | null; resolution_due_at: string | null; first_response_at: string | null;
  escalated: boolean; overdue: boolean; description?: string; satisfaction_rating?: number | null;
};

export const CATEGORY_WORDS: Record<string, string> = {
  prospect: 'Prospect',
  house_customer: 'House customer',
  erp_tenant: 'ERP company',
};

export const PRIORITY_WORDS: Record<string, string> = { low: 'Low', normal: 'Normal', high: 'High', urgent: 'Critical' };

export const TICKET_STATUS_WORDS: Record<string, string> = {
  new: 'New',
  in_progress: 'In progress',
  waiting_for_tenant: 'Waiting for customer',
  resolved: 'Resolved',
  closed: 'Closed',
};

export const LEAD_STAGES: [string, string][] = [
  ['new', 'New lead'],
  ['contacted', 'Contacted'],
  ['interested', 'Interested'],
  ['follow_up', 'Following up'],
  ['demo_scheduled', 'Meeting scheduled'],
  ['proposal_sent', 'Quotation sent'],
  ['negotiation', 'Negotiation'],
  ['converted', 'Won'],
  ['not_interested', 'Not interested'],
  ['lost', 'Lost'],
];

export function when(value: string | null | undefined): string {
  if (!value) return '—';
  const date = new Date(value);
  const today = new Date().toDateString() === date.toDateString();
  return date.toLocaleString(undefined, today ? { hour: '2-digit', minute: '2-digit' } : { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });
}

/** One reference per send attempt, kept until it succeeds, so a retry never sends twice. */
export function sendRef(): string {
  const random = globalThis.crypto?.randomUUID?.() || `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 12)}`;
  return random.slice(0, 64);
}

export function post(body: unknown, method: 'POST' | 'PATCH' | 'PUT' | 'DELETE' = 'POST'): RequestInit {
  return { method, body: JSON.stringify(body) };
}

/** Drop untouched blanks from a new record; keep them when editing so a field can be cleared. */
export function cleaned(form: Record<string, unknown>, editing: boolean): Record<string, unknown> {
  return Object.fromEntries(
    Object.entries(form)
      .map(([key, value]) => [key, typeof value === 'string' ? value.trim() : value])
      .filter(([, value]) => editing || (value !== '' && value !== null && value !== undefined))
      .map(([key, value]) => [key, value === '' ? null : value]),
  );
}
