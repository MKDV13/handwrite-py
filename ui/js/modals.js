export function createModals() {
  let activeConfirmResolve = null;

  function showToast(message, kind = "info", options = null) {
    const container = document.getElementById("toast-container");
    const toast = document.createElement("div");
    toast.className = `toast is-${kind}`;
    const span = document.createElement("span");
    span.textContent = message;
    toast.appendChild(span);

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
        toast.remove();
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

    container.appendChild(toast);
    setTimeout(() => {
      toast.remove();
    }, durationMs);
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
        yesBtn.removeEventListener("click", onYes);
        noBtn.removeEventListener("click", onNo);
        window.removeEventListener("keydown", onKeyDown);
        activeConfirmResolve = null;
        resolve(answer);
      };
      const onYes = () => cleanup(true);
      const onNo = () => cleanup(false);
      const onKeyDown = (e) => {
        if (e.key === "Escape") {
          e.preventDefault();
          cleanup(false);
        }
      };
      yesBtn.addEventListener("click", onYes);
      noBtn.addEventListener("click", onNo);
      window.addEventListener("keydown", onKeyDown);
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
    if (options?.replaceLabel) {
      yesBtn.textContent = String(options.replaceLabel);
    }
    if (options?.cancelLabel) {
      noBtn.textContent = String(options.cancelLabel);
    }

    const appendBtn = document.createElement("button");
    appendBtn.type = "button";
    appendBtn.className = "btn";
    appendBtn.textContent = String(options?.appendLabel || "Append");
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
        appendBtn.remove();
        yesBtn.removeEventListener("click", onReplace);
        appendBtn.removeEventListener("click", onAppend);
        noBtn.removeEventListener("click", onCancel);
        window.removeEventListener("keydown", onKeyDown);
        activeConfirmResolve = null;
        resolve(answer);
      };
      const onReplace = () => cleanup("replace");
      const onAppend = () => cleanup("append");
      const onCancel = () => cleanup("cancel");
      const onKeyDown = (e) => {
        if (e.key === "Escape") {
          e.preventDefault();
          cleanup("cancel");
        }
      };
      yesBtn.addEventListener("click", onReplace);
      appendBtn.addEventListener("click", onAppend);
      noBtn.addEventListener("click", onCancel);
      window.addEventListener("keydown", onKeyDown);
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
    const returnFocusEl =
      document.activeElement && typeof document.activeElement.focus === "function"
        ? document.activeElement
        : null;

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
        fieldEl.removeEventListener("keydown", onFieldKeyDown);
        modal.removeEventListener("click", onBackdropClick);
        window.removeEventListener("keydown", onKeyDown);
        activeConfirmResolve = null;
        if (returnFocusEl && typeof returnFocusEl.focus === "function") {
          returnFocusEl.focus();
        }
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
      const onFieldKeyDown = (e) => {
        if (e.key === "Enter") {
          e.preventDefault();
          onConfirm();
        }
      };
      const onBackdropClick = (e) => {
        if (e.target === modal) cleanup(null);
      };
      const onKeyDown = (e) => {
        if (e.key === "Escape") {
          e.preventDefault();
          cleanup(null);
        }
      };
      confirmBtn.addEventListener("click", onConfirm);
      cancelBtn.addEventListener("click", onCancel);
      fieldEl.addEventListener("keydown", onFieldKeyDown);
      modal.addEventListener("click", onBackdropClick);
      window.addEventListener("keydown", onKeyDown);
    });
  }

  function isAnyModalOpen() {
    for (const id of [
      "modal-confirm",
      "modal-prompt-input",
      "modal-new-profile",
      "modal-digital-pad",
      "replicate-regions-modal",
    ]) {
      const el = document.getElementById(id);
      if (el && !el.classList.contains("is-hidden")) return true;
    }
    return false;
  }

  return { showToast, confirmAction, chooseAction, promptInput, isAnyModalOpen };
}
