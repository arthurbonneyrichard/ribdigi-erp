/**
 * A small native window with text boxes and buttons, for the few things a message box cannot do:
 * typing an activation code or a backup password. The page is built here from plain text (escaped), has no
 * network access and no way to open anything else.
 */
import { BrowserWindow, ipcMain } from 'electron';
import path from 'node:path';
import { secureWebPreferences } from './window';

export type PromptSpec = {
  title: string;
  heading: string;
  note?: string;
  error?: string;
  fields: { name: string; label: string; type: 'text' | 'password'; placeholder?: string }[];
  buttons: { id: string; label: string; primary?: boolean }[];
  /** Message-box style: a coloured round icon beside the heading. */
  tone?: 'info' | 'warning' | 'error' | 'question';
  /** Make the note box taller or shorter (message boxes with long text scroll inside it). */
  noteLines?: number;
  /** Large choice cards (a modern picker). Pressing one submits its id like a button. */
  cards?: { id: string; title: string; text: string; icon: 'main' | 'shop' | 'cloud'; badge?: string }[];
};
export type PromptResult = { button: string; values: Record<string, string> } | null;

export function esc(s: string): string {
  return s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;').replace(/'/g, '&#39;');
}

const ICONS: Record<string, string> = {
  main: '<svg viewBox="0 0 24 24" width="26" height="26" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="4" width="18" height="12" rx="2"/><path d="M8 20h8M12 16v4"/><circle cx="12" cy="10" r="2"/></svg>',
  shop: '<svg viewBox="0 0 24 24" width="26" height="26" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><rect x="2.5" y="5" width="12" height="9" rx="1.6"/><rect x="9.5" y="9" width="12" height="9" rx="1.6"/><path d="M6 17.5h3"/></svg>',
  cloud: '<svg viewBox="0 0 24 24" width="26" height="26" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M7 18a4.5 4.5 0 0 1-.6-8.96A6 6 0 0 1 18 9.5a4.2 4.2 0 0 1-.5 8.5H7z"/></svg>',
};

function renderCards(spec: PromptSpec): string {
  if (!spec.cards?.length) return '';
  return `<div class="cards">${spec.cards
    .map(
      (c) =>
        `<button type="button" class="card" data-id="${esc(c.id)}"><span class="ico">${ICONS[c.icon] ?? ''}</span><span class="txt"><b>${esc(c.title)}${c.badge ? ` <em>${esc(c.badge)}</em>` : ''}</b><span>${esc(c.text)}</span></span><span class="go" aria-hidden="true">&#8250;</span></button>`,
    )
    .join('')}</div>`;
}

export function renderPromptHtml(spec: PromptSpec): string {
  const fields = spec.fields
    .map(
      (f, i) =>
        `<label>${esc(f.label)}<input name="${esc(f.name)}" type="${f.type}" placeholder="${esc(f.placeholder ?? '')}" autocomplete="off" spellcheck="false"${i === 0 ? ' autofocus' : ''}></label>`,
    )
    .join('');
  const buttons = spec.buttons
    .map((b) => `<button type="button" data-id="${esc(b.id)}"${b.primary ? ' class="primary"' : spec.cards ? ' class="quiet"' : ''}>${esc(b.label)}</button>`)
    .join('');
  const primary = spec.buttons.find((b) => b.primary)?.id ?? '';
  return `<!doctype html><html><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'">
