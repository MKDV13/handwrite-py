"""Ponte Python <-> Frontend (pywebview js_api) para o handwrite-py."""

from __future__ import annotations

import base64
import io
import json
import os
import platform
import subprocess
import sys
import tempfile
import time
import warnings
import webbrowser
from pathlib import Path
from typing import Any

from PIL import Image

from handwrite.extractor import extrair_glifos
from handwrite.profiles import (
    _is_readonly_profile,
    clone_profile,
    create_profile,
    delete_glyph_variation,
    list_glyphs,
    list_profiles,
    update_glyph_offset,
)
from handwrite.projects import (
    DEFAULT_PROJECT_STATE,
    PROJECT_SCHEMA_VERSION,
    limpar_texto_ia,
    load_project,
    save_project,
)
from handwrite.renderer import renderizar_paginas, renderizar_texto
from handwrite.sheets import gerar_folha

PREVIEW_MAX_WIDTH_PX = 1100
PREVIEW_JPEG_QUALITY = 88

SUPPORTED_UI_LANGUAGES: tuple[str, ...] = ("pt-BR", "en", "es", "ru")


def _normalize_ui_language(lang: str | None, *, strict: bool = False) -> str:
    raw = str(lang or "").strip().lower().replace("_", "-")
    if raw in ("pt", "pt-br") or raw.startswith("pt-"):
        return "pt-BR"
    if raw == "en" or raw.startswith("en-"):
        return "en"
    if raw == "es" or raw.startswith("es-"):
        return "es"
    if raw == "ru" or raw.startswith("ru-"):
        return "ru"
    if strict:
        raise ValueError(
            f"Idioma de interface nao suportado: {lang!r}. "
            "Use: pt, pt-BR, en, es ou ru."
        )
    return "pt-BR"

PAPER_PRESETS: dict[str, dict[str, Any]] = {
    "Pauta Compacta (6 mm)": {"pauta": True, "pauta_mm": 6.0},
    "Pauta Universitária (7 mm)": {"pauta": True, "pauta_mm": 7.0},
    "Pauta Almaço (8 mm)": {"pauta": True, "pauta_mm": 8.0},
    "Pauta Larga (10 mm)": {"pauta": True, "pauta_mm": 10.0},
    "Sem pauta": {"pauta": False, "pauta_mm": 8.0},
    "Folha personalizada (PDF/Img)": {"pauta": False, "pauta_mm": None},
}


def _ok(data: dict[str, Any] | None = None) -> dict[str, Any]:
    out: dict[str, Any] = {"ok": True, "error": None}
    if data:
        out.update(data)
    return out


def _err(exc: Exception | str, extra: dict[str, Any] | None = None) -> dict[str, Any]:
    out: dict[str, Any] = {"ok": False, "error": str(exc)}
    if extra:
        out.update(extra)
    return out


def _dialog_constant(webview_mod: Any, name_old: str, name_new: str) -> Any:
    file_dialog_enum = getattr(webview_mod, "FileDialog", None)
    if file_dialog_enum is not None and hasattr(file_dialog_enum, name_new):
        return getattr(file_dialog_enum, name_new)
    return getattr(webview_mod, name_old)


def _extract_single_path(result: Any) -> str | None:
    """Extrai um unico caminho retornado por create_file_dialog."""
    if result is None:
        return None
    if isinstance(result, (list, tuple)):
        return str(result[0]) if result else None
    text = str(result).strip()
    return text or None


def _extract_multiple_paths(result: Any) -> list[str]:
    """Extrai lista de caminhos retornados por create_file_dialog."""
    if result is None:
        return []
    if isinstance(result, (list, tuple)):
        return [str(p) for p in result if p]
    text = str(result).strip()
    return [text] if text else []


