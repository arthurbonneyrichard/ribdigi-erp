/**
 * A drop-in for dialog.showMessageBox with the app's modern look (rounded window, coloured icon, scrolling text).
 * Same options and the same { response } answer, so the plain Windows boxes can be replaced one for one.
 * Closing the window or pressing Esc answers with cancelId. The file pickers stay Windows' own.
 */
import type { BrowserWindow } from 'electron';
import { showPrompt } from './promptWindow';

export type BoxOptions = {
  type?: 'none' | 'info' | 'error' | 'question' | 'warning';
  title?: string;
  message: string;
  detail?: string;
  buttons?: string[];
  defaultId?: number;
  cancelId?: number;
  noLink?: boolean;
};

export function messageBox(a: BrowserWindow | BoxOptions, b?: BoxOptions): Promise<{ response: number }> {
  const parent = b ? (a as BrowserWindow) : undefined;
  const o = (b ?? a) as BoxOptions;
  const buttons = o.buttons?.length ? o.buttons : ['OK'];
  const primary = Math.min(Math.max(o.defaultId ?? 0, 0), buttons.length - 1);
  const cancel = o.cancelId ?? (buttons.length > 1 ? buttons.length - 1 : 0);
  const tone = o.type === 'none' || !o.type ? 'info' : o.type;
  return showPrompt(
    {
      title: o.title ?? 'Ribdigi ERP',
      heading: o.message,
      note: o.detail,
      noteLines: o.detail ? o.detail.split('\n').reduce((n, l) => n + Math.max(1, Math.ceil(l.length / 62)), 0) : 0,
      tone,
      fields: [],
      buttons: buttons.map((label, i) => ({ id: String(i), label, primary: i === primary })),
    },
    parent,
  ).then((r) => ({ response: r ? Number(r.button) : cancel }));
}

/** For failures that need a window: same look, one OK button. */
export function errorBox(title: string, message: string): Promise<{ response: number }> {
  return messageBox({ type: 'error', title, message: 'Something went wrong', detail: message });
}
