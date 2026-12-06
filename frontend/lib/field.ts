/** Field marketing: shared words, dates and the phone's position. Used by /field and the owner console. */

export const STATUSES: [string, string][] = [
  ['new', 'New lead'],
  ['contacted', 'Contacted'],
  ['interested', 'Interested'],
  ['follow_up', 'Follow-up required'],
  ['demo_scheduled', 'Demonstration scheduled'],
  ['proposal_sent', 'Proposal sent'],
  ['negotiation', 'Negotiation'],
  ['converted', 'Converted'],
  ['not_interested', 'Not interested'],
  ['lost', 'Lost'],
];

export const OUTCOMES: [string, string][] = [
  ['interested', 'Interested'],
  ['follow_up_required', 'Follow-up required'],
  ['demo_requested', 'Wants a demonstration'],
  ['proposal_requested', 'Wants a proposal'],
  ['not_interested', 'Not interested'],
  ['owner_absent', 'Decision maker not there'],
  ['business_closed', 'Business closed'],
  ['other', 'Other'],
];

export const INDUSTRIES: [string, string][] = [
  ['retail', 'Shop / retail'],
  ['mart', 'Supermarket / mart'],
  ['wholesale', 'Wholesale'],
  ['restaurant', 'Restaurant / food'],
  ['hotel', 'Hotel / guest house'],
  ['pharmacy', 'Pharmacy'],
  ['bakery', 'Bakery'],
  ['fmcg', 'Distributor (FMCG)'],
  ['gym', 'Gym'],
  ['hrm', 'Staff and payroll only'],
  ['other', 'Other'],
];

export const ERP_CHOICES: [string, string][] = [
  ...INDUSTRIES.filter(([k]) => k !== 'other').map(([k, v]) => [k, `${v} system`] as [string, string]),
  ['website', 'Business website'],
  ['other_service', 'Another service'],
];

export const SOURCES: [string, string][] = [
  ['field_visit', 'Field visit'],
  ['referral', 'Referral'],
  ['walk_in', 'Walked in'],
  ['phone', 'Phone call'],
  ['social_media', 'Social media'],
  ['website', 'Website'],
  ['event', 'Event'],
  ['other', 'Other'],
];

export const LEVELS: [string, string][] = [
  ['high', 'High'],
  ['medium', 'Medium'],
  ['low', 'Low'],
];

export const SIZES: [string, string][] = [
  ['micro', 'Very small (1-2 staff)'],
  ['small', 'Small (3-10 staff)'],
  ['medium', 'Medium (11-50 staff)'],
  ['large', 'Large (over 50 staff)'],
];

export const METRICS: [string, string][] = [
  ['visits', 'Business visits'],
  ['registrations', 'Business registrations'],
  ['qualified_leads', 'Qualified leads'],
  ['demos', 'Demonstrations completed'],
  ['conversions', 'Customer conversions'],
  ['revenue', 'Revenue generated'],
];

const FLAG_WORDS: Record<string, string> = {
  no_location: 'No location',
  permission_denied: 'Location permission refused',
  rough_accuracy: 'Rough accuracy',
  suspect_accuracy: 'Suspiciously perfect position',
  old_position: 'Old position',
  far_from_business: 'Far from the business',
  left_from_far_away: 'Checked out far away',
  impossible_travel: 'Impossible travel speed',
  outside_hours: 'Outside working hours',
  very_short: 'Very short visit',
  pin_set_by_this_visit: 'Business pin set here',
  never_checked_out: 'Never checked out',
  closed_by_admin: 'Closed by administrator',
  out_no_location: 'No location at check-out',
  out_permission_denied: 'Permission refused at check-out',
  out_rough_accuracy: 'Rough accuracy at check-out',
  out_old_position: 'Old position at check-out',
  out_suspect_accuracy: 'Suspicious position at check-out',
};

export function flagWords(flag: string): string {
  return FLAG_WORDS[flag] || flag.replace(/_/g, ' ');
}

export function wordFor(list: [string, string][], key?: string | null): string {
  if (!key) return '';
  return list.find(([k]) => k === key)?.[1] || key.replace(/_/g, ' ');
}

export type Tone = 'ok' | 'info' | 'warn' | 'bad' | 'none';

export function statusTone(status: string): Tone {
  if (status === 'converted') return 'ok';
  if (['interested', 'demo_scheduled', 'proposal_sent', 'negotiation'].includes(status)) return 'info';
  if (status === 'follow_up' || status === 'new') return 'warn';
  if (status === 'lost' || status === 'not_interested') return 'bad';
  return 'none';
}

