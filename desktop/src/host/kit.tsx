// Web implementations of the @decky/ui surface consumed by index.tsx.
//
// Scope is defined by what the plugin actually imports — nothing more. If a
// build fails on a missing export, add it here rather than editing index.tsx,
// which must stay byte-identical between the two targets.
import {
  forwardRef,
  useCallback,
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  type CSSProperties,
  type ReactNode,
  type Ref,
} from "react";
import { pushModal, type ModalHandle } from "./overlays";
import { focusFirstIn, inMouseMode, notifyLegend, registerFocusable, registerActions } from "./gamepad";
import { GamepadButtonId } from "./gamepad-buttons";
import { playSound } from "./sound";
import { t } from "../../../ui/app/i18n";

export { Navigation, Router } from "./router";

// Re-exported under the name index.tsx imports it by.
export { GamepadButtonId as GamepadButton };

// ── Focus containers ────────────────────────────────────────────────────────

// Focusable is the single most-used import (168 sites) and the cheapest to
// replace: on desktop, gamepad focus traversal collapses to ordinary DOM
// focus. `onActivate` is the gamepad A-button, which maps to click + Enter.
export type FocusableProps = {
  children?: ReactNode;
  style?: CSSProperties;
  className?: string;
  onActivate?: (e: any) => void;
  onClick?: (e: any) => void;
  onCancel?: (e: any) => void;
  // Steam controller callbacks the plugin attaches to Focusables. These are
  // driven by the gamepad manager (gamepad.ts), which routes button presses up
  // the Focusable ancestor chain.
  onButtonDown?: (e: any) => void;
  onButtonUp?: (e: any) => void;
  onCancelButton?: (e: any) => void;
  onSecondaryButton?: (e: any) => void;
  onOptionsButton?: (e: any) => void;
  onMenuButton?: (e: any) => void;
  onGamepadDirection?: (e: any) => void;
  onGamepadBlur?: (e: any) => void;
  onGamepadFocus?: (e: any) => void;
  noFocusRing?: boolean;
  autoFocus?: boolean;
  focusWithinClassName?: string;
  actionDescriptionMap?: Record<string, string>;
  "flow-children"?: string;
  [key: string]: any;
};