class HandwriteBridge:
    """API JS exposta ao frontend via pywebview.create_window(..., js_api=bridge)."""

    def __init__(
        self,
        base_dir: str | Path | None = None,
        resource_dir: str | Path | None = None,
        window: Any | None = None,
    ) -> None:
        repo_root = Path(__file__).resolve().parents[2]
        if base_dir is not None:
            self._base_dir = Path(base_dir).resolve()
        elif getattr(sys, "frozen", False):
            self._base_dir = Path(sys.executable).resolve().parent
        else:
            self._base_dir = repo_root

        if resource_dir is not None:
            self._resource_dir = Path(resource_dir).resolve()
        else:
            meipass = getattr(sys, "_MEIPASS", None)
            self._resource_dir = Path(meipass).resolve() if meipass else self._base_dir

        self._window = window

    def set_window(self, window: Any | None) -> None:
        """Associa a janela pywebview ativa para dialogos nativos de arquivo."""
        self._window = window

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

    def _resolve_profile_dir(self, profile: str | Path | None) -> Path:
        """Resolve caminho de perfil a partir de caminho, id, nome ou padrao."""
        disponiveis = self._available_profiles()
        if profile is None or str(profile).strip() == "":
            if not disponiveis:
                raise FileNotFoundError(
                    "Nenhum perfil de caligrafia disponivel."
                )
            return Path(disponiveis[0]["caminho"])

        ref = str(profile).strip()
        cand = Path(ref)
        if cand.is_dir() and (cand / "metadados.json").is_file():
            return cand.resolve()

        if not cand.is_absolute():
            rel_base = self._base_dir / cand
            if rel_base.is_dir() and (rel_base / "metadados.json").is_file():
                return rel_base.resolve()
            rel_perfis = self._base_dir / "perfis" / cand
            if rel_perfis.is_dir() and (rel_perfis / "metadados.json").is_file():
                return rel_perfis.resolve()

        ref_cf = ref.casefold()
        for item in disponiveis:
            if item["id"].casefold() == ref_cf or item["nome"].casefold() == ref_cf:
                return Path(item["caminho"])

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

    def _parse_render_payload(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Normaliza payload de renderizacao vindo do frontend."""
        if not isinstance(payload, dict):
            raise ValueError("Payload de renderizacao deve ser um dicionario.")

        glifos_dir = self._resolve_profile_dir(
            payload.get("profile") or payload.get("glifos_dir")
        )
        cor_padrao = str(
            payload.get("cor_padrao") or payload.get("cor") or DEFAULT_PROJECT_STATE["cor_padrao"]
        ).strip()

        raw_segments = payload.get("segments")
        if raw_segments is None:
            raw_segments = payload.get("segmentos")

        segmentos: list[tuple[str, str]] | None = None
        texto = ""
        if raw_segments is not None:
            segmentos = []
            for item in raw_segments:
                if isinstance(item, (list, tuple)) and len(item) >= 2:
                    segmentos.append((str(item[0]), str(item[1] or cor_padrao)))
                elif isinstance(item, dict):
                    segmentos.append(
                        (str(item.get("text", "")), str(item.get("color") or cor_padrao))
                    )
                else:
                    raise ValueError("Segmento invalido no payload.")
        else:
            texto = str(payload.get("texto", ""))

        papel_preset = payload.get("papel_preset")
        preset_cfg = PAPER_PRESETS.get(str(papel_preset)) if papel_preset else None

        if "fundo_personalizado" in payload and payload["fundo_personalizado"]:
            fundo_personalizado: str | Path | None = str(payload["fundo_personalizado"])
            pauta = False
            pauta_mm: float | None = None
        else:
            fundo_personalizado = None
            if "pauta" in payload:
                pauta = bool(payload["pauta"])
            elif preset_cfg is not None:
                pauta = bool(preset_cfg["pauta"])
            else:
                pauta = bool(DEFAULT_PROJECT_STATE["pauta"])

            if "pauta_mm" in payload:
                raw_pmm = payload["pauta_mm"]
                pauta_mm = float(raw_pmm) if raw_pmm is not None else None
            elif preset_cfg is not None:
                pauta_mm = preset_cfg["pauta_mm"]
            else:
                pauta_mm = float(DEFAULT_PROJECT_STATE["pauta_mm"])

        seed_raw = payload.get("seed")
        seed = int(seed_raw) if seed_raw is not None and str(seed_raw).strip() != "" else None

        max_pag_raw = payload.get("max_paginas")
        max_paginas = int(max_pag_raw) if max_pag_raw is not None else None

        return {
            "texto": texto,
            "segmentos": segmentos,
            "glifos_dir": glifos_dir,
            "pauta": pauta,
            "cor": cor_padrao,
            "escala": float(payload.get("escala", DEFAULT_PROJECT_STATE["escala"])),
            "espacamento": float(
                payload.get("espacamento", DEFAULT_PROJECT_STATE["espacamento"])
            ),
            "seed": seed,
            "max_paginas": max_paginas,
            "latex": bool(payload.get("latex", DEFAULT_PROJECT_STATE["latex"])),
            "ritmo_humano": bool(
                payload.get("ritmo_humano", DEFAULT_PROJECT_STATE["ritmo_humano"])
            ),
            "modo_escaneado": bool(
                payload.get("modo_escaneado", DEFAULT_PROJECT_STATE["modo_escaneado"])
            ),
            "centralizar_equacoes": bool(
                payload.get(
                    "centralizar_equacoes",
                    DEFAULT_PROJECT_STATE["centralizar_equacoes"],
                )
            ),
            "pauta_mm": pauta_mm,
            "fundo_personalizado": fundo_personalizado,
            "pular_primeira_linha": bool(
                payload.get(
                    "pular_primeira_linha",
                    DEFAULT_PROJECT_STATE["pular_primeira_linha"],
                )
            ),
        }

    # ------------------------------------------------------------------
    # Preferencias de interface e estado inicial
    # ------------------------------------------------------------------
    def _prefs_path(self) -> Path:
        return self._base_dir / "perfis" / "preferencias.json"

    def _load_ui_preferences(self) -> dict[str, Any]:
        prefs_file = self._prefs_path()
        if not prefs_file.is_file():
            return {}
        try:
            data = json.loads(prefs_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}
        return data if isinstance(data, dict) else {}

    def _save_ui_preferences(self, updates: dict[str, Any]) -> dict[str, Any]:
        prefs_file = self._prefs_path()
        prefs_file.parent.mkdir(parents=True, exist_ok=True)
        prefs = self._load_ui_preferences()
        prefs.update(updates)
        prefs_file.write_text(
            json.dumps(prefs, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return prefs

    def set_language(self, language: str) -> dict[str, Any]:
        """Persiste a preferencia de idioma da interface (pt-BR, en, es ou ru)."""
        try:
            norm = _normalize_ui_language(language, strict=True)
            self._save_ui_preferences({"language": norm})
            return _ok({"language": norm})
        except Exception as exc:
            return _err(exc)

    def get_initial_state(self) -> dict[str, Any]:
        """Retorna estado inicial do app: perfis, idioma/tema padrao e metadados."""
        try:
            perfis = self._available_profiles()
            default_profile = perfis[0]["caminho"] if perfis else ""
            prefs = self._load_ui_preferences()
            language = _normalize_ui_language(prefs.get("language"), strict=False)
            return _ok(
                {
                    "app": {
                        "name": "HandwritePy",
                        "schema_version": PROJECT_SCHEMA_VERSION,
                        "base_dir": str(self._base_dir),
                    },
                    "language": language,
                    "languages": list(SUPPORTED_UI_LANGUAGES),
                    "theme": "system",
                    "profiles": perfis,
                    "default_profile": default_profile,
                    "paper_presets": [
                        {"label": k, **v} for k, v in PAPER_PRESETS.items()
                    ],
                    "defaults": dict(DEFAULT_PROJECT_STATE),
                }
            )
        except Exception as exc:
            return _err(exc)

    def render_preview(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Renderiza paginas e retorna JPEGs (<= 1100px largura) em data URL."""
        t0 = time.perf_counter()
        try:
            params = self._parse_render_payload(payload)
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", UserWarning)
                paginas, ausentes = renderizar_paginas(**params)

            pages_urls: list[str] = []
            for pagina in paginas:
                rgb = pagina.convert("RGB")
                if rgb.width > PREVIEW_MAX_WIDTH_PX:
                    ratio = PREVIEW_MAX_WIDTH_PX / float(rgb.width)
                    new_h = max(1, int(round(rgb.height * ratio)))
                    rgb = rgb.resize(
                        (PREVIEW_MAX_WIDTH_PX, new_h),
                        resample=Image.Resampling.LANCZOS,
                    )
                buf = io.BytesIO()
                rgb.save(
                    buf,
                    format="JPEG",
                    quality=PREVIEW_JPEG_QUALITY,
                    optimize=True,
                )
                b64 = base64.b64encode(buf.getvalue()).decode("ascii")
                pages_urls.append(f"data:image/jpeg;base64,{b64}")

            elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            return _ok(
                {
                    "pages": pages_urls,
                    "num_pages": len(pages_urls),
                    "ausentes": list(ausentes),
                    "elapsed_ms": elapsed_ms,
                }
            )
        except Exception as exc:
            elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            return _err(
                exc,
                {
                    "pages": [],
                    "num_pages": 0,
                    "ausentes": [],
                    "elapsed_ms": elapsed_ms,
                },
            )

    def export_pdf(
        self,
        payload: dict[str, Any],
        output_path: str | None = None,
    ) -> dict[str, Any]:
        """Exporta PDF 300 DPI via renderizar_texto (com dialogo nativo opcional)."""
        try:
            destino_str = output_path or (
                payload.get("output_path") if isinstance(payload, dict) else None
            )
            if not destino_str:
                if self._get_active_window() is not None:
                    escolhido = self._open_file_dialog(
                        "save",
                        file_types=("Documentos PDF (*.pdf)",),
                        save_filename="documento.pdf",
                        directory=str(self._base_dir / "saida"),
                    )
                    destino_str = _extract_single_path(escolhido)
                    if not destino_str:
                        return {
                            "ok": False,
                            "cancelled": True,
                            "error": None,
                            "pdf": None,
                            "pngs": [],
                            "num_pages": 0,
                            "ausentes": [],
                        }
                else:
                    raise ValueError("Informe output_path para exportar o PDF.")

            params = self._parse_render_payload(payload)
            params.pop("max_paginas", None)
            texto_arg = params.pop("texto")
            segmentos_arg = params.pop("segmentos")
            if segmentos_arg is None:
                segmentos_arg = [(texto_arg, params["cor"])]

            with warnings.catch_warnings():
                warnings.simplefilter("ignore", UserWarning)
                res = renderizar_texto(
                    texto_path=None,
                    saida_path=Path(destino_str),
                    segmentos=segmentos_arg,
                    **params,
                )

            return _ok(
                {
                    "pdf": str(res["pdf"]),
                    "pngs": list(res["pngs"]),
                    "num_pages": int(res["num_paginas"]),
                    "ausentes": list(res["caracteres_ausentes"]),
                }
            )
        except Exception as exc:
            return _err(
                exc,
                {
                    "pdf": None,
                    "pngs": [],
                    "num_pages": 0,
                    "ausentes": [],
                },
            )

    # ------------------------------------------------------------------
    # Perfis e inspetor de glifos
    # ------------------------------------------------------------------
    def list_profiles(self) -> dict[str, Any]:
        try:
            return _ok({"profiles": self._available_profiles()})
        except Exception as exc:
            return _err(exc, {"profiles": []})

    def create_profile(
        self,
        nome: str,
        clone_from: str | None = None,
    ) -> dict[str, Any]:
        try:
            if clone_from:
                src_dir = self._resolve_profile_dir(clone_from)
                perfil = clone_profile(src_dir, self._base_dir, nome)
            else:
                perfil = create_profile(self._base_dir, nome)
            return _ok({"profile": perfil})
        except Exception as exc:
            return _err(exc, {"profile": None})

    def list_glyphs(self, profile: str) -> dict[str, Any]:
        try:
            pdir = self._resolve_profile_dir(profile)
            return _ok(list_glyphs(pdir))
        except Exception as exc:
            return _err(exc)

    def update_glyph_offset(
        self,
        profile: str,
        char: str,
        index: int,
        delta_px: float,
    ) -> dict[str, Any]:
        try:
            pdir = self._resolve_profile_dir(profile)
            updated = update_glyph_offset(pdir, char, int(index), float(delta_px))
            return _ok({"variation": updated})
        except Exception as exc:
            return _err(exc)

    def delete_glyph_variation(
        self,
        profile: str,
        char: str,
        index: int,
    ) -> dict[str, Any]:
        try:
            pdir = self._resolve_profile_dir(profile)
            res = delete_glyph_variation(pdir, char, int(index))
            return _ok(res)
        except Exception as exc:
            return _err(exc)

    # ------------------------------------------------------------------
    # Texto de IA e projetos .hwpy
    # ------------------------------------------------------------------
    def clean_ai_text(
        self,
        texto: str,
        preservar_latex: bool = False,
        idioma: str = "pt",
    ) -> dict[str, Any]:
        try:
            limpo = limpar_texto_ia(
                str(texto),
                preservar_latex=bool(preservar_latex),
                idioma=str(idioma or "pt"),
            )
            return _ok({"texto": limpo, "changed": limpo != str(texto)})
        except Exception as exc:
            return _err(exc)

    def save_project(
        self,
        state: dict[str, Any],
        path: str | None = None,
    ) -> dict[str, Any]:
        try:
            destino_str = path
            if not destino_str:
                if self._get_active_window() is not None:
                    escolhido = self._open_file_dialog(
                        "save",
                        file_types=("Projeto HandwritePy (*.hwpy)",),
                        save_filename="projeto.hwpy",
                        directory=str(self._base_dir),
                    )
                    destino_str = _extract_single_path(escolhido)
                    if not destino_str:
                        return {"ok": False, "cancelled": True, "error": None, "path": None}
                else:
                    raise ValueError("Informe o caminho para salvar o projeto .hwpy.")

            saved_path = save_project(destino_str, state)
            return _ok({"path": str(saved_path)})
        except Exception as exc:
            return _err(exc, {"path": None})

    def load_project(self, path: str | None = None) -> dict[str, Any]:
        try:
            origem_str = path
            if not origem_str:
                if self._get_active_window() is not None:
                    escolhido = self._open_file_dialog(
                        "open",
                        allow_multiple=False,
                        file_types=("Projeto HandwritePy (*.hwpy)", "Todos (*.*)"),
                        directory=str(self._base_dir),
                    )
                    origem_str = _extract_single_path(escolhido)
                    if not origem_str:
                        return {"ok": False, "cancelled": True, "error": None, "state": None}
                else:
                    raise ValueError("Informe o caminho do projeto .hwpy.")

            state = load_project(origem_str)
            return _ok({"path": str(Path(origem_str)), "state": state})
        except Exception as exc:
            return _err(exc, {"state": None})

    # ------------------------------------------------------------------
    # Folha-guia, extracao e dialogos de sistema
    # ------------------------------------------------------------------
    def generate_guide(
        self,
        tipo: str = "texto",
        variacoes: int = 3,
        output_dir: str | None = None,
    ) -> dict[str, Any]:
        try:
            saida_dir = Path(output_dir) if output_dir else (self._base_dir / "saida")
            tipo_norm = str(tipo or "texto").strip().lower()
            if tipo_norm in ("pt-br", "pt_br"):
                tipo_norm = "pt"

            if tipo_norm in ("matematica", "math"):
                pdf_nome, layout_nome = "folha_guia_matematica.pdf", "layout_matematica.json"
            elif tipo_norm in ("pt", "en", "es", "ru", "all"):
                pdf_nome, layout_nome = f"folha_guia_{tipo_norm}.pdf", f"layout_{tipo_norm}.json"
            else:
                pdf_nome, layout_nome = "folha_guia_texto.pdf", "layout_texto.json"

            pdf_path = saida_dir / pdf_nome
            layout_path = saida_dir / layout_nome
            layout = gerar_folha(
                pdf_path=pdf_path,
                layout_path=layout_path,
                variacoes=int(variacoes),
                tipo=tipo,
            )
            return _ok(
                {
                    "pdf_path": str(pdf_path),
                    "layout_path": str(layout_path),
                    "num_pages": int(layout["num_pages"]),
                    "num_cells": len(layout["cells"]),
                    "tipo": layout["tipo"],
                }
            )
        except Exception as exc:
            return _err(exc)

    def import_scan(
        self,
        files: list[str] | str,
        layout_path: str,
        profile: str,
        acumular: bool = True,
    ) -> dict[str, Any]:
        try:
            pdir = self._resolve_profile_dir(profile)
            meta_antes: dict[str, Any] = {}
            meta_file = pdir / "metadados.json"
            if meta_file.is_file():
                meta_antes = json.loads(meta_file.read_text(encoding="utf-8"))
            if _is_readonly_profile(pdir, meta_antes):
                raise PermissionError("Perfil somente-leitura nao aceita importacao.")

            origens = [Path(files)] if isinstance(files, str) else [Path(f) for f in files]
            if not origens:
                raise ValueError("Nenhum arquivo selecionado para importacao.")

            layout_file = Path(layout_path)
            if not layout_file.is_file():
                raise FileNotFoundError(f"layout.json nao encontrado: {layout_file}")

            if len(origens) == 1 and origens[0].suffix.lower() == ".pdf":
                import pymupdf

                pdf_src = origens[0]
                if not pdf_src.is_file():
                    raise FileNotFoundError(f"PDF nao encontrado: {pdf_src}")
                with tempfile.TemporaryDirectory(prefix="handwrite_scan_") as tmp_dir:
                    tmp_path = Path(tmp_dir)
                    pngs: list[Path] = []
                    with pymupdf.open(str(pdf_src)) as doc:
                        for idx, page in enumerate(doc):
                            img_out = tmp_path / f"pagina_{idx + 1:03d}.png"
                            pix = page.get_pixmap(dpi=300)
                            pix.save(str(img_out))
                            pngs.append(img_out)
                    metadados = extrair_glifos(
                        imagens=pngs,
                        layout_path=layout_file,
                        saida_dir=pdir,
                        acumular=bool(acumular),
                    )
            else:
                metadados = extrair_glifos(
                    imagens=origens,
                    layout_path=layout_file,
                    saida_dir=pdir,
                    acumular=bool(acumular),
                )

            # Preserva nome amigavel do perfil apos extrair_glifos sobrescrever metadados.json
            nome_perfil = meta_antes.get("nome")
            if nome_perfil:
                metadados["nome"] = nome_perfil
                meta_file.write_text(
                    json.dumps(metadados, ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )

            glifos_dict = metadados.get("glifos", {})
            return _ok(
                {
                    "profile_dir": str(pdir),
                    "caracteres_unicos": len(glifos_dict),
                    "total_variacoes": sum(len(v) for v in glifos_dict.values()),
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
            if path and Path(path).suffix == "":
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
            if path and Path(path).suffix == "":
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
            alvo = Path(path)
            if not alvo.exists():
                raise FileNotFoundError(f"Arquivo nao encontrado: {alvo}")
            if hasattr(os, "startfile"):
                os.startfile(str(alvo))
            else:
                webbrowser.open(alvo.resolve().as_uri())
            return _ok({"path": str(alvo)})
        except Exception as exc:
            return _err(exc)

    def _resolve_desktop_dir(self) -> Path:
        userprofile = os.environ.get("USERPROFILE")
        base_home = Path(userprofile) if userprofile else Path.home()
        cand_desktop = base_home / "Desktop"
        if cand_desktop.is_dir():
            return cand_desktop.resolve()
        cand_onedrive = base_home / "OneDrive" / "Desktop"
        if cand_onedrive.is_dir():
            return cand_onedrive.resolve()
        try:
            proc = subprocess.run(
                [
                    "powershell",
                    "-NoProfile",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-Command",
                    "[Environment]::GetFolderPath('Desktop')",
                ],
                capture_output=True,
                text=True,
                timeout=10,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            detected = proc.stdout.strip()
            if proc.returncode == 0 and detected:
                return Path(detected).resolve()
        except Exception:
            pass
        return cand_desktop.resolve()

    def criar_atalho_desktop(
        self, desktop_dir: str | Path | None = None
    ) -> dict[str, Any]:
        """Cria um atalho HandwritePy.lnk na Area de Trabalho do Windows."""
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
                repo_main = (Path(__file__).resolve().parents[2] / "main.py").resolve()
                script_path = base_main if base_main.is_file() else repo_main
                exe_path = Path(sys.executable).resolve()
                pythonw_path = exe_path.with_name("pythonw.exe")
                target_path = pythonw_path if pythonw_path.is_file() else exe_path
                arguments = f'"{script_path}"'
                working_dir = script_path.parent
                icon_ico = self._resolve_icon_ico()
                icon_location = f"{icon_ico},0" if icon_ico else f"{target_path},0"

            if desktop_dir is not None:
                desk_path = Path(desktop_dir).resolve()
            else:
                desk_path = self._resolve_desktop_dir()
            desk_path.mkdir(parents=True, exist_ok=True)
            lnk_path = desk_path / "HandwritePy.lnk"

            def _ps_quote(value: str) -> str:
                return value.replace("'", "''")

            lines = [
                "$WshShell = New-Object -ComObject WScript.Shell",
                f"$Shortcut = $WshShell.CreateShortcut('{_ps_quote(str(lnk_path))}')",
                f"$Shortcut.TargetPath = '{_ps_quote(str(target_path))}'",
                f"$Shortcut.WorkingDirectory = '{_ps_quote(str(working_dir))}'",
                "$Shortcut.Description = 'HandwritePy'",
                f"$Shortcut.IconLocation = '{_ps_quote(icon_location)}'",
            ]
            if arguments:
                lines.append(f"$Shortcut.Arguments = '{_ps_quote(arguments)}'")
            lines.append("$Shortcut.Save()")
            ps_script = "; ".join(lines)

            proc = subprocess.run(
                [
                    "powershell",
                    "-NoProfile",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-Command",
                    ps_script,
                ],
                capture_output=True,
                text=True,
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
