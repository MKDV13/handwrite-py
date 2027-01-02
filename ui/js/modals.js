import { t } from "./i18n.js";

export function trapModalFocus(
  modalEl,
  { onEscape = null, onEnter = null, cancelEl = null } = {}
) {
  if (!modalEl) return () => {};
  const returnFocusEl =
    document.activeElement && typeof document.activeElement.focus === "function"
      ? document.activeElement
      : null;
  let disposed = false;

  function getFocusableElements() {
    return Array.from(
      modalEl.querySelectorAll(
        'a[href], button:not(:disabled), input:not(:disabled):not([type="hidden"]), select:not(:disabled), textarea:not(:disabled), [tabindex]:not([tabindex="-1"])'
      )
    ).filter((el) => {
      if (el.hidden || el.getAttribute("aria-hidden") === "true") return false;
      if (el.closest(".is-hidden,[hidden]")) return false;
      for (let ancestor = el; ancestor && modalEl.contains(ancestor); ancestor = ancestor.parentElement) {
        const style = window.getComputedStyle(ancestor);
        if (style.display === "none" || style.visibility === "hidden") return false;
      }
      return el.getClientRects().length > 0;
    });
  }

  function onKeyDown(event) {
    if (
      !modalEl.isConnected ||
      modalEl.hidden ||
      modalEl.classList.contains("is-hidden")
    ) {
      return;
    }
    if (event.key === "Escape") {
      event.preventDefault();
      event.stopPropagation();
      onEscape?.(event);
      return;
    }

    if (event.key === "Enter" && onEnter && modalEl.contains(event.target)) {
      const target = event.target;
      const tagName = String(target?.tagName || "").toUpperCase();
      if (
        tagName !== "TEXTAREA" &&
        target !== cancelEl
      ) {
        event.preventDefault();
        onEnter(event);
        return;
      }
    }

    if (event.key !== "Tab") return;
    const focusable = getFocusableElements();
    if (focusable.length === 0) {
      event.preventDefault();
      return;
    }
    const first = focusable[0];
    const last = focusable[focusable.length - 1];
    const active = document.activeElement;
    if (!modalEl.contains(active)) {
      event.preventDefault();
      (event.shiftKey ? last : first).focus();
    } else if (event.shiftKey && active === first) {
      event.preventDefault();
      last.focus();
    } else if (!event.shiftKey && active === last) {
      event.preventDefault();
      first.focus();
    }
  }

  document.addEventListener("keydown", onKeyDown, true);
  const focusable = getFocusableElements();
  if (!modalEl.contains(document.activeElement) && focusable.length > 0) {
    focusable[0].focus();
  }

  return ({ restoreFocus = true } = {}) => {
    if (disposed) return;
    disposed = true;
    document.removeEventListener("keydown", onKeyDown, true);
    if (restoreFocus && returnFocusEl?.isConnected) returnFocusEl.focus();
  };
}

const MAX_VISIBLE_TOASTS = 4;

