/**
 * Receipt printer, cash drawer and the till print agent, inside the app.
 *
 * - The web page may only: print plain receipt text, and ask for the drawer to open. It can not choose the printer,
 *   pair the till or send raw bytes. Those settings live in the app's own Hardware window (see settingsWindow.ts).
 * - The agent collects this till's print jobs from the ERP with its own pairing token (a separate, long-lived credential
 *   made for exactly this; it is not the person's session) and reports a job printed only when the printer accepted it.
 * - Nothing here opens a print dialog.
 */
import fs from 'node:fs';
import path from 'node:path';
import { DRAWER_KICK, MAX_TEXT, receiptBytes, testSlip } from './escpos';
import { parseTarget, PrintError, sendToPrinter, type TransportDeps } from './transport';

export type HardwareConfig = {
  receiptTarget: string;
  drawerTarget: string;
  label: string;
  /** Sealed (operating system protected) agent token, or null when this till is not paired. */
  agentTokenSealed: string | null;
  printedRefs: string[];
  /** Job outcomes not yet reported to the ERP. Kept on disk so a restart still reports them (never reprints). */
  pendingReports: Record<string, { status: string; detail: string }>;
  /** The job being printed right now. If the app is killed mid-print, the next start reports it as interrupted. */
  inflight: string | null;
  /** Ids of jobs this till already handled (printed, failed or interrupted). A job offered again is never printed again. */
  handledJobs: string[];
};

export const KEPT_REFS = 500;
const EMPTY: HardwareConfig = { receiptTarget: '', drawerTarget: '', label: 'Till', agentTokenSealed: null, printedRefs: [], pendingReports: {}, inflight: null, handledJobs: [] };

function cleanReports(value: unknown): HardwareConfig['pendingReports'] {
  const out: HardwareConfig['pendingReports'] = {};
  if (value && typeof value === 'object') {
    for (const [id, o] of Object.entries(value as Record<string, unknown>).slice(0, 100)) {
      const r = o as { status?: unknown; detail?: unknown } | null;
      if (r && (r.status === 'printed' || r.status === 'failed') && typeof r.detail === 'string') out[id] = { status: r.status, detail: r.detail.slice(0, 200) };
    }
  }
  return out;
}

export class HardwareError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
  }
}

type Send = (target: string, data: Buffer, deps?: TransportDeps) => Promise<void>;

export type HardwareDeps = {
  dir: string;
  /** Sealing may be asynchronous (the operating system's async protection API). */
  seal: (plain: string) => string | Promise<string>;
  unseal: (sealed: string) => string | Promise<string>;
  baseUrl: string;
  extraHeaders?: Record<string, string>;
  send?: Send;
  transport?: TransportDeps;
  fetchFn?: typeof fetch;
  now?: () => Date;
  log?: (level: 'info' | 'warn' | 'error', message: string) => void;
};

type Job = { id: string; target?: string | null; escpos_base64?: string | null; copies?: number; purpose?: string };

export type AgentStatus = {
  paired: boolean;
  state: 'not_paired' | 'running' | 'error';
  last_job_at: string | null;
  last_error: string | null;
  printed: number;
  failed: number;
};

export class HardwareService {
  private cfg: HardwareConfig;
  private timer: NodeJS.Timeout | null = null;
  private busy = false;
  private wait = 1000;
  private lastKickAt = 0;
  private unreported = new Map<string, { status: string; detail: string }>();
  private agent = { lastJobAt: null as string | null, lastError: null as string | null, printed: 0, failed: 0 };

  constructor(private readonly deps: HardwareDeps) {
    this.cfg = this.load();
    this.ready = this.restoreToken();
    for (const [id, o] of Object.entries(this.cfg.pendingReports)) this.unreported.set(id, o);
    if (this.cfg.inflight) {
      // Killed between starting and finishing: we cannot know whether paper came out. Say so, never print it again.
      this.markHandled(this.cfg.inflight);
      this.unreported.set(this.cfg.inflight, { status: 'failed', detail: 'The app closed while printing. Check whether the receipt came out' });
      this.cfg.inflight = null;
      this.persistReports();
    }
  }

