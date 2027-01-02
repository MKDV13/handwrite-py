"""Coesao de responsabilidades extraidas de ``bridge.py``."""

from __future__ import annotations

from handwrite.bridge import (
    Any,
    OPEN_IN_OS_SAFE_EXTS,
    PAPER_PRESETS,
    Path,
    SUPPORTED_UI_LANGUAGES,
    __version__,
    _dialog_constant,
    _err,
    _extract_multiple_paths,
    _extract_single_path,
    _normalize_editor_split_ratio,
    _normalize_seed,
    _normalize_ui_language,
    _normalize_ui_theme,
    _ok,
    _resolve_demo_dir,
    _resolve_package_root,
    atomic_write_json,
    get_profile_lock,
    is_unc_path,
    json,
    list_profiles,
    os,
    platform,
    reject_unc_path,
    subprocess,
    sys,
    webbrowser,
)

import handwrite.bridge as _bridge


class BridgeUtilsMixin:
    def _set_window(self, window: Any | None) -> None:
        """Associa a janela pywebview ativa para dialogos nativos de arquivo."""
        self._window = window
        self._native_drop_enabled = False

    def _demo_dir_override(self) -> Path | None:
        cand_base = self._base_dir / "assets" / "demo_profile"
        if (cand_base / "metadados.json").is_file():
            return cand_base
        cand_res = self._resource_dir / "assets" / "demo_profile"
        if (cand_res / "metadados.json").is_file():
            return cand_res
        return None

    def _resolve_icon_ico(self) -> Path | None:
        for root in (self._base_dir, self._resource_dir):
            cand = root / "assets" / "icon.ico"
            if cand.is_file():
                return cand.resolve()
        return None

    def _available_profiles(self) -> list[dict[str, Any]]:
        return list_profiles(
            self._base_dir,
            demo_dir=self._demo_dir_override(),
            include_builtin_demo=True,
        )

    def _is_authorized_profile_dir(self, candidate: Path) -> bool:
        """Garante que o diretorio de perfil esta contido em perfis/, glifos/ ou demo_profile."""
        try:
            resolved = candidate.resolve()
        except OSError:
            return False
        perfis_root = (self._base_dir / "perfis").resolve()
        if resolved != perfis_root and resolved.is_relative_to(perfis_root):
            return True
        glifos_root = (self._base_dir / "glifos").resolve()
        if resolved == glifos_root and resolved.is_relative_to(glifos_root):
            return True
        demo_dir = _resolve_demo_dir(self._base_dir, self._demo_dir_override())
        if demo_dir is not None:
            try:
                demo_root = demo_dir.resolve()
            except OSError:
                demo_root = None
            if (
                demo_root is not None
                and resolved == demo_root
                and resolved.is_relative_to(demo_root)
            ):
                return True
        return False

    def _match_available_profile(self, ref: str | Path | None) -> dict[str, Any] | None:
        """Localiza perfil disponivel apenas contra _available_profiles() (sem tocar caminhos arbitrários)."""
        if ref is None or str(ref).strip() == "":
            return None
        raw = str(ref).strip()
        if is_unc_path(raw):
            return None
        raw_cf = raw.casefold()
        disponiveis = self._available_profiles()

        for item in disponiveis:
            if item["id"].casefold() == raw_cf:
                return item

        raw_norm = os.path.normcase(os.path.normpath(raw))
        rel_base_norm = (
            os.path.normcase(os.path.normpath(os.path.join(str(self._base_dir), raw)))
            if not os.path.isabs(raw)
            else None
        )
        rel_perfis_norm = (
            os.path.normcase(
                os.path.normpath(os.path.join(str(self._base_dir), "perfis", raw))
            )
            if not os.path.isabs(raw)
            else None
        )

        for item in disponiveis:
            item_path_norm = os.path.normcase(os.path.normpath(item["caminho"]))
            if (
                item["caminho"].casefold() == raw_cf
                or item_path_norm == raw_norm
                or (rel_base_norm is not None and item_path_norm == rel_base_norm)
                or (rel_perfis_norm is not None and item_path_norm == rel_perfis_norm)
            ):
                return item

        for item in disponiveis:
            if item["nome"].casefold() == raw_cf:
                return item

        folder_name = Path(raw.replace("\\", "/")).name.casefold()
        if folder_name == "demo_profile":
            for item in disponiveis:
                if item["id"].casefold() == "demo":
                    return item
        elif folder_name == "glifos":
            for item in disponiveis:
                if item["id"].casefold() == "legacy_glifos":
                    return item
        elif folder_name:
            for item in disponiveis:
                if item["id"].casefold() == folder_name:
                    return item

        return None

    def _normalize_profile_id(self, profile_ref: Any) -> str:
        """Converte referencia de perfil em id estavel para persistencia em .hwpy."""
        if profile_ref is None or str(profile_ref).strip() == "":
            return ""
        matched = self._match_available_profile(profile_ref)
        if matched is not None:
            return str(matched["id"])
        raw = str(profile_ref).strip()
        folder_name = Path(raw.replace("\\", "/")).name.casefold()
        if folder_name == "demo_profile":
            return "demo"
        if folder_name == "glifos":
            return "legacy_glifos"
        return raw

    def _resolve_profile_dir(self, profile: str | Path | None) -> Path:
        """Resolve caminho de perfil estritamente dentro das raizes autorizadas."""
        disponiveis = self._available_profiles()
        if profile is None or str(profile).strip() == "":
            if not disponiveis:
                raise FileNotFoundError("Nenhum perfil de caligrafia disponivel.")
            primeiro = Path(disponiveis[0]["caminho"])
            if not self._is_authorized_profile_dir(primeiro):
                raise ValueError("Perfil padrao fora das pastas autorizadas.")
            return primeiro.resolve()

        ref = reject_unc_path(profile, "Perfil")
        cand = Path(ref)

        if cand.is_absolute():
            if not self._is_authorized_profile_dir(cand):
                raise ValueError(
                    f"Perfil fora das pastas autorizadas bloqueado: {profile!r}"
                )
            if cand.is_dir() and (cand / "metadados.json").is_file():
                return cand.resolve()
            raise FileNotFoundError(f"Perfil de caligrafia nao encontrado: {profile!r}")

        has_sep_or_parent = "/" in ref or "\\" in ref or ".." in cand.parts
        if has_sep_or_parent:
            for rel_cand in (
                self._base_dir / cand,
                self._base_dir / "perfis" / cand,
            ):
                if (
                    self._is_authorized_profile_dir(rel_cand)
                    and rel_cand.is_dir()
                    and (rel_cand / "metadados.json").is_file()
                ):
                    return rel_cand.resolve()
            if not any(
                self._is_authorized_profile_dir(c)
                for c in (self._base_dir / cand, self._base_dir / "perfis" / cand)
            ):
                raise ValueError(
                    f"Perfil fora das pastas autorizadas bloqueado: {profile!r}"
                )
            raise FileNotFoundError(f"Perfil de caligrafia nao encontrado: {profile!r}")

        for rel_cand in (
            self._base_dir / "perfis" / cand,
            self._base_dir / cand,
        ):
            if (
                self._is_authorized_profile_dir(rel_cand)
                and rel_cand.is_dir()
                and (rel_cand / "metadados.json").is_file()
            ):
                return rel_cand.resolve()

        matched = self._match_available_profile(ref)
        if matched is not None:
            matched_path = Path(matched["caminho"])
            if not self._is_authorized_profile_dir(matched_path):
                raise ValueError(
                    f"Perfil fora das pastas autorizadas bloqueado: {profile!r}"
                )
            return matched_path.resolve()

        raise FileNotFoundError(f"Perfil de caligrafia nao encontrado: {profile!r}")

    def _get_active_window(self) -> Any | None:
        """Retorna a janela pywebview ativa (injetada ou webview.windows[0])."""
        if self._window is not None:
            return self._window
        try:
            import webview
        except ImportError:
            return None
        windows = getattr(webview, "windows", None)
        if windows:
            return windows[0]
        return None

    def _open_file_dialog(
        self,
        dialog_kind: str,
        *,
        allow_multiple: bool = False,
        file_types: tuple[str, ...] = (),
        save_filename: str = "",
        directory: str = "",
    ) -> list[str] | str | None:
        """Abre dialogo nativo via pywebview somente quando houver janela ativa."""
        win = self._get_active_window()
        if win is None:
            return None
        import webview  # Importacao tardia para manter pywebview opcional

        if dialog_kind == "save":
            mode = _dialog_constant(webview, "SAVE_DIALOG", "SAVE")
        elif dialog_kind == "folder":
            mode = _dialog_constant(webview, "FOLDER_DIALOG", "FOLDER")
        else:
            mode = _dialog_constant(webview, "OPEN_DIALOG", "OPEN")

        kwargs: dict[str, Any] = {}
        if directory and Path(directory).is_dir():
            kwargs["directory"] = str(Path(directory))
        elif self._base_dir.is_dir():
            kwargs["directory"] = str(self._base_dir)
        if dialog_kind == "open":
            kwargs["allow_multiple"] = allow_multiple
        if file_types and dialog_kind != "folder":
            kwargs["file_types"] = file_types
        if save_filename and dialog_kind == "save":
            kwargs["save_filename"] = save_filename

        return win.create_file_dialog(mode, **kwargs)

    def _prefs_path(self) -> Path:
        return self._base_dir / "perfis" / "preferencias.json"

    def _load_ui_preferences(self) -> dict[str, Any]:
        prefs_file = self._prefs_path()
        if not prefs_file.is_file():
            return {}
        try:
            data = json.loads(prefs_file.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            return {}
        return data if isinstance(data, dict) else {}

    def _save_ui_preferences(self, updates: dict[str, Any]) -> dict[str, Any]:
        prefs_file = self._prefs_path()
        with get_profile_lock(prefs_file.parent):
            prefs_file.parent.mkdir(parents=True, exist_ok=True)
            prefs = self._load_ui_preferences()
            prefs.update(updates)
            atomic_write_json(prefs_file, prefs)
            return prefs

    def set_language(self, language: str) -> dict[str, Any]:
        """Persiste a preferencia de idioma da interface (pt-BR, en, es, ru ou fr)."""
        try:
            norm = _normalize_ui_language(language, strict=True)
            self._save_ui_preferences({"language": norm})
            return _ok({"language": norm})
        except Exception as exc:
            return _err(exc)

    def set_theme(self, theme: str) -> dict[str, Any]:
        """Persiste a preferencia de tema da interface (system, light ou dark)."""
        try:
            norm = _normalize_ui_theme(theme, strict=True)
            self._save_ui_preferences({"theme": norm})
            return _ok({"theme": norm})
        except Exception as exc:
            return _err(exc)

    def set_seed(self, seed: int | str | None) -> dict[str, Any]:
        """Persiste a preferencia de seed de aleatoriedade (inteiro ou None)."""
        try:
            norm = _normalize_seed(seed, strict=True)
            self._save_ui_preferences({"seed": norm})
            return _ok({"seed": norm})
        except Exception as exc:
            return _err(exc)

    def set_editor_split_ratio(self, ratio: float | int | str) -> dict[str, Any]:
        """Persiste e valida a proporcao da divisoria entre Editor e Previa."""
        try:
            norm = _normalize_editor_split_ratio(ratio, strict=True)
            self._save_ui_preferences({"editor_split_ratio": norm})
            return _ok({"editor_split_ratio": norm})
        except Exception as exc:
            return _err(exc)

    def list_templates(self, lang: str | None = None) -> dict[str, Any]:
        """Lista os 6 kits/templates estruturais com metadados localizados."""
        try:
            raw_lang = lang if lang is not None else self._load_ui_preferences().get("language")
            norm_lang = _bridge._resolve_lazy_export("normalizar_idioma_template")(raw_lang)
            items = _bridge._resolve_lazy_export("list_templates")(norm_lang)
            return _ok({"language": norm_lang, "templates": items})
        except Exception as exc:
            return _err(exc, {"templates": []})

    def get_template(
        self,
        template_id: str,
        lang: str | None = None,
    ) -> dict[str, Any]:
        """Retorna metadados e estado inicial normalizado de um template."""
        try:
            tid = str(template_id or "").strip()
            raw_lang = lang if lang is not None else self._load_ui_preferences().get("language")
            norm_lang = _bridge._resolve_lazy_export("normalizar_idioma_template")(raw_lang)
            meta = _bridge._resolve_lazy_export("get_template_metadata")(tid, norm_lang)
            raw_state = _bridge._resolve_lazy_export("get_template_state")(tid, norm_lang)
            normalized_state = _bridge._resolve_lazy_export("_normalizar_estado_projeto")(
                raw_state
            )
            return _ok(
                {
                    "language": norm_lang,
                    "template": meta,
                    "state": normalized_state,
                }
            )
        except KeyError:
            return _err(f"Template desconhecido: {template_id!r}")
        except Exception as exc:
            return _err(exc)

    def get_template_state(
        self,
        template_id: str,
        lang: str | None = None,
    ) -> dict[str, Any]:
        """Alias para get_template(template_id, lang)."""
        return self.get_template(template_id, lang)

    def get_initial_state(self) -> dict[str, Any]:
        """Retorna estado inicial do app: perfis, idioma/tema/seed padrao e metadados."""
        try:
            perfis = self._available_profiles()
            default_profile = perfis[0]["caminho"] if perfis else ""
            prefs = self._load_ui_preferences()
            language = _normalize_ui_language(prefs.get("language"), strict=False)
            theme = _normalize_ui_theme(prefs.get("theme"), strict=False)
            seed = _normalize_seed(prefs.get("seed"), strict=False)
            editor_split_ratio = _normalize_editor_split_ratio(
                prefs.get("editor_split_ratio"), strict=False
            )
            return _ok(
                {
                    "app_version": __version__,
                    "app": {
                        "name": "HandwritePy",
                        "version": __version__,
                        "schema_version": _bridge.PROJECT_SCHEMA_VERSION,
                        "base_dir": str(self._base_dir),
                    },
                    "language": language,
                    "language_configured": bool(prefs.get("language")),
                    "languages": list(SUPPORTED_UI_LANGUAGES),
                    "theme": theme,
                    "seed": seed,
                    "editor_split_ratio": editor_split_ratio,
                    "native_drop_enabled": bool(self._native_drop_enabled),
                    "profiles": perfis,
                    "default_profile": default_profile,
                    "paper_presets": [
                        {"label": k, **v} for k, v in PAPER_PRESETS.items()
                    ],
                    "pen_instruments": list(_bridge.VALID_PEN_INSTRUMENTS),
                    "paper_styles": list(_bridge.VALID_PAPER_STYLES),
                    "fold_modes": list(_bridge.VALID_FOLD_MODES),
                    "finish_modes": list(_bridge.VALID_FINISH_MODES),
                    "page_size_presets": [
                        {"id": k, **v} for k, v in _bridge.PAGE_SIZE_PRESETS.items()
                    ],
                    "builtin_region_presets": [
                        dict(p) for p in _bridge.BUILTIN_REGION_PRESETS
                    ],
                    "defaults": dict(_bridge.DEFAULT_PROJECT_STATE),
                }
            )
        except Exception as exc:
            return _err(exc)

    def pick_paper_file(self) -> dict[str, Any]:
        try:
            escolhido = self._open_file_dialog(
                "open",
                allow_multiple=False,
                file_types=("PDF ou Imagens (*.pdf;*.png;*.jpg;*.jpeg)",),
                directory=str(self._base_dir),
            )
            path = _extract_single_path(escolhido)
            return _ok({"path": path, "cancelled": path is None})
        except Exception as exc:
            return _err(exc, {"path": None})

    def pick_scan_files(self, allow_multiple: bool = True) -> dict[str, Any]:
        try:
            escolhido = self._open_file_dialog(
                "open",
                allow_multiple=bool(allow_multiple),
                file_types=(
                    "Folhas escaneadas (*.pdf;*.png;*.jpg;*.jpeg;*.bmp;*.tif;*.tiff)",
                    "Documentos PDF (*.pdf)",
                    "Imagens (*.png;*.jpg;*.jpeg;*.bmp;*.tif;*.tiff)",
                ),
                directory=str(self._base_dir),
            )
            paths = _extract_multiple_paths(escolhido)
            return _ok({"files": paths, "cancelled": len(paths) == 0})
        except Exception as exc:
            return _err(exc, {"files": []})

    def pick_folder(self, initial_dir: str | None = None) -> dict[str, Any]:
        try:
            start_dir = str(initial_dir) if initial_dir else str(self._base_dir)
            escolhido = self._open_file_dialog(
                "folder",
                directory=start_dir,
            )
            path = _extract_single_path(escolhido)
            return _ok({"path": path, "cancelled": path is None})
        except Exception as exc:
            return _err(exc, {"path": None})

    def pick_project_file(self) -> dict[str, Any]:
        try:
            escolhido = self._open_file_dialog(
                "open",
                allow_multiple=False,
                file_types=("Projeto HandwritePy (*.hwpy)", "Todos (*.*)"),
                directory=str(self._base_dir),
            )
            path = _extract_single_path(escolhido)
            return _ok({"path": path, "cancelled": path is None})
        except Exception as exc:
            return _err(exc, {"path": None})

    def pick_layout_file(self) -> dict[str, Any]:
        try:
            saida_dir = self._base_dir / "saida"
            escolhido = self._open_file_dialog(
                "open",
                allow_multiple=False,
                file_types=("Layout JSON (*.json)", "Todos (*.*)"),
                directory=str(saida_dir if saida_dir.is_dir() else self._base_dir),
            )
            path = _extract_single_path(escolhido)
            return _ok({"path": path, "cancelled": path is None})
        except Exception as exc:
            return _err(exc, {"path": None})

    def save_project_dialog(self, default_name: str = "projeto.hwpy") -> dict[str, Any]:
        try:
            nome = str(default_name or "projeto.hwpy").strip() or "projeto.hwpy"
            escolhido = self._open_file_dialog(
                "save",
                file_types=("Projeto HandwritePy (*.hwpy)",),
                save_filename=nome,
                directory=str(self._base_dir),
            )
            path = _extract_single_path(escolhido)
            if path and Path(path).suffix.lower() != ".hwpy":
                path = f"{path}.hwpy"
            return _ok({"path": path, "cancelled": path is None})
        except Exception as exc:
            return _err(exc, {"path": None})

    def save_pdf_dialog(self, default_name: str = "documento.pdf") -> dict[str, Any]:
        try:
            nome = str(default_name or "documento.pdf").strip() or "documento.pdf"
            saida_dir = self._base_dir / "saida"
            escolhido = self._open_file_dialog(
                "save",
                file_types=("Documentos PDF (*.pdf)",),
                save_filename=nome,
                directory=str(saida_dir if saida_dir.is_dir() else self._base_dir),
            )
            path = _extract_single_path(escolhido)
            if path and Path(path).suffix.lower() != ".pdf":
                path = f"{path}.pdf"
            return _ok({"path": path, "cancelled": path is None})
        except Exception as exc:
            return _err(exc, {"path": None})

    def open_profiles_folder(self) -> dict[str, Any]:
        try:
            perfis_dir = self._base_dir / "perfis"
            perfis_dir.mkdir(parents=True, exist_ok=True)
            return self.open_in_os(str(perfis_dir))
        except Exception as exc:
            return _err(exc)

    def open_in_os(self, path: str) -> dict[str, Any]:
        try:
            raw_path = reject_unc_path(path, "Caminho")
            if not raw_path:
                raise ValueError("Informe um caminho valido.")
            alvo = Path(raw_path)
            if not alvo.is_absolute():
                rel_base = self._base_dir / alvo
                if rel_base.exists():
                    alvo = rel_base
            alvo_resolved = alvo.resolve()
            if not alvo_resolved.exists():
                raise FileNotFoundError(f"Arquivo nao encontrado: {alvo}")

            if alvo_resolved.is_dir():
                perfis_dir = (self._base_dir / "perfis").resolve()
                with self._state_lock:
                    session_out_dirs = list(self._session_output_dirs)
                is_allowed_dir = (
                    alvo_resolved.is_relative_to(self._base_dir)
                    or alvo_resolved.is_relative_to(perfis_dir)
                    or any(
                        alvo_resolved == out_dir
                        or alvo_resolved.is_relative_to(out_dir)
                        for out_dir in session_out_dirs
                    )
                )
                if not is_allowed_dir:
                    raise PermissionError(
                        f"Abertura de diretorio nao autorizado bloqueada: {alvo_resolved}"
                    )
            else:
                ext_orig = alvo.suffix.lower()
                ext_resolved = alvo_resolved.suffix.lower()
                if (
                    ext_orig not in OPEN_IN_OS_SAFE_EXTS
                    or ext_resolved not in OPEN_IN_OS_SAFE_EXTS
                ):
                    raise PermissionError(
                        f"Extensao de arquivo nao permitida para abertura no SO: {ext_resolved or 'sem extensao'}"
                    )

            if hasattr(os, "startfile"):
                os.startfile(str(alvo_resolved))
            else:
                webbrowser.open(alvo_resolved.as_uri())
            return _ok({"path": str(alvo_resolved)})
        except Exception as exc:
            return _err(exc)

    def criar_atalho_desktop(self) -> dict[str, Any]:
        """Cria um atalho HandwritePy.lnk na Area de Trabalho do Windows."""
        return self._criar_atalho_desktop(desktop_dir=None)

    def _criar_atalho_desktop(
        self, desktop_dir: str | Path | None = None
    ) -> dict[str, Any]:
        """Helper interno para criacao de atalho sem interpolacao na linha PowerShell."""
        try:
            if platform.system() != "Windows":
                return _err(
                    "A criação de atalho na Área de Trabalho é suportada apenas no Windows."
                )

            if getattr(sys, "frozen", False):
                target_path = Path(sys.executable).resolve()
                arguments = ""
                working_dir = target_path.parent
                icon_location = f"{target_path},0"
            else:
                base_main = (self._base_dir / "main.py").resolve()
                repo_main = (_resolve_package_root() / "main.py").resolve()
                script_path = base_main if base_main.is_file() else repo_main
                exe_path = Path(sys.executable).resolve()
                pythonw_path = exe_path.with_name("pythonw.exe")
                target_path = pythonw_path if pythonw_path.is_file() else exe_path
                arguments = f'"{script_path}"'
                working_dir = script_path.parent
                icon_ico = self._resolve_icon_ico()
                icon_location = f"{icon_ico},0" if icon_ico else f"{target_path},0"

            if desktop_dir is not None:
                safe_desk = reject_unc_path(
                    desktop_dir, "Diretorio da Area de Trabalho"
                )
                desk_path = Path(safe_desk).resolve()
            else:
                desk_path = self._resolve_desktop_dir()
            desk_path.mkdir(parents=True, exist_ok=True)
            lnk_path = desk_path / "HandwritePy.lnk"

            ps_script = (
                "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; "
                "$WshShell = New-Object -ComObject WScript.Shell; "
                "$Shortcut = $WshShell.CreateShortcut($env:HW_LNK_PATH); "
                "$Shortcut.TargetPath = $env:HW_TARGET_PATH; "
                "$Shortcut.WorkingDirectory = $env:HW_WORKING_DIR; "
                "$Shortcut.Description = 'HandwritePy'; "
                "$Shortcut.IconLocation = $env:HW_ICON_LOCATION; "
                "if ($env:HW_ARGUMENTS) { $Shortcut.Arguments = $env:HW_ARGUMENTS }; "
                "$Shortcut.Save()"
            )
            ps_env = {
                **os.environ,
                "HW_LNK_PATH": str(lnk_path),
                "HW_TARGET_PATH": str(target_path),
                "HW_WORKING_DIR": str(working_dir),
                "HW_ICON_LOCATION": icon_location,
                "HW_ARGUMENTS": arguments,
            }

            proc = subprocess.run(
                [
                    "powershell",
                    "-NoProfile",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-Command",
                    ps_script,
                ],
                env=ps_env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=15,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if proc.returncode != 0 or not lnk_path.is_file():
                msg = (
                    proc.stderr
                    or proc.stdout
                    or f"Falha ao criar atalho (código {proc.returncode})."
                ).strip()
                return _err(msg)

            return _ok(
                {
                    "path": str(lnk_path),
                    "target": str(target_path),
                    "icon": icon_location,
                    "message": "Atalho criado com sucesso na Área de Trabalho!",
                }
            )
        except Exception as exc:
            return _err(exc)
