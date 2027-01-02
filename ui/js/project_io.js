import { formatBackendError } from "./i18n.js";

export function createProjectIo(context) {
  const {
    state,
    api,
    showToast,
    t,
    confirmAction,
    buildProjectState,
    applyLoadedProject,
    updateProjectBadge,
    setDirtyState,
    onRecentProjectsChanged,
    onProjectSaved = null,
    onProjectLoaded = null,
    onExportMissingChars = null,
    runWithProgress = null,
    pdfRegions,
    btnSaveProject,
    btnExportPdf,
    getIsSavingProject,
    setIsSavingProject,
  } = context;

  async function confirmDiscardUnsavedChanges() {
    if (!state.dirty) return true;
    return confirmAction(
      t("modals.unsavedTitle"),
      t("modals.unsavedOpenProjectMessage"),
      { variant: "danger" }
    );
  }

  async function openProjectFromPath(path) {
    if (!(await confirmDiscardUnsavedChanges())) return false;
    const loaded = await api.load_project(path);
    if (!loaded?.ok) {
      showToast(formatBackendError(loaded, "common.error"), "error");
      return false;
    }
    if (Array.isArray(loaded.recent_projects)) {
      onRecentProjectsChanged?.(loaded.recent_projects);
    }
    await applyLoadedProject(
      loaded.state,
      loaded.path,
      null,
      loaded.figures_meta || null,
      loaded.pdf_document_info || null
    );
    onProjectLoaded?.();
    showToast(
      t("toast.projectLoaded", {
        name: loaded.path.split(/[\\/]/).pop(),
      }),
      "success"
    );
    return true;
  }

  async function openRecentProjectFromPath(path) {
    if (!path) return false;
    if (!(await confirmDiscardUnsavedChanges())) return false;
    const loader =
      typeof api.open_recent_project === "function"
        ? () => api.open_recent_project(path)
        : () => api.load_project(path);
    const loaded = await loader();
    if (!loaded?.ok) {
      if (Array.isArray(loaded?.recent_projects)) {
        onRecentProjectsChanged?.(loaded.recent_projects);
      }
      const baseName = String(path).split(/[\\/]/).pop() || path;
      showToast(
        loaded?.missing
          ? t("recent.missingFileToast", { name: baseName })
          : formatBackendError(loaded, "common.error"),
        "error"
      );
      return false;
    }
    if (Array.isArray(loaded.recent_projects)) {
      onRecentProjectsChanged?.(loaded.recent_projects);
    }
    await applyLoadedProject(
      loaded.state,
      loaded.path,
      null,
      loaded.figures_meta || null,
      loaded.pdf_document_info || null
    );
    onProjectLoaded?.();
    showToast(
      t("toast.projectLoaded", {
        name: loaded.path.split(/[\\/]/).pop(),
      }),
      "success"
    );
    return true;
  }

  async function handleOpenProject() {
    try {
      const pick = await api.pick_project_file();
      if (!pick?.ok) {
        showToast(formatBackendError(pick, "common.error"), "error");
        return;
      }
      if (pick.cancelled || !pick.path) return;

      await openProjectFromPath(pick.path);
    } catch (err) {
      showToast(err?.message || t("common.error"), "error");
    }
  }

  async function handleSaveProject() {
    if (getIsSavingProject()) return false;
    setIsSavingProject(true);
    btnSaveProject.disabled = true;
    try {
      let targetPath = state.currentProjectPath;
      if (!targetPath) {
        const dlg = await api.save_project_dialog();
        if (!dlg?.ok) {
          showToast(formatBackendError(dlg, "common.error"), "error");
          return false;
        }
        if (dlg.cancelled || !dlg.path) return false;
        targetPath = dlg.path;
      }

      const res = await api.save_project(buildProjectState(), targetPath);
      if (!res?.ok) {
        showToast(formatBackendError(res, "common.error"), "error");
        return false;
      }
      state.currentProjectPath = res.path;
      state.currentProjectDisplayName = null;
      if (typeof setDirtyState === "function") {
        setDirtyState(false);
      } else {
        state.dirty = false;
        updateProjectBadge();
      }
      onProjectSaved?.();
      if (Array.isArray(res.recent_projects)) {
        onRecentProjectsChanged?.(res.recent_projects);
      }
      showToast(
        t("toast.projectSaved", { name: res.path.split(/[\\/]/).pop() }),
        "success"
      );
      return true;
    } catch (err) {
      showToast(err?.message || t("common.error"), "error");
      return false;
    } finally {
      setIsSavingProject(false);
      btnSaveProject.disabled = false;
    }
  }

  async function handleExportPdf() {
    if (state.writeMode === "pdf_regions") {
      await pdfRegions.exportFilledPdf();
      return;
    }
    if (btnExportPdf.disabled) return;
    btnExportPdf.disabled = true;
    try {
      const dlg = await api.save_pdf_dialog();
      if (!dlg?.ok) {
        showToast(formatBackendError(dlg, "common.error"), "error");
        return;
      }
      if (dlg.cancelled || !dlg.path) return;

      const invokeExport = () => api.export_pdf(buildProjectState(), dlg.path);
      const res = runWithProgress
        ? await runWithProgress("export_pdf", invokeExport)
        : await invokeExport();
      if (!res?.ok) {
        if (res?.cancelled || res?.error_code === "operation_cancelled") {
          showToast(formatBackendError(res, "errors.operation_cancelled"), "info");
        } else {
          showToast(formatBackendError(res, "common.error"), "error");
        }
        return;
      }
      if (res.booklet) {
        showToast(
          t("booklet.exportedToast", {
            sheets: res.booklet_sheets || 0,
            pages: res.booklet_pages || 0,
            blanks: res.booklet_blank_pages || 0,
          }),
          "success"
        );
      } else {
        showToast(
          t("toast.pdfExported", { pages: res.num_pages }),
          "success"
        );
      }
      onExportMissingChars?.(res);
      await api.open_in_os(res.pdf);
    } catch (err) {
      showToast(err?.message || t("common.error"), "error");
    } finally {
      btnExportPdf.disabled = false;
    }
  }

  async function handleExportPngs(btnEl = null, transparentInk = false) {
    if (state.writeMode === "pdf_regions" && !pdfRegions.hasDocument()) {
      showToast(t("toast.pdfRegionsNeedDoc"), "warning");
      return;
    }
    if (btnEl) btnEl.disabled = true;
    try {
      const pick = await api.pick_export_folder();
      if (!pick?.ok) {
        showToast(formatBackendError(pick, "common.error"), "error");
        return;
      }
      if (pick.cancelled || !pick.path) return;
      const payload = {
        ...buildProjectState(),
        transparent_ink: Boolean(transparentInk),
      };
      const invokeExport = () => api.export_images_folder(payload, pick.path);
      const res = runWithProgress
        ? await runWithProgress("export_pngs", invokeExport)
        : await invokeExport();
      if (!res?.ok) {
        if (res?.cancelled || res?.error_code === "operation_cancelled") {
          showToast(formatBackendError(res, "errors.operation_cancelled"), "info");
        } else {
          showToast(formatBackendError(res, "common.error"), "error");
        }
        return;
      }
      showToast(
        t("comics.pngsExportedToast", { count: res.num_pages }),
        (res.overflow_ids || []).length > 0 ? "warning" : "success"
      );
      onExportMissingChars?.(res);
      if (res.dir) await api.open_in_os(res.dir);
    } catch (err) {
      showToast(err?.message || t("common.error"), "error");
    } finally {
      if (btnEl) btnEl.disabled = false;
    }
  }

  async function handleExportCbz(btnEl = null) {
    if (state.writeMode === "pdf_regions" && !pdfRegions.hasDocument()) {
      showToast(t("toast.pdfRegionsNeedDoc"), "warning");
      return;
    }
    if (btnEl) btnEl.disabled = true;
    try {
      const dlg = await api.save_cbz_dialog();
      if (!dlg?.ok) {
        showToast(formatBackendError(dlg, "common.error"), "error");
        return;
      }
      if (dlg.cancelled || !dlg.path) return;
      const invokeExport = () => api.export_cbz(buildProjectState(), dlg.path);
      const res = runWithProgress
        ? await runWithProgress("export_cbz", invokeExport)
        : await invokeExport();
      if (!res?.ok) {
        if (res?.cancelled || res?.error_code === "operation_cancelled") {
          showToast(formatBackendError(res, "errors.operation_cancelled"), "info");
        } else {
          showToast(formatBackendError(res, "common.error"), "error");
        }
        return;
      }
      showToast(
        t("comics.cbzExportedToast", { pages: res.num_pages }),
        (res.overflow_ids || []).length > 0 ? "warning" : "success"
      );
      onExportMissingChars?.(res);
      if (res.parent_dir) await api.open_in_os(res.parent_dir);
    } catch (err) {
      showToast(err?.message || t("common.error"), "error");
    } finally {
      if (btnEl) btnEl.disabled = false;
    }
  }

  return {
    confirmDiscardUnsavedChanges,
    openProjectFromPath,
    openRecentProjectFromPath,
    handleOpenProject,
    handleSaveProject,
    handleExportPdf,
    handleExportPngs,
    handleExportCbz,
  };
}