export function reportWords(status: string): [string, Tone] {
  if (status === 'approved') return ['Approved', 'ok'];
  if (status === 'rejected') return ['Rejected', 'bad'];
  if (status === 'changes_requested') return ['Needs corrections', 'warn'];
  return ['Waiting for review', 'info'];
}

/** The API sends UTC without a zone marker. */
export function asDate(value?: string | null): Date | null {
  if (!value) return null;
  const d = new Date(/[zZ]|[+-]\d{2}:?\d{2}$/.test(value) ? value : `${value}Z`);
  return Number.isNaN(d.getTime()) ? null : d;
}

export function when(value?: string | null): string {
  const d = asDate(value);
  return d ? d.toLocaleString(undefined, { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' }) : '—';
}

export function clock(value?: string | null): string {
  const d = asDate(value);
  return d ? d.toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit' }) : '—';
}

export function dayWords(value?: string | null): string {
  if (!value) return '—';
  const d = new Date(`${value.slice(0, 10)}T12:00:00`);
  return Number.isNaN(d.getTime()) ? value : d.toLocaleDateString(undefined, { weekday: 'short', day: 'numeric', month: 'short' });
}

export function hoursMinutes(minutes?: number | null): string {
  if (minutes == null) return '—';
  return minutes < 60 ? `${minutes} min` : `${Math.floor(minutes / 60)} h ${minutes % 60} min`;
}

export function money(value: number | null | undefined, currency = 'GHS'): string {
  if (value == null) return '—';
  return `${currency} ${Number(value).toLocaleString(undefined, { maximumFractionDigits: 2 })}`;
}

export function percent(value: number | null | undefined): string {
  return value == null ? '—' : `${value}%`;
}

/** A datetime-local box value as a full timestamp with this device's offset. */
export function localToIso(value: string): string {
  return new Date(value).toISOString();
}

export function todayLocal(offsetDays = 0): string {
  const d = new Date(Date.now() + offsetDays * 86400000);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
}

export type Coordinates = { latitude: number; longitude: number; accuracy_m?: number | null };
export type Fix = { latitude: number; longitude: number; accuracy_m: number; captured_at: string };
export type PositionResult = { location: Fix | null; denied: boolean; problem: string };

export function fixFrom(pos: GeolocationPosition): Fix {
  return {
    latitude: Number(pos.coords.latitude.toFixed(6)),
    longitude: Number(pos.coords.longitude.toFixed(6)),
    accuracy_m: Math.round((pos.coords.accuracy || 0) * 10) / 10,
    captured_at: new Date(pos.timestamp || Date.now()).toISOString(),
  };
}

/** One reading, asked for only when the person presses a button that records where they are.
 * Indoors a precise fix often times out, so a second, coarser attempt is made before giving up. */
export function readPosition(timeoutMs = 12000): Promise<PositionResult> {
  return new Promise((resolve) => {
    if (typeof navigator === 'undefined' || !('geolocation' in navigator)) {
      resolve({ location: null, denied: false, problem: 'This phone or browser cannot give its location.' });
      return;
    }
    const attempt = (precise: boolean) => {
      navigator.geolocation.getCurrentPosition(
        (pos) => resolve({ location: fixFrom(pos), denied: false, problem: '' }),
        (err) => {
          const denied = err.code === err.PERMISSION_DENIED;
          if (!denied && precise) attempt(false);
          else resolve({ location: null, denied, problem: denied ? 'Location permission is switched off for this site.' : 'No location signal right now.' });
        },
        { enableHighAccuracy: precise, timeout: precise ? timeoutMs : 8000, maximumAge: precise ? 30000 : 120000 },
      );
    };
    attempt(true);
  });
}

export function mapLink(c?: Coordinates | null): string | null {
  return c ? `https://www.openstreetmap.org/?mlat=${c.latitude}&mlon=${c.longitude}#map=17/${c.latitude}/${c.longitude}` : null;
}

export function coordinatesLabel(c: Coordinates): string {
  return `${c.latitude.toFixed(4)}, ${c.longitude.toFixed(4)}${c.accuracy_m != null ? ` (±${Math.round(c.accuracy_m)} m)` : ''}`;
}

export function errorText(err: unknown, fallback = 'Could not complete that. Try again.'): string {
  const message = (err as Error | undefined)?.message;
  return message || fallback;
}

export function errorCode(err: unknown): string {
  const detail = (err as { detail?: unknown } | undefined)?.detail;
  return detail && typeof detail === 'object' ? String((detail as { code?: string }).code || '') : '';
}

/** Empty boxes are left out so the server never receives a blank where a value is optional. */
export function filled(values: Record<string, unknown>): Record<string, unknown> {
  return Object.fromEntries(Object.entries(values).filter(([, v]) => v !== '' && v !== undefined && v !== null));
}
