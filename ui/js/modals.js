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
      actionBtn.className = "btn btn-sm toast-action";
      actionBtn.textContent = options.actionLabel;
      actionBtn.addEventListener("click", () => {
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

  function isAnyModalOpen() {
    for (const id of ["modal-confirm", "modal-new-profile", "modal-digital-pad"]) {
      const el = document.getElementById(id);
      if (el && !el.classList.contains("is-hidden")) return true;
    }
    return false;
  }

  return { showToast, confirmAction, isAnyModalOpen };
}