  private markHandled(id: string): void {
    this.cfg.handledJobs = [...this.cfg.handledJobs.filter((x) => x !== id), id].slice(-200);
  }

  /** Resolves once a stored pairing token has been opened (or found unusable). Await before reading paired state. */
  readonly ready: Promise<void>;
  private plainToken: string | null = null;

  private async restoreToken(): Promise<void> {
    if (!this.cfg.agentTokenSealed) return;
    try {
      this.plainToken = await this.deps.unseal(this.cfg.agentTokenSealed);
    } catch {
      this.plainToken = null; // sealed under another Windows account or profile: pair again
    }
  }

  private persistReports(): void {
    this.cfg.pendingReports = Object.fromEntries(this.unreported);
    try {
      this.save();
    } catch {
      /* disk trouble must not stop printing; the reports stay in memory */
    }
  }

  private file(): string {
    return path.join(this.deps.dir, 'hardware.json');
  }

  private load(): HardwareConfig {
    try {
      const raw = JSON.parse(fs.readFileSync(this.file(), 'utf8')) as Partial<HardwareConfig>;
      return {
        receiptTarget: typeof raw.receiptTarget === 'string' ? raw.receiptTarget : '',
        drawerTarget: typeof raw.drawerTarget === 'string' ? raw.drawerTarget : '',
        label: typeof raw.label === 'string' && raw.label ? raw.label.slice(0, 60) : 'Till',
        agentTokenSealed: typeof raw.agentTokenSealed === 'string' ? raw.agentTokenSealed : null,
        printedRefs: Array.isArray(raw.printedRefs) ? raw.printedRefs.filter((x) => typeof x === 'string').slice(-KEPT_REFS) : [],
        pendingReports: cleanReports(raw.pendingReports),
        inflight: typeof raw.inflight === 'string' ? raw.inflight : null,
        handledJobs: Array.isArray(raw.handledJobs) ? raw.handledJobs.filter((x) => typeof x === 'string').slice(-200) : [],
      };
    } catch {
      return { ...EMPTY };
    }
  }

  private save(): void {
    fs.mkdirSync(this.deps.dir, { recursive: true });
    const tmp = `${this.file()}.tmp`;
    fs.writeFileSync(tmp, JSON.stringify(this.cfg), 'utf8');
    fs.renameSync(tmp, this.file());
  }

  private now(): Date {
    return (this.deps.now ?? (() => new Date()))();
  }

  private send(target: string, data: Buffer): Promise<void> {
    return (this.deps.send ?? sendToPrinter)(target, data, this.deps.transport);
  }

  // ------------------------------------------------------------ settings (native Hardware window only)

  /** Empty clears. Anything else must be a supported target. */
  setPrinters(input: { receiptTarget: string; drawerTarget: string; label?: string }): void {
    for (const t of [input.receiptTarget, input.drawerTarget]) if (t.trim()) parseTarget(t.trim());
    this.cfg.receiptTarget = input.receiptTarget.trim();
    this.cfg.drawerTarget = input.drawerTarget.trim();
    if (input.label !== undefined) this.cfg.label = input.label.trim().slice(0, 60) || 'Till';
    this.save();
  }

  getSettings(): { receiptTarget: string; drawerTarget: string; label: string; paired: boolean } {
    return { receiptTarget: this.cfg.receiptTarget, drawerTarget: this.cfg.drawerTarget, label: this.cfg.label, paired: this.cfg.agentTokenSealed !== null };
  }

  // ------------------------------------------------------------ what the web page may ask for

  /** Offline receipt from the till page: plain text only. Each receipt reference prints once unless `again`. */
  async printLocal(ref: unknown, text: unknown, again: unknown): Promise<{ status: 'printed'; duplicate: boolean }> {
    if (typeof ref !== 'string' || !ref.trim() || ref.length > 120 || typeof text !== 'string' || !text.trim() || text.length > MAX_TEXT) {
      throw new HardwareError(422, 'Send a reference and the receipt text');
    }
    const key = ref.trim();
    if (this.cfg.printedRefs.includes(key) && again !== true) return { status: 'printed', duplicate: true };
    if (!this.cfg.receiptTarget) throw new HardwareError(409, 'No receipt printer is chosen on this till yet. Choose one in Hardware settings');
    try {
      await this.send(this.cfg.receiptTarget, receiptBytes(text));
    } catch (err) {
      throw new HardwareError(502, err instanceof PrintError ? err.message : 'The printer could not be reached');
    }
    this.cfg.printedRefs = [...this.cfg.printedRefs.filter((x) => x !== key), key].slice(-KEPT_REFS);
    this.save();
    return { status: 'printed', duplicate: false };
  }