export const Focusable = forwardRef(function Focusable(
  props: FocusableProps,
  ref: Ref<HTMLDivElement>,
) {
  const {
    children,
    style,
    className,
    onActivate,
    onClick,
    onCancel,
    onButtonDown,
    onButtonUp,
    onCancelButton,
    onSecondaryButton,
    onOptionsButton,
    onMenuButton,
    onGamepadDirection,
    onGamepadBlur,
    onGamepadFocus,
    noFocusRing,
    autoFocus,
    focusWithinClassName,
    actionDescriptionMap,
    // Button-hint labels for the footer legend (Steam's bottom bar on the Deck).
    // Destructured out so they don't leak onto the DOM as unknown attributes;
    // registered with the gamepad layer below.
    onOKActionDescription,
    onSecondaryActionDescription,
    onOptionsActionDescription,
    onCancelActionDescription,
    // Steam layout hint with no web equivalent — drop it so React doesn't warn
    // about an unknown DOM attribute.
    "flow-children": _flowChildren,
    // Steam's NavEntryPositionPreferences: which child focus lands on when it
    // enters this container from outside. Carried as an attribute for move()
    // (gamepad.ts), which honours FIRST (0); the others match its geometry.
    navEntryPreferPosition,
    ...rest
  } = props;

  const activate = onActivate ?? onClick;
  const ownId = useId();

  // Live snapshot of this Focusable's button hints, read by computeLegend() when
  // it's the focused/hovered target. Kept in a ref so re-registration isn't
  // needed each time a label changes (e.g. "Delete" → "Confirm delete").
  const descRef = useRef({});
  descRef.current = {
    ok: onOKActionDescription,
    secondary: onSecondaryActionDescription,
    options: onOptionsActionDescription,
    cancel: onCancelActionDescription,
    activatable: !!(onActivate ?? onClick),
    canCancel: !!(onCancelButton ?? onCancel),
    select: actionDescriptionMap?.[GamepadButtonId.SELECT],
    start: actionDescriptionMap?.[GamepadButtonId.START],
  };

  // A label that changes under the focus is in the legend at once: with
  // useEffect a busy page drew the two several frames apart.
  const labels = Object.values(descRef.current).map(String).join("\n");
  const shownLabels = useRef(labels);
  useLayoutEffect(() => {
    if (shownLabels.current === labels) return;
    shownLabels.current = labels;
    notifyLegend();
  }, [labels]);

  // Disabled controls (e.g. GameActionButton with disabled) render as this
  // Focusable WITHOUT a `disabled` prop — the callers gate their own onClick and
  // only signal disabled visually, by dimming inline opacity. Detect that and
  // drop the tabindex entirely (not -1: a -1 element is still script-focusable).
  // A non-tabbable div is neither a spatial-nav target nor a `.focus()` landing
  // spot, so index.tsx's footer focus-repair (Back's onFocused →
  // _forceGamepadFocus → el.focus() on the primary) can't strand gamepad focus
  // on a greyed-out, invisible button. Inline opacity only reflects what a
  // caller set directly (CSS keyframe fades don't appear here), so this keys off
  // the disabled convention specifically. Restored automatically when the
  // control re-enables (opacity back to 1 → re-render).
  const dimmed =
    style?.opacity != null && Number(style.opacity) < 1;
  const tabIndex = dimmed ? undefined : activate ? 0 : -1;

  // Register this Focusable's controller handlers so the gamepad manager can
  // route button events to it (and its ancestors). Re-registers if a handler
  // identity changes. The callback ref also forwards to any external ref.
  const cleanup = useRef<(() => void) | null>(null);
  const cleanupActions = useRef<(() => void) | null>(null);
  const setRef = useCallback(
    (el: HTMLDivElement | null) => {
      cleanup.current?.();
      cleanup.current = null;
      cleanupActions.current?.();
      cleanupActions.current = null;
      if (el) {
        cleanup.current = registerFocusable(el, {
          onButtonDown,
          onButtonUp,
          onCancelButton,
          onSecondaryButton,
          onOptionsButton,
          onMenuButton,
        });
        cleanupActions.current = registerActions(el, () => descRef.current);
      }
      if (typeof ref === "function") ref(el);
      else if (ref) (ref as any).current = el;
    },
    [ref, onButtonDown, onButtonUp, onCancelButton, onSecondaryButton,
     onOptionsButton, onMenuButton],
  );

  return (
    <div
      ref={setRef}
      style={style}
      className={
        "desk-focusable" +
        (noFocusRing ? " desk-no-focus-ring" : "") +
        (className ? " " + className : "")
      }
      tabIndex={tabIndex}
      // A div says nothing to a screen reader. Anything that can be activated
      // is a button unless the caller says otherwise (tab, switch, menuitem):
      // `rest` comes after this and wins. A container gets no role.
      role={activate ? "button" : undefined}
      aria-disabled={((activate || rest.role) && dimmed) || undefined}
      // A row that is only read ("group") is not named after its text the way a
      // button is, and landing on it would say nothing: point it at itself.
      {...(rest.role === "group" && !rest["aria-label"]
        ? { id: ownId, "aria-labelledby": rest.id ?? ownId } : null)}
      // A caller's autoFocus is a controller affordance ("start the pad here").
      // With the mouse driving, honouring it lights a control up unprompted, so
      // drop it and let the pointer decide.
      autoFocus={autoFocus && !inMouseMode()}
      onClick={(e) => activate?.(e)}
      onContextMenu={(e) => {
        // Right-click is the pad's secondary button (game Details, profile
        // Manage): the action people reach for most after Enter, so it gets
        // the easy click. Only swallow the native menu when there is one.
        if (!onSecondaryButton) return;
        e.preventDefault();
        e.stopPropagation();
        onSecondaryButton(e);
      }}
      onAuxClick={(e) => {
        // Middle-click: the options slot (Account, Sync, Delete…), which
        // right-click used to carry.
        if (e.button !== 1 || !onOptionsButton) return;
        e.preventDefault();
        e.stopPropagation();
        onOptionsButton(e);
      }}
      onMouseDown={(e) => {
        // A middle press would otherwise start the browser's autoscroll.
        if (e.button === 1 && onOptionsButton) e.preventDefault();
      }}
      onKeyDown={(e) => {
        // Don't hijack Enter/Space when the key was pressed inside an editable
        // control nested under this Focusable — the input needs the space to
        // type it and Enter to submit. Without this, keydown bubbling up to a
        // wrapping Focusable eats every space in wizard text fields.
        const t = e.target as HTMLElement;
        const editable =
          t.tagName === "INPUT" ||
          t.tagName === "TEXTAREA" ||
          t.isContentEditable;
        // Keyboard equivalents for the pad's non-primary face buttons, so a
        // keyboard-only user can reach the same actions the footer legend
        // advertises. Checked before the plain-Enter case, which would otherwise
        // swallow Shift+Enter.
        // Space is the secondary button (Shift+Enter still works, for hands
        // that learned it); M ("more") and the Menu key are options.
        // Each key stops at the first control that handles it, so a Space that
        // pressed a button doesn't also open the Details of a card around it,
        // while one pressed on a card with no Details of its own still reaches
        // a page-level action (the library's Account on M).
        const plain = !e.ctrlKey && !e.altKey && !e.metaKey;
        if (!editable && onSecondaryButton && ((e.key === " " && plain && !e.shiftKey) || (e.shiftKey && e.key === "Enter"))) {
          e.preventDefault();
          e.stopPropagation();
          onSecondaryButton(e);
        } else if (!editable && onOptionsButton && (e.key === "ContextMenu" || (plain && !e.shiftKey && (e.key === "m" || e.key === "M")))) {
          e.preventDefault();
          e.stopPropagation();
          onOptionsButton(e);
        } else if (!editable && activate && (e.key === "Enter" || e.key === " ")) {
          e.preventDefault();
          // Space now also means Details: don't let it reach a wrapping card.
          if (e.key === " ") e.stopPropagation();
          playSound("activate");
          activate(e);
        } else if ((onCancelButton ?? onCancel) && e.key === "Escape") {
          e.preventDefault();
          playSound("back");
          (onCancelButton ?? onCancel)!(e);
        }
      }}
      onBlur={onGamepadBlur}
      onFocus={onGamepadFocus}
      data-nav-entry={navEntryPreferPosition}
      {...rest}
    >
      {children}
    </div>
  );
});

