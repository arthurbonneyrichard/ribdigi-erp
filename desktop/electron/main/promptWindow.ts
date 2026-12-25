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
};
export type PromptResult = { button: string; values: Record<string, string> } | null;

export function esc(s: string): string {
  return s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;').replace(/'/g, '&#39;');
}

export function renderPromptHtml(spec: PromptSpec): string {
  const fields = spec.fields
    .map(
      (f, i) =>
        `<label>${esc(f.label)}<input name="${esc(f.name)}" type="${f.type}" placeholder="${esc(f.placeholder ?? '')}" autocomplete="off" spellcheck="false"${i === 0 ? ' autofocus' : ''}></label>`,
    )
    .join('');
  const buttons = spec.buttons
    .map((b) => `<button type="button" data-id="${esc(b.id)}"${b.primary ? ' class="primary"' : ''}>${esc(b.label)}</button>`)
    .join('');
  const primary = spec.buttons.find((b) => b.primary)?.id ?? '';
  return `<!doctype html><html><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'">
<style>
body{margin:0;font-family:Segoe UI,Arial,sans-serif;background:#0b1f14;color:#e9f3ea;padding:26px 30px}
h1{font-size:20px;margin:0 0 8px}p{margin:0 0 14px;color:#b8cfba;white-space:pre-line;line-height:1.45}
p.err{color:#ffb4b4;background:#3b1515;border-radius:8px;padding:8px 10px}
label{display:block;font-size:13px;margin:12px 0 0;color:#cfe3d0}
input{display:block;width:100%;box-sizing:border-box;margin-top:5px;padding:10px 12px;font-size:15px;border-radius:8px;border:1px solid #3c5b43;background:#06150c;color:#fff}
input:focus{outline:2px solid #7bd14a}
.row{display:flex;gap:10px;flex-wrap:wrap;margin-top:20px}
button{padding:10px 16px;font-size:14px;border-radius:8px;border:1px solid #3c5b43;background:#16301f;color:#e9f3ea;cursor:pointer}
button.primary{background:#4ab012;border-color:#4ab012;color:#10211b;font-weight:600}
</style></head><body>
<h1>${esc(spec.heading)}</h1>
${spec.error ? `<p class="err" role="alert">${esc(spec.error)}</p>` : ''}
${spec.note ? `<p>${esc(spec.note)}</p>` : ''}
${fields}
<div class="row">${buttons}</div>
<script>
const go=(id)=>{const v={};document.querySelectorAll('input').forEach(i=>v[i.name]=i.value);window.ribdigiPrompt.submit(id,v)};
document.querySelectorAll('button').forEach(b=>b.addEventListener('click',()=>go(b.dataset.id)));
document.addEventListener('keydown',e=>{if(e.key==='Enter'&&${JSON.stringify(primary)})go(${JSON.stringify(primary)})});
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
export function showPrompt(spec: PromptSpec): Promise<PromptResult> {
  register();
  return new Promise((resolve) => {
    const win = new BrowserWindow({
      width: 560,
      height: 330 + spec.fields.length * 74 + (spec.note ? spec.note.split('\n').length * 18 : 0),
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
