import { useEffect, useRef, type ReactNode } from "react";
import { t as tr } from "./i18n";
import { Icon } from "./Icon";

/** Native modal semantics keep keyboard focus inside the utility and restore it on close. */
export function WorkspaceUtility({
  title,
  onClose,
  children,
}: {
  title: string;
  onClose: () => void;
  children: ReactNode;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const close = useRef(onClose);
  close.current = onClose;
  useEffect(() => {
    const element = dialog.current!;
    const previousFocus =
      document.activeElement instanceof HTMLElement
        ? document.activeElement
        : null;
    element.showModal();
    const originalOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => {
      element.close();
      document.body.style.overflow = originalOverflow;
      if (previousFocus?.isConnected)
        previousFocus.focus({ preventScroll: true });
    };
  }, []);
  return (
    <dialog
      ref={dialog}
      className="workspace-utility"
      aria-labelledby="workspace-utility-title"
      onCancel={(event) => {
        event.preventDefault();
        close.current();
      }}
      onClick={(event) => {
        if (event.target === event.currentTarget) close.current();
      }}
    >
      <div className="utility-surface">
        <header>
          <div>
            <div className="eyebrow">{tr("WORKSPACE UTILITY")}</div>
            <h2 id="workspace-utility-title">{title}</h2>
          </div>
          <button
            className="secondary icon-button"
            aria-label={tr("Close")}
            onClick={onClose}
          >
            <Icon name="close" />
          </button>
        </header>
        <div className="utility-body">{children}</div>
      </div>
    </dialog>
  );
}