// ── Panels ──────────────────────────────────────────────────────────────────

export function PanelSection({
  title,
  children,
}: {
  title?: string;
  children?: ReactNode;
}) {
  return (
    <div className="desk-panel-section">
      {title ? <div className="desk-panel-title">{title}</div> : null}
      {children}
    </div>
  );
}

export function PanelSectionRow({ children }: { children?: ReactNode }) {
  return <div className="desk-panel-row">{children}</div>;
}

// ── Buttons ─────────────────────────────────────────────────────────────────

export function ButtonItem({
  children,
  onClick,
  disabled,
  description,
  label,
  bottomSeparator,
  ...rest
}: {
  children?: ReactNode;
  onClick?: (e: any) => void;
  disabled?: boolean;
  description?: ReactNode;
  label?: ReactNode;
  layout?: string;
  bottomSeparator?: string;
  [key: string]: any;
}) {
  // `layout` is a Steam presentation hint; intentionally not forwarded to DOM.
  const { layout: _layout, ...safe } = rest;
  return (
    <div
      className={
        "desk-button-item" + (bottomSeparator ? " desk-sep" : "")
      }
    >
      {label ? <div className="desk-item-label">{label}</div> : null}
      <button
        type="button"
        className="desk-button"
        disabled={disabled}
        onClick={onClick}
        {...safe}
      >
        {children}
      </button>
      {description ? (
        <div className="desk-item-description">{description}</div>
      ) : null}
    </div>
  );
}