export function createModals() {
  let activeConfirmResolve = null;
  let stopConfirmFocusTrap = null;
  let stopPromptFocusTrap = null;
  const toastCleanup = new WeakMap();

  function removeToast(toast) {
    const cleanup = toastCleanup.get(toast);
    if (cleanup) cleanup();
    else toast.remove();
    toastCleanup.delete(toast);
  }

  function showToast(message, kind = "info", options = null) {
    const container = document.getElementById("toast-container");
    if (!container) return;
    const toast = document.createElement("div");
    toast.className = `toast is-${kind}`;
    toast.setAttribute("role", "status");
    const span = document.createElement("span");
    span.textContent = message;
    toast.appendChild(span);

    let timerId = null;
    let remainingMs = 0;
    let timerStartedAt = 0;
    let isHovered = false;
    let hasFocus = false;
    const clearTimer = () => {
      if (timerId !== null) {
        clearTimeout(timerId);
        timerId = null;
      }
    };
    const startTimer = () => {
      if (timerId !== null || isHovered || hasFocus || !toast.isConnected) return;
      timerStartedAt = Date.now();
      timerId = setTimeout(() => removeToast(toast, clearTimer), remainingMs);
    };
    const pauseTimer = () => {
      if (timerId === null) return;
      clearTimer();
      remainingMs = Math.max(0, remainingMs - (Date.now() - timerStartedAt));
    };
    const resumeTimer = () => {
      startTimer();
    };
    const onMouseEnter = () => {
      isHovered = true;
      pauseTimer();
    };
    const onMouseLeave = () => {
      isHovered = false;
      resumeTimer();
    };
    const onFocusIn = () => {
      hasFocus = true;
      pauseTimer();
    };
    const onFocusOut = (event) => {
      if (!toast.contains(event.relatedTarget)) {
        hasFocus = false;
        resumeTimer();
      }
    };
    toast.addEventListener("mouseenter", onMouseEnter);
    toast.addEventListener("mouseleave", onMouseLeave);
    toast.addEventListener("focusin", onFocusIn);
    toast.addEventListener("focusout", onFocusOut);
    toastCleanup.set(toast, () => {
      clearTimer();
      toast.removeEventListener("mouseenter", onMouseEnter);
      toast.removeEventListener("mouseleave", onMouseLeave);
      toast.removeEventListener("focusin", onFocusIn);
      toast.removeEventListener("focusout", onFocusOut);
      toast.remove();
    });

    const closeBtn = document.createElement("button");
    closeBtn.type = "button";
    closeBtn.className = "btn btn-icon btn-ghost toast-close-btn";
    closeBtn.setAttribute("aria-label", t("toast.close"));
    closeBtn.title = t("toast.close");
    closeBtn.textContent = "×";
    closeBtn.addEventListener("click", () => removeToast(toast));
    toast.appendChild(closeBtn);

    const hasAction = Boolean(
      options?.actionLabel && typeof options?.onAction === "function"
    );
    if (hasAction) {
      const actionBtn = document.createElement("button");
      actionBtn.type = "button";
      actionBtn.className = "btn btn-sm toast-action toast-action-btn";
      actionBtn.textContent = options.actionLabel;
      let acted = false;
      actionBtn.addEventListener("click", () => {
        if (acted) return;
        acted = true;
        removeToast(toast);
        options.onAction();
      });
      toast.appendChild(actionBtn);
    }

    const durationMs =
      Number.isFinite(options?.durationMs) && options.durationMs > 0
        ? options.durationMs
        : hasAction
          ? 7000
          : 4200;

    remainingMs = durationMs;
    while (container.querySelectorAll(".toast").length >= MAX_VISIBLE_TOASTS) {
      const oldest = container.querySelector(".toast");
      if (!oldest) break;
      removeToast(oldest);
    }
    container.appendChild(toast);
    startTimer();
  }

  function applyConfirmVariant(button, variant) {
    const originalPrimary = button.classList.contains("btn-primary");
    const originalDanger = button.classList.contains("btn-danger");
    if (variant === "danger") {
      button.classList.remove("btn-primary");
      button.classList.add("btn-danger");
    }
    return () => {
      button.classList.toggle("btn-primary", originalPrimary);
      button.classList.toggle("btn-danger", originalDanger);
    };
  }

  function confirmAction(title, message, options = null) {
    if (activeConfirmResolve) {
      return Promise.resolve(false);
    }

    const modal = document.getElementById("modal-confirm");
    const titleEl = document.getElementById("modal-confirm-title");
    const msgEl = document.getElementById("modal-confirm-message");
    const yesBtn = document.getElementById("btn-confirm-yes");
    const noBtn = document.getElementById("btn-confirm-no");

    const origYesLabel = yesBtn.textContent;
    const origNoLabel = noBtn.textContent;
    const restoreYesVariant = applyConfirmVariant(yesBtn, options?.variant);
    if (options?.confirmLabel) {
      yesBtn.textContent = String(options.confirmLabel);
    }
    if (options?.cancelLabel) {
      noBtn.textContent = String(options.cancelLabel);
    }

    titleEl.textContent = title;
    msgEl.textContent = message;
    modal.classList.remove("is-hidden");

    return new Promise((resolve) => {
      activeConfirmResolve = resolve;
      const cleanup = (answer) => {
        modal.classList.add("is-hidden");
        yesBtn.textContent = origYesLabel;
        noBtn.textContent = origNoLabel;
        restoreYesVariant();
        yesBtn.removeEventListener("click", onYes);
        noBtn.removeEventListener("click", onNo);
        stopConfirmFocusTrap?.();
        stopConfirmFocusTrap = null;
        activeConfirmResolve = null;
        resolve(answer);
      };
      const onYes = () => cleanup(true);
      const onNo = () => cleanup(false);
      stopConfirmFocusTrap = trapModalFocus(modal, {
        onEscape: () => cleanup(false),
        onEnter: () => onYes(),
        cancelEl: noBtn,
      });
      yesBtn.addEventListener("click", onYes);
      noBtn.addEventListener("click", onNo);
    });
  }

  function chooseAction(title, message, options = null) {
    if (activeConfirmResolve) {
      return Promise.resolve("cancel");
    }

    const modal = document.getElementById("modal-confirm");
    const titleEl = document.getElementById("modal-confirm-title");
    const msgEl = document.getElementById("modal-confirm-message");
    const yesBtn = document.getElementById("btn-confirm-yes");
    const noBtn = document.getElementById("btn-confirm-no");

    const origYesLabel = yesBtn.textContent;
    const origNoLabel = noBtn.textContent;
    const restoreYesVariant = applyConfirmVariant(yesBtn, options?.variant);
    if (options?.replaceLabel) {
      yesBtn.textContent = String(options.replaceLabel);
    }
    if (options?.cancelLabel) {
      noBtn.textContent = String(options.cancelLabel);
    }

    const appendBtn = document.createElement("button");
    appendBtn.type = "button";
    appendBtn.className = "btn";
    appendBtn.textContent = String(options?.appendLabel || "");
    if (yesBtn.parentElement) {
      yesBtn.parentElement.insertBefore(appendBtn, yesBtn);
    }

    titleEl.textContent = title;
    msgEl.textContent = message;
    modal.classList.remove("is-hidden");

    return new Promise((resolve) => {
      activeConfirmResolve = resolve;
      const cleanup = (answer) => {
        modal.classList.add("is-hidden");
        yesBtn.textContent = origYesLabel;
        noBtn.textContent = origNoLabel;
        restoreYesVariant();
        appendBtn.remove();
        yesBtn.removeEventListener("click", onReplace);
        appendBtn.removeEventListener("click", onAppend);
        noBtn.removeEventListener("click", onCancel);
        stopConfirmFocusTrap?.();
        stopConfirmFocusTrap = null;
        activeConfirmResolve = null;
        resolve(answer);
      };
      const onReplace = () => cleanup("replace");
      const onAppend = () => cleanup("append");
      const onCancel = () => cleanup("cancel");
      stopConfirmFocusTrap = trapModalFocus(modal, {
        onEscape: () => cleanup("cancel"),
        onEnter: () => onReplace(),
        cancelEl: noBtn,
      });
      yesBtn.addEventListener("click", onReplace);
      appendBtn.addEventListener("click", onAppend);
      noBtn.addEventListener("click", onCancel);
    });
  }

  function promptInput(options = null) {
    if (activeConfirmResolve) {
      return Promise.resolve(null);
    }

    const modal = document.getElementById("modal-prompt-input");
    const titleEl = document.getElementById("modal-prompt-title");
    const msgEl = document.getElementById("modal-prompt-message");
    const fieldEl = document.getElementById("modal-prompt-field");
    const confirmBtn = document.getElementById("btn-prompt-confirm");
    const cancelBtn = document.getElementById("btn-prompt-cancel");
    if (!modal || !titleEl || !msgEl || !fieldEl || !confirmBtn || !cancelBtn) {
      return Promise.resolve(null);
    }

    const origConfirmLabel = confirmBtn.textContent;
    const origCancelLabel = cancelBtn.textContent;
    titleEl.textContent = String(options?.title || "");
    msgEl.textContent = String(options?.message || "");
    msgEl.classList.toggle("is-hidden", !msgEl.textContent);
    fieldEl.placeholder = String(options?.placeholder || "");
    fieldEl.value = String(options?.defaultValue ?? "");
    if (options?.confirmLabel) {
      confirmBtn.textContent = String(options.confirmLabel);
    }
    if (options?.cancelLabel) {
      cancelBtn.textContent = String(options.cancelLabel);
    }

    modal.classList.remove("is-hidden");
    setTimeout(() => {
      fieldEl.focus();
      fieldEl.select?.();
    }, 0);

    return new Promise((resolve) => {
      activeConfirmResolve = resolve;
      const cleanup = (answer) => {
        modal.classList.add("is-hidden");
        confirmBtn.textContent = origConfirmLabel;
        cancelBtn.textContent = origCancelLabel;
        confirmBtn.removeEventListener("click", onConfirm);
        cancelBtn.removeEventListener("click", onCancel);
        modal.removeEventListener("click", onBackdropClick);
        stopPromptFocusTrap?.();
        stopPromptFocusTrap = null;
        activeConfirmResolve = null;
        resolve(answer);
      };
      const onConfirm = () => {
        const trimmed = fieldEl.value.trim();
        if (!trimmed) {
          fieldEl.focus();
          return;
        }
        cleanup(trimmed);
      };
      const onCancel = () => cleanup(null);
      const onBackdropClick = (e) => {
        if (e.target === modal) cleanup(null);
      };
      stopPromptFocusTrap = trapModalFocus(modal, {
        onEscape: () => cleanup(null),
        onEnter: () => onConfirm(),
        cancelEl: cancelBtn,
      });
      confirmBtn.addEventListener("click", onConfirm);
      cancelBtn.addEventListener("click", onCancel);
      modal.addEventListener("click", onBackdropClick);
    });
  }

  function isAnyModalOpen() {
    for (const id of [
      "modal-confirm",
      "modal-prompt-input",
      "modal-new-profile",
      "modal-digital-pad",
      "modal-autofill-json",
      "replicate-regions-modal",
      "shortcuts-modal",
      "templates-modal",
      "operation-progress-modal",
    ]) {
      const el = document.getElementById(id);
      if (el && !el.classList.contains("is-hidden")) return true;
    }
    return false;
  }

  return { showToast, confirmAction, chooseAction, promptInput, isAnyModalOpen };
}
