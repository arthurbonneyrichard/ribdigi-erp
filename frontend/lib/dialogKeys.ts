/**
 * Keyboard behaviour for pop-ups: focus moves in, Tab stays in, Escape closes and focus goes back.
 * Put `ref={dialogKeys}` on the `role="dialog"` element and `data-dialog-close` on its close button.
 * Escape presses that button, so a pop-up can never be closed in a way the screen does not offer.
 */

const FOCUSABLE =
  'a[href],button:not([disabled]),input:not([disabled]),select:not([disabled]),textarea:not([disabled]),summary,[tabindex]:not([tabindex="-1"])';

/** What Tab can actually reach: not hidden, and not inside a folded section. */
export function reachable(panel: HTMLElement) {
  return Array.from(panel.querySelectorAll<HTMLElement>(FOCUSABLE)).filter(
    (el) =>
      !el.hasAttribute('disabled') &&
      el.tabIndex !== -1 &&
      el.getClientRects().length > 0 &&
      !el.closest('details:not([open]) > :not(summary)'),
  );
}

// The last control used outside any pop-up: where focus returns. Read it from here, because a field
// with autoFocus takes focus before the pop-up's ref is attached.
let lastOutside: HTMLElement | null = null;
if (typeof document !== 'undefined') {
  document.addEventListener(
    'focusin',
    (e) => {
      const el = e.target as HTMLElement | null;
      if (el && !el.closest('[aria-modal="true"]')) lastOutside = el;
    },
    true,
  );
}

function isTopmost(node: HTMLElement) {
  const open = Array.from(document.querySelectorAll<HTMLElement>('[role="dialog"][aria-modal="true"]')).filter(
    (el) => el.getClientRects().length > 0,
  );
  return open[open.length - 1] === node;
}

export function dialogKeys(node: HTMLElement | null) {
  if (!node) return undefined;
  const opener = lastOutside;
  if (!node.hasAttribute('tabindex')) node.tabIndex = -1;
  // The pop-up itself, not its first field: a touch till must not raise the on-screen keyboard.
  if (!node.contains(document.activeElement)) node.focus({ preventScroll: true });

  function onKey(e: KeyboardEvent) {
    if (e.defaultPrevented || !node || !isTopmost(node)) return;
    if (e.key === 'Escape') {
      const close = node.querySelector<HTMLElement>('[data-dialog-close]');
      if (!close) return;
      e.preventDefault();
      close.click();
      return;
    }
    if (e.key !== 'Tab') return;
    const list = reachable(node);
    if (!list.length) return;
    const first = list[0];
    const last = list[list.length - 1];
    const at = document.activeElement;
    const outside = at === node || !node.contains(at);
    if (e.shiftKey && (outside || at === first)) {
      e.preventDefault();
      last.focus();
    } else if (!e.shiftKey && (outside || at === last)) {
      e.preventDefault();
      first.focus();
    }
  }

  document.addEventListener('keydown', onKey);
  return () => {
    document.removeEventListener('keydown', onKey);
    const at = document.activeElement;
    if ((!at || at === document.body || node.contains(at)) && opener?.isConnected) opener.focus({ preventScroll: true });
  };
}