export const DialogButton = forwardRef(function DialogButton(
  {
    children,
    onClick,
    disabled,
    style,
    className,
    ...rest
  }: {
    children?: ReactNode;
    onClick?: (e: any) => void;
    disabled?: boolean;
    style?: CSSProperties;
    className?: string;
    [key: string]: any;
  },
  ref: Ref<HTMLButtonElement>,
) {
  return (
    <button
      ref={ref}
      type="button"
      className={"desk-dialog-button" + (className ? " " + className : "")}
      style={style}
      disabled={disabled}
      onClick={onClick}
      {...rest}
    >
      {children}
    </button>
  );
});

// ── Text input ──────────────────────────────────────────────────────────────

export const TextField = forwardRef(function TextField(
  {
    value,
    onChange,
    label,
    placeholder,
    bIsPassword,
    disabled,
    style,
    className,
    mustBeNumeric,
    ...rest
  }: {
    value?: string;
    onChange?: (e: any) => void;
    label?: ReactNode;
    placeholder?: string;
    bIsPassword?: boolean;
    disabled?: boolean;
    style?: CSSProperties;
    className?: string;
    mustBeNumeric?: boolean;
    [key: string]: any;
  },
  ref: Ref<HTMLInputElement>,
) {
  return (
    <div className="desk-textfield">
      {label ? <div className="desk-item-label">{label}</div> : null}
      <input
        ref={ref}
        className={"desk-input" + (className ? " " + className : "")}
        style={style}
        type={bIsPassword ? "password" : mustBeNumeric ? "number" : "text"}
        value={value}
        placeholder={placeholder}
        disabled={disabled}
        onChange={onChange}
        {...rest}
      />
    </div>
  );
});

// ── Modals ──────────────────────────────────────────────────────────────────

export function ModalRoot({
  children,
  closeModal,
  onCancel,
  onEscKeypress,
  bHideCloseIcon,
  className,
  // Deck-only prop naming the inner panel element; this modal is a single
  // div, so consume it here rather than letting it spread onto the DOM (React
  // would warn about an unknown `modalClassName` attribute). Callers that style
  // via it also pass the same value as `className`, which we keep below.
  modalClassName: _modalClassName,
  ...rest
}: {
  children?: ReactNode;
  closeModal?: () => void;
  onCancel?: () => void;
  onEscKeypress?: () => void;
  bHideCloseIcon?: boolean;
  className?: string;
  modalClassName?: string;
  [key: string]: any;
}) {
  const dismiss = onCancel ?? onEscKeypress ?? closeModal;
  const rootRef = useRef<HTMLDivElement>(null);
  // Seed controller focus into the modal on mount, the way Steam's ModalRoot
  // hands gamepad focus to the modal on the Deck. Without it the pad's origin
  // stays on the background control that opened the modal and the modal can't be
  // driven. Two ticks: 60ms lands the highlight fast; the later tick re-asserts
  // past a plugin panel that grabs `autoFocus` after us (which otherwise leaves
  // focus on the enclosing wrapper, not a row). focusFirstIn leaves focus alone
  // if it's already on a real row, so the re-assert never fights the user.
  useEffect(() => {
    const timers = [60, 260].map((d) =>
      setTimeout(() => { if (rootRef.current) focusFirstIn(rootRef.current); }, d));
    return () => timers.forEach(clearTimeout);
  }, []);
  // Register the modal root itself as a Focusable carrying onCancelButton, so the
  // controller's B button dismisses the modal. On the Deck, ModalRoot's onCancel/
  // onEscKeypress are wired to Steam's native B handling; this shell has no such
  // wiring, and a bHideCloseIcon modal (e.g. the core picker) then has no ✕ and
  // no B route either — trapping the user. Registering here means routeButton()
  // finds this handler while walking up from any focused row inside the modal.
  const dismissRef = useRef(dismiss);
  dismissRef.current = dismiss;
  useEffect(() => {
    if (!rootRef.current) return;
    return registerFocusable(rootRef.current, {
      onCancelButton: (e: any) => {
        e?.stopPropagation?.();
        dismissRef.current?.();
      },
    });
  }, []);
  return (
    <div
      ref={rootRef}
      // Compose, don't let a caller's className replace desk-modal: the gamepad
      // focus trap (focusRoot) keys off .desk-modal, so dropping it makes the
      // modal uncontrollable and nav leaks to the background.
      className={"desk-modal" + (className ? " " + className : "")}
      role="dialog"
      aria-modal="true"
      onKeyDown={(e) => {
        if (e.key === "Escape") {
          e.stopPropagation();
          (onEscKeypress ?? dismiss)?.();
        }
      }}
      {...rest}
    >
      {!bHideCloseIcon && dismiss ? (
        <button className="desk-modal-close" aria-label={t("launch.close")} onClick={dismiss} type="button">
          ✕
        </button>
      ) : null}
      {children}
    </div>
  );
}

