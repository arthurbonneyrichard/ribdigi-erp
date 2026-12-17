'use client';

import { useEffect, useId, useRef, type ReactNode } from 'react';
import { reachable } from '../lib/dialogKeys';

type FormModalProps = {
  title: string;
  onClose: () => void;
  children: ReactNode;
  dirty?: boolean;
  busy?: boolean;
  /** Sticky footer actions (typically Save). Header Close is hidden unless `headerClose` is true. */
  footer?: ReactNode;
  /** Keep the header Close control. Defaults to true when `footer` is omitted. */
  headerClose?: boolean;
  closeLabel?: string;
  closeAriaLabel?: string;
};

export default function FormModal({
  title,
  onClose,
  children,
  dirty = false,
  busy = false,
  footer,
  headerClose,
  closeLabel = 'Close',
  closeAriaLabel,
}: FormModalProps) {
  const panelRef = useRef<HTMLDivElement>(null);
  const lastFocus = useRef<HTMLElement | null>(null);
  const dirtyRef = useRef(dirty);
  const busyRef = useRef(busy);
  const onCloseRef = useRef(onClose);
  // True once the person types or picks something since the dialog opened or the last save.
  // Many forms stay "dirty" after a successful save, so dirty alone would prompt falsely.
  const touchedRef = useRef(false);
  const titleId = useId();
  if (busyRef.current && !busy) touchedRef.current = false;
  dirtyRef.current = dirty;
  busyRef.current = busy;
  onCloseRef.current = onClose;

  const showHeaderClose = headerClose ?? footer == null;
  const showFooter = footer != null || !showHeaderClose;
  const footerCloseAria = closeAriaLabel ?? (closeLabel === 'Close' ? 'Close dialog' : closeLabel);

  function requestClose() {
    if (busyRef.current) return;
    if (dirtyRef.current && touchedRef.current && typeof window !== 'undefined' && !window.confirm('You have unsaved changes. Discard them?')) {
      return;
    }
    onCloseRef.current();
  }

  useEffect(() => {
    lastFocus.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    const panel = panelRef.current;
    const nodes = panel ? reachable(panel) : [];
    (nodes.find((el) => el.tagName === 'INPUT' || el.tagName === 'SELECT' || el.tagName === 'TEXTAREA') || nodes[0])?.focus();

    function onKey(e: KeyboardEvent) {
      const open = document.querySelectorAll('[data-form-modal]');
      if (open.length && open[open.length - 1] !== panel) return;
      if (e.key === 'Escape') {
        e.preventDefault();
        requestClose();
        return;
      }
      if (e.key !== 'Tab' || !panel) return;
      const list = reachable(panel);
      if (!list.length) return;
      const first = list[0];
      const last = list[list.length - 1];
      // A click on blank space or a button that disables itself leaves focus on the page body.
      const lost = document.activeElement === document.body;
      if (e.shiftKey && (lost || document.activeElement === first)) {
        e.preventDefault();
        last.focus();
      } else if (!e.shiftKey && (lost || document.activeElement === last)) {
        e.preventDefault();
        first.focus();
      }
    }
    function onEdit() {
      touchedRef.current = true;
    }
    document.addEventListener('keydown', onKey);
    panel?.addEventListener('input', onEdit, true);
    panel?.addEventListener('change', onEdit, true);
    return () => {
      document.removeEventListener('keydown', onKey);
      panel?.removeEventListener('input', onEdit, true);
      panel?.removeEventListener('change', onEdit, true);
      document.body.style.overflow = previousOverflow;
      lastFocus.current?.focus?.();
    };
    // requestClose reads latest dirty/busy via closure on each open.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  return (
    <div className="erp-modal-root">
      <div className="erp-modal-back" onClick={requestClose} aria-hidden />
      <div
        ref={panelRef}
        className="erp-modal"
        role="dialog"
        data-form-modal
        aria-modal="true"
        aria-labelledby={titleId}
      >
        <div className="erp-modal-head">
          <h3 id={titleId} style={{ margin: 0 }}>
            {title}
          </h3>
          {showHeaderClose ? (
            <button type="button" onClick={requestClose} disabled={busy} aria-label="Close dialog">
              Close
            </button>
          ) : null}
        </div>
        <div className="erp-modal-body">{children}</div>
        {showFooter ? (
          <div className="erp-modal-foot">
            {!showHeaderClose ? (
              <button type="button" onClick={requestClose} disabled={busy} aria-label={footerCloseAria}>
                {closeLabel}
              </button>
            ) : null}
            {footer}
          </div>
        ) : null}
      </div>
    </div>
  );
}