<style>
body{margin:0;font-family:'Segoe UI Variable Text','Segoe UI',Arial,sans-serif;background:radial-gradient(900px 400px at 100% -10%,#173d22 0,transparent 60%),#0a1a10;color:#e9f3ea;padding:26px 30px;-webkit-font-smoothing:antialiased}
.hd{display:flex;align-items:center;gap:12px;margin:0 0 10px}.hd h1{margin:0}
.tone{flex:none;width:34px;height:34px;border-radius:50%;display:flex;align-items:center;justify-content:center;font-weight:700;font-size:18px;color:#10211b;background:#8fe05a}
.tone-warning{background:#f2c14e}.tone-error{background:#ff8a80}.tone-question{background:#8fe05a}.tone-info{background:#7cc4ff}
p.scroll{max-height:400px;overflow-y:auto;overflow-x:hidden;overflow-wrap:anywhere;user-select:text;padding-right:6px}
::-webkit-scrollbar{width:10px;height:10px}::-webkit-scrollbar-track{background:transparent}::-webkit-scrollbar-thumb{background:#2f5a3a;border-radius:8px;border:2px solid #0a1a10}::-webkit-scrollbar-thumb:hover{background:#4ab012}
input{transition:border-color .12s,box-shadow .12s}input:focus{box-shadow:0 0 0 3px rgba(123,209,74,.25)}
button{transition:background .12s,border-color .12s,transform .12s}button:hover{border-color:#4ab012}button.primary:hover{background:#5cc41c}
h1{font-size:20px;margin:0 0 8px}p{margin:0 0 14px;color:#b8cfba;white-space:pre-line;line-height:1.45}
p.err{color:#ffb4b4;background:#3b1515;border-radius:8px;padding:8px 10px}
label{display:block;font-size:13px;margin:12px 0 0;color:#cfe3d0}
input{display:block;width:100%;box-sizing:border-box;margin-top:5px;padding:11px 13px;font-size:15px;border-radius:10px;border:1px solid #3c5b43;background:#06150c;color:#fff}
input:focus{outline:2px solid #7bd14a}
.row{display:flex;gap:10px;flex-wrap:wrap;margin-top:20px}
button{padding:10px 18px;font-size:14px;border-radius:10px;border:1px solid #3c5b43;background:#16301f;color:#e9f3ea;cursor:pointer}
button.primary{background:#4ab012;border-color:#4ab012;color:#10211b;font-weight:600}
button.quiet{background:transparent;border-color:transparent;color:#9fb8a3;padding:8px 10px}
button.quiet:hover{color:#fff;text-decoration:underline}
.cards{display:flex;flex-direction:column;gap:12px;margin-top:6px}
button.card{display:flex;align-items:center;gap:16px;text-align:left;width:100%;padding:16px 18px;border-radius:14px;border:1px solid #27432f;background:linear-gradient(180deg,#12281a,#0e2015);color:#e9f3ea;transition:transform .12s,border-color .12s,box-shadow .12s,background .12s}
button.card:hover,button.card:focus-visible{outline:none;transform:translateY(-1px);border-color:#4ab012;box-shadow:0 8px 24px rgba(74,176,18,.18);background:linear-gradient(180deg,#163220,#10261a)}
button.card:active{transform:translateY(0)}
.ico{flex:none;width:48px;height:48px;border-radius:12px;display:flex;align-items:center;justify-content:center;background:#1c3b26;color:#8fe05a}
.txt{flex:1;display:flex;flex-direction:column;gap:3px}
.txt b{font-size:16px;font-weight:600}.txt span{font-size:13px;color:#a9c3ad;line-height:1.4}
.txt em{font-style:normal;font-size:11px;font-weight:600;color:#10211b;background:#8fe05a;border-radius:999px;padding:2px 8px;margin-left:6px;vertical-align:1px}
.go{flex:none;font-size:26px;color:#4f7a57;line-height:1}
button.card:hover .go{color:#8fe05a}
p.pill{background:#12301c;border:1px solid #2a5a36;color:#cdeccb;border-radius:10px;padding:9px 12px;font-size:13px}
.foot{display:flex;justify-content:space-between;align-items:center;margin-top:14px}.foot .row{margin:0}
</style></head><body>
${spec.tone ? `<div class="hd"><span class="tone tone-${spec.tone}" aria-hidden="true">${{ info: 'i', warning: '!', error: '&#215;', question: '?' }[spec.tone]}</span><h1>${esc(spec.heading)}</h1></div>` : `<h1>${esc(spec.heading)}</h1>`}
${spec.error ? `<p class="err" role="alert">${esc(spec.error)}</p>` : ''}
${spec.note ? `<p class="${spec.cards ? 'pill' : 'scroll'}">${esc(spec.note)}</p>` : ''}
${fields}
${renderCards(spec)}
<div class="row">${buttons}</div>
<script>
const go=(id)=>{const v={};document.querySelectorAll('input').forEach(i=>v[i.name]=i.value);window.ribdigiPrompt.submit(id,v)};
document.querySelectorAll('button').forEach(b=>b.addEventListener('click',()=>go(b.dataset.id)));
document.addEventListener('keydown',e=>{if(e.key==='Escape')window.close();if(e.key==='Enter'&&${JSON.stringify(primary)})go(${JSON.stringify(primary)})});
${spec.cards ? "document.querySelector('button.card')&&document.querySelector('button.card').focus();" : ''}
</script></body></html>`;
}

const open = new Map<number, (r: PromptResult) => void>();
let registered = false;

function register(): void {
  if (registered) return;
  registered = true;
  ipcMain.handle('ribdigi:prompt:submit', (event, button: unknown, values: unknown) => {
    const done = open.get(event.sender.id);
    if (!done || typeof button !== 'string' || !values || typeof values !== 'object') return;
    const clean: Record<string, string> = {};
    for (const [k, v] of Object.entries(values as Record<string, unknown>)) if (typeof v === 'string') clean[k] = v.slice(0, 500);
    open.delete(event.sender.id);
    done({ button, values: clean });
    BrowserWindow.fromWebContents(event.sender)?.close();
  });
}

/** Resolves with the pressed button and the typed values, or null when the person closes the window. */
export function showPrompt(spec: PromptSpec, parent?: BrowserWindow): Promise<PromptResult> {
  register();
  return new Promise((resolve) => {
    const win = new BrowserWindow({
      width: spec.cards ? 640 : 560,
      height: spec.cards ? 250 + spec.cards.length * 96 + (spec.note ? 60 : 0) : spec.tone ? 215 + Math.min(400, (spec.noteLines ?? 1) * 23) : 330 + spec.fields.length * 74 + (spec.note ? spec.note.split('\n').length * 18 : 0) + (spec.error ? 70 : 0),
      ...(parent && !parent.isDestroyed() ? { parent, modal: true } : {}),
      title: spec.title,
      autoHideMenuBar: true,
      resizable: false,
      minimizable: false,
      maximizable: false,
      icon: path.join(__dirname, '..', '..', '..', 'resources', 'icon.png'),
      webPreferences: secureWebPreferences(path.join(__dirname, '..', 'preload', 'promptPreload.js')),
    });
    const id = win.webContents.id;
    open.set(id, resolve);
    win.webContents.on('will-navigate', (e) => e.preventDefault());
    win.webContents.setWindowOpenHandler(() => ({ action: 'deny' }));
    win.on('closed', () => {
      const pending = open.get(id);
      if (pending) {
        open.delete(id);
        pending(null);
      }
    });
    void win.loadURL(`data:text/html;charset=utf-8,${encodeURIComponent(renderPromptHtml(spec))}`);
  });
}