/**
 * Decky injects a `closeModal` prop into the element it is handed. We do the
 * same by cloning the element with the handle's Close bound in.
 */
export function showModal(element: any, _parent?: any): ModalHandle {
  return pushModal((handle) => {
    if (element && typeof element === "object" && "type" in element) {
      const Cmp = element.type;
      return <Cmp {...element.props} closeModal={handle.Close} />;
    }
    return element;
  });
}

// ── Context menus ───────────────────────────────────────────────────────────

export function Menu({
  children,
  label,
  cancelText: _cancelText,
  onCancel,
  ...rest
}: {
  children?: ReactNode;
  label?: ReactNode;
  cancelText?: string;
  onCancel?: () => void;
  [key: string]: any;
}) {
  return (
    <div className="desk-menu" role="menu" {...rest}>
      {label ? <div className="desk-menu-label">{label}</div> : null}
      {children}
    </div>
  );
}

export function MenuItem({
  children,
  onSelected,
  onClick,
  disabled,
  ...rest
}: {
  children?: ReactNode;
  onSelected?: () => void;
  onClick?: () => void;
  disabled?: boolean;
  [key: string]: any;
}) {
  const act = onSelected ?? onClick;
  return (
    <button
      type="button"
      role="menuitem"
      className="desk-menu-item"
      disabled={disabled}
      onClick={() => act?.()}
      {...rest}
    >
      {children}
    </button>
  );
}

function ContextMenuOverlay({ element, onClose }: { element: ReactNode; onClose: () => void }) {
  const rootRef = useRef<HTMLDivElement>(null);
  // Seed controller focus into the menu on mount (see ModalRoot's effect).
  useEffect(() => {
    const timers = [60, 260].map((d) =>
      setTimeout(() => { if (rootRef.current) focusFirstIn(rootRef.current); }, d));
    return () => timers.forEach(clearTimeout);
  }, []);
  // B dismisses the menu (see ModalRoot's registration).
  useEffect(() => {
    if (!rootRef.current) return;
    return registerFocusable(rootRef.current, {
      onCancelButton: (e: any) => { e?.stopPropagation?.(); onClose(); },
    });
  }, [onClose]);
  return (
    <div ref={rootRef} className="desk-context-menu" onClick={onClose}>
      {element}
    </div>
  );
}

export function showContextMenu(element: any, _parent?: any): ModalHandle {
  return pushModal((handle) => (
    <ContextMenuOverlay element={element} onClose={handle.Close} />
  ));
}

// ── Misc ────────────────────────────────────────────────────────────────────

export const staticClasses = {
  Title: "desk-title",
};