  /** Opens the cash drawer. The bytes are fixed here; the page only asks. */
  async kickDrawer(): Promise<void> {
    const target = this.cfg.drawerTarget || this.cfg.receiptTarget;
    if (!target) throw new HardwareError(409, 'No cash drawer or receipt printer is chosen on this till yet');
    const nowMs = this.now().getTime();
    if (nowMs - this.lastKickAt < 500) return; // a double click or a runaway page cannot hammer the drawer
    this.lastKickAt = nowMs;
    try {
      await this.send(target, DRAWER_KICK);
    } catch (err) {
      throw new HardwareError(502, err instanceof PrintError ? err.message : 'The drawer could not be reached');
    }
  }

  async testPrint(): Promise<void> {
    if (!this.cfg.receiptTarget) throw new HardwareError(409, 'Choose a receipt printer first');
    try {
      await this.send(this.cfg.receiptTarget, testSlip(this.now()));
    } catch (err) {
      throw new HardwareError(502, err instanceof PrintError ? err.message : 'The printer could not be reached');
    }
  }

  // ------------------------------------------------------------ pairing and the agent

  async pair(code: string, label: string): Promise<void> {
    const pairingCode = code.trim();
    if (!/^[A-Za-z0-9_-]{4,64}$/.test(pairingCode)) throw new HardwareError(422, 'That pairing code does not look right');
    const fetchFn = this.deps.fetchFn ?? fetch;
    let response: Response;
    try {
      response = await fetchFn(`${this.deps.baseUrl}/printers/agents/pair`, {
        method: 'POST',
        headers: { ...(this.deps.extraHeaders ?? {}), 'Content-Type': 'application/json' },
        body: JSON.stringify({ pairing_code: pairingCode, label: label.trim().slice(0, 60) || 'Till' }),
        signal: AbortSignal.timeout(20000),
      });
    } catch {
      throw new HardwareError(502, 'The server could not be reached. Check the connection and try again');
    }
    const body = (await response.json().catch(() => null)) as { data?: { agent_token?: string }; detail?: unknown } | null;
    const token = body?.data?.agent_token;
    if (!response.ok || typeof token !== 'string' || !token) {
      throw new HardwareError(response.status === 404 || response.status === 400 ? 422 : 502, 'The server did not accept that pairing code');
    }
    this.cfg.agentTokenSealed = await this.deps.seal(token);
    this.plainToken = token;
    this.cfg.label = label.trim().slice(0, 60) || 'Till';
    this.save();
    this.deps.log?.('info', 'till print agent paired');
    this.agent.lastError = null;
    this.wait = 1000;
  }

  unpair(): void {
    this.cfg.agentTokenSealed = null;
    this.plainToken = null;
    this.unreported.clear();
    this.cfg.pendingReports = {};
    this.cfg.inflight = null;
    this.save();
  }

  private token(): string | null {
    return this.plainToken;
  }

  status(): { printer: string; drawer: string; agent: AgentStatus } {
    const paired = this.token() !== null;
    return {
      printer: this.cfg.receiptTarget,
      drawer: this.cfg.drawerTarget || this.cfg.receiptTarget,
      agent: {
        paired,
        state: !paired ? 'not_paired' : this.agent.lastError ? 'error' : 'running',
        last_job_at: this.agent.lastJobAt,
        last_error: this.agent.lastError,
        printed: this.agent.printed,
        failed: this.agent.failed,
      },
    };
  }

  private async api(pathPart: string, init: { method?: string; body?: unknown } = {}): Promise<{ status: number; body: unknown }> {
    await this.ready;
    const token = this.token();
    if (!token) throw new HardwareError(401, 'Not paired');
    const response = await (this.deps.fetchFn ?? fetch)(this.deps.baseUrl + pathPart, {
      method: init.method ?? 'GET',
      headers: { ...(this.deps.extraHeaders ?? {}), 'X-Print-Agent-Token': token, 'Content-Type': 'application/json' },
      body: init.body === undefined ? undefined : JSON.stringify(init.body),
      signal: AbortSignal.timeout(20000),
    });
    return { status: response.status, body: await response.json().catch(() => null) };
  }

