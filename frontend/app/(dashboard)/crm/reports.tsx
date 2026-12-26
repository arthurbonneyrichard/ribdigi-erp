'use client';

/** Management figures, counted from the records for the days chosen. */

import { useState } from 'react';
import { Metric } from '../../../components/PlatformUi';
import { CRM, money, type Staff } from '../../../lib/crm';
import { useLoad, type Say } from '../platform/field-marketing/shared';

type Figures = Record<string, number | null>;
type Report = {
  from: string; to: string; currency: string;
  sales: Figures; support: Figures; whatsapp: Figures; marketing: Figures;
  revenue: { subscriptions: { currency: string; amount: number }[]; invoiced_sales: number; invoiced_currency: string } | null;
  staff: { id: string; name: string; leads: number; follow_ups: number; tickets_resolved: number; average_response_minutes: number | null; sales_closed: number; satisfaction: number | null }[] | null;
};

const show = (value: number | null | undefined, suffix = '') => (value == null ? '—' : `${value.toLocaleString()}${suffix}`);
function minutes(value: number | null | undefined): string {
  if (value == null) return '—';
  return value < 90 ? `${Math.round(value)} min` : `${(value / 60).toFixed(1)} h`;
}

function Group({ title, rows }: { title: string; rows: [string, string, string?][] }) {
  return (
    <section>
      <h3>{title}</h3>
      <div className="hcrm-metrics">
        {rows.map(([label, value, note]) => <Metric key={label} label={label} value={value} note={note} />)}
      </div>
    </section>
  );
}

export function Reports({ say, caps, staff }: { say: Say; caps: string[]; staff: Staff[] }) {
  const [from, setFrom] = useState('');
  const [to, setTo] = useState('');
  const [person, setPerson] = useState('');
  const query = new URLSearchParams({ ...(from ? { from } : {}), ...(to ? { to } : {}), ...(person ? { person } : {}) }).toString();
  const report = useLoad<Report>(`${CRM}/reports${query ? `?${query}` : ''}`, say);
  const r = report.data;

  return (
    <>
      <div className="hcrm-toolbar">
        <label>From <input type="date" value={from || r?.from || ''} onChange={(e) => setFrom(e.target.value)} /></label>
        <label>To <input type="date" value={to || r?.to || ''} onChange={(e) => setTo(e.target.value)} /></label>
        {caps.includes('view_all') ? (
          <label>Employee
            <select value={person} onChange={(e) => setPerson(e.target.value)}>
              <option value="">Everyone</option>
              {staff.map((s) => <option key={s.id} value={s.id}>{s.full_name}</option>)}
            </select>
          </label>
        ) : null}
      </div>
      {!r ? <p className="muted">Counting…</p> : (
        <>
          <Group title="Sales" rows={[
            ['All leads', show(r.sales.total_leads)], ['New leads', show(r.sales.new_leads)], ['Qualified (of the new)', show(r.sales.qualified_leads)],
            ['Won', show(r.sales.won)], ['Lost', show(r.sales.lost)], ['Conversion rate', show(r.sales.conversion_rate, '%'), 'of leads closed'],
            ['Quotations', show(r.sales.quotations), money(r.sales.quotation_value || 0, r.currency)], ['Accepted quotations', show(r.sales.closed_sales), money(r.sales.closed_sales_value || 0, r.currency)],
          ]} />
          {r.revenue ? (
            <Group title="Money received and invoiced (kept apart, not added)" rows={[
              ['ERP subscriptions paid', r.revenue.subscriptions.map((s) => money(s.amount, s.currency)).join(' · ') || '0'],
              ['Ribdigi House sales invoiced', money(r.revenue.invoiced_sales, r.revenue.invoiced_currency)],
            ]} />
          ) : null}
          <Group title="Support" rows={[
            ['New tickets', show(r.support.new_tickets)], ['Open now', show(r.support.open)], ['Resolved', show(r.support.resolved)], ['Overdue now', show(r.support.overdue)],
            ['Critical now', show(r.support.critical)], ['Average first response', minutes(r.support.average_response_minutes)],
            ['Average resolution', minutes(r.support.average_resolution_minutes)], ['Met the deadlines', show(r.support.sla_compliance, '%')], ['Customer rating', show(r.support.satisfaction, ' / 5')],
          ]} />
          <Group title="WhatsApp" rows={[
            ['Messages received', show(r.whatsapp.incoming)], ['Messages sent', show(r.whatsapp.outgoing)], ['Unread now', show(r.whatsapp.unread)],
            ['Active chats', show(r.whatsapp.active_conversations)], ['Answered by staff', show(r.whatsapp.handled_by_staff)], ['Average reply time', minutes(r.whatsapp.average_response_minutes)],
          ]} />
          <Group title="Marketing" rows={[
            ['Campaigns started', show(r.marketing.campaigns)], ['Sent', show(r.marketing.sent)], ['Delivery rate', show(r.marketing.delivery_rate, '%')], ['Read rate', show(r.marketing.read_rate, '%')],
            ['Replies', show(r.marketing.replies)], ['Opt-outs', show(r.marketing.opt_outs)], ['Leads', show(r.marketing.leads)], ['Accepted quotations', show(r.marketing.sales), money(r.marketing.sales_value || 0, r.currency)],
          ]} />
          {r.staff ? (
            <section>
              <h3>Staff</h3>
              <div className="plat-table-wrap">
                <table className="table">
                  <thead><tr><th>Name</th><th>Leads registered</th><th>Follow-ups done</th><th>Tickets resolved</th><th>Average reply</th><th>Quotations accepted</th><th>Rating</th></tr></thead>
                  <tbody>
                    {r.staff.map((s) => (
                      <tr key={s.id}>
                        <td>{s.name}</td><td>{s.leads}</td><td>{s.follow_ups}</td><td>{s.tickets_resolved}</td>
                        <td>{minutes(s.average_response_minutes)}</td><td>{s.sales_closed}</td><td>{show(s.satisfaction)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>
          ) : null}
        </>
      )}
    </>
  );
}