  private async report(jobId: string): Promise<void> {
    const outcome = this.unreported.get(jobId);
    if (!outcome) return;
    const r = await this.api(`/printers/agent/jobs/${encodeURIComponent(jobId)}/complete`, { method: 'POST', body: outcome });
    // 403/404/409: the job can no longer be reported (finished elsewhere or cancelled). Do not keep trying.
    if (r.status < 400 || [403, 404, 409].includes(r.status)) {
      this.unreported.delete(jobId);
      this.persistReports();
    }
    else throw new Error(`report answered ${r.status}`);
  }

  /** Claim, print once, report. A report that cannot be sent is kept and sent again; the job is not printed twice. */
  async pollOnce(): Promise<number> {
    await this.ready;
    for (const id of [...this.unreported.keys()]) await this.report(id);
    const r = await this.api('/printers/agent/jobs?limit=10');
    if (r.status === 401 || r.status === 403) throw new HardwareError(r.status, 'The server no longer accepts this till. Pair it again');
    if (r.status >= 400) throw new Error(`jobs answered ${r.status}`);
    const jobs = ((r.body as { data?: Job[] } | null)?.data ?? []).filter((j) => j && typeof j.id === 'string');
    for (const job of jobs) {
      if (this.unreported.has(job.id) || this.cfg.handledJobs.includes(job.id)) continue; // already handled: never print twice
      this.cfg.inflight = job.id;
      this.save();
      const outcome = await this.printJob(job);
      this.cfg.inflight = null;
      this.markHandled(job.id);
      this.unreported.set(job.id, { status: outcome.status, detail: outcome.detail.slice(0, 200) });
      this.persistReports();
      this.agent.lastJobAt = this.now().toISOString();
      if (outcome.status === 'printed') this.agent.printed += 1;
      else this.agent.failed += 1;
      this.deps.log?.('info', `print job ${job.id} ${job.purpose ?? ''}: ${outcome.status}`);
    }
    for (const id of [...this.unreported.keys()]) await this.report(id);
    return jobs.length;
  }

  private async printJob(job: Job): Promise<{ status: 'printed' | 'failed'; detail: string }> {
    const target = (job.target && job.target.trim()) || this.cfg.receiptTarget;
    if (!job.escpos_base64) return { status: 'failed', detail: 'This job has nothing to print' };
    if (!target) return { status: 'failed', detail: 'No printer is set up for this till (choose one in Hardware settings)' };
    const data = Buffer.from(job.escpos_base64, 'base64');
    const copies = Math.max(1, Math.min(9, Number(job.copies) || 1));
    try {
      for (let i = 0; i < copies; i += 1) await this.send(target, data);
    } catch (err) {
      return { status: 'failed', detail: err instanceof PrintError ? err.message : 'The printer could not be reached' };
    }
    return { status: 'printed', detail: 'accepted by the printer' };
  }

  start(): void {
    if (this.timer) return;
    const tick = async () => {
      this.timer = null;
      await this.ready;
      if (this.token() && !this.busy) {
        this.busy = true;
        try {
          await this.pollOnce();
          this.agent.lastError = null;
          this.wait = 1000;
        } catch (err) {
          this.agent.lastError = err instanceof HardwareError ? err.message : 'The server could not be reached';
          this.wait = Math.min(10000, this.wait * 2);
          if (err instanceof HardwareError && (err.status === 401 || err.status === 403)) this.unpair();
        } finally {
          this.busy = false;
        }
      }
      if (this.running) {
        this.timer = setTimeout(() => void tick(), this.wait);
        this.timer.unref?.();
      }
    };
    this.running = true;
    this.timer = setTimeout(() => void tick(), 500);
    this.timer.unref?.();
  }

  private running = false;

  stop(): void {
    this.running = false;
    if (this.timer) clearTimeout(this.timer);
    this.timer = null;
  }
}
