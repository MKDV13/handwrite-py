"""Coesao de responsabilidades extraidas de ``bridge.py``."""

from __future__ import annotations

import logging
import threading

from handwrite.bridge import (
    Any,
    GITHUB_RELEASES_API_URL,
    GITHUB_RELEASES_WEB_URL,
    ITCH_LATEST_URL,
    STORE_PAGE_URL,
    UPDATE_CHECK_MAX_BYTES,
    UPDATE_CHECK_TIMEOUT_S,
    _RestrictedStoreRedirectHandler,
    _RestrictedUpdateRedirectHandler,
    __version__,
    _err,
    _is_allowed_store_url,
    _is_allowed_release_url,
    _ok,
    is_newer_version,
    json,
    urllib,
    webbrowser,
)

logger = logging.getLogger(__name__)


class BridgeUpdatesMixin:
    def _store_last_release_metadata(
        self,
        data: dict[str, Any],
        *,
        tag_name: str,
        latest_version: str,
        release_url: str,
    ) -> dict[str, Any]:
        import handwrite.bridge as _bridge

        assets = _bridge.extract_release_assets(data)
        meta: dict[str, Any] = {
            "tag": assets["tag"],
            "tag_name": tag_name,
            "latest_version": latest_version,
            "release_url": release_url,
            "asset_name": assets["asset_name"],
            "asset_url": assets["asset_url"],
            "asset_size": assets["asset_size"],
            "checksums_name": assets["checksums_name"],
            "checksums_url": assets["checksums_url"],
        }
        with self._state_lock:
            self._last_update_release = meta
        return dict(meta)

    def _fetch_latest_release_metadata(self) -> dict[str, Any]:
        import handwrite.bridge as _bridge

        current_version = __version__
        req = urllib.request.Request(
            GITHUB_RELEASES_API_URL,
            headers={
                "User-Agent": f"HandwritePy/{current_version}",
                "Accept": "application/vnd.github+json",
            },
        )
        opener = urllib.request.build_opener(_RestrictedUpdateRedirectHandler())
        with opener.open(req, timeout=UPDATE_CHECK_TIMEOUT_S) as resp:
            raw_bytes = resp.read(UPDATE_CHECK_MAX_BYTES + 1)
        if len(raw_bytes) > UPDATE_CHECK_MAX_BYTES:
            raise _bridge.UpdateDownloadError(
                "release_lookup_failed",
                "Resposta da API do GitHub excede o limite de tamanho.",
            )
        raw_body = raw_bytes.decode("utf-8", errors="replace")
        data = json.loads(raw_body)
        if not isinstance(data, dict):
            raise _bridge.UpdateDownloadError(
                "release_lookup_failed",
                "Resposta invalida da API do GitHub.",
            )
        tag_name = str(data.get("tag_name") or "").strip()
        if not tag_name:
            raise _bridge.UpdateDownloadError(
                "release_lookup_failed",
                "Release mais recente nao possui tag valida.",
            )
        latest_version = tag_name.lstrip("vV").strip() or tag_name
        html_url = str(data.get("html_url") or "").strip()
        release_url = (
            html_url
            if _is_allowed_release_url(html_url)
            else GITHUB_RELEASES_WEB_URL
        )
        return self._store_last_release_metadata(
            data,
            tag_name=tag_name,
            latest_version=latest_version,
            release_url=release_url,
        )

    def _get_update_download_manager(self):
        import handwrite.bridge as _bridge

        with self._state_lock:
            manager = self._update_download_manager
            if manager is None:
                manager = _bridge.UpdateDownloadManager(base_dir=self._base_dir)
                self._update_download_manager = manager
            return manager

    def _format_download_response(self, status: dict[str, Any]) -> dict[str, Any]:
        return _ok(
            {
                "download": dict(status),
                "status": status["status"],
                "active": status["active"],
                "tag": status["tag"],
                "version": status["version"],
                "bytes_downloaded": status["bytes_downloaded"],
                "total_bytes": status["total_bytes"],
                "percent": status["percent"],
                "staged_path": status["staged_path"],
                "sha256": status["sha256"],
                "download_error": status["error"],
                "error_code": status["error_code"],
                "cancelled": status["cancelled"],
            }
        )

    def check_for_updates(self, manual: bool = False) -> dict[str, Any]:
        """Consulta a ultima Release no GitHub sem bloquear nem lancar excecoes."""
        import handwrite.bridge as _bridge

        current_version = __version__
        channel = _bridge.get_channel()
        if channel == "itch":
            try:
                req = urllib.request.Request(
                    ITCH_LATEST_URL,
                    headers={"User-Agent": f"HandwritePy/{current_version}"},
                )
                opener = urllib.request.build_opener(_RestrictedStoreRedirectHandler())
                with opener.open(req, timeout=UPDATE_CHECK_TIMEOUT_S) as resp:
                    raw_bytes = resp.read(UPDATE_CHECK_MAX_BYTES + 1)
                if len(raw_bytes) > UPDATE_CHECK_MAX_BYTES:
                    raise ValueError("Resposta da API do itch.io excede o limite de tamanho.")
                data = json.loads(raw_bytes.decode("utf-8", errors="replace"))
                if not isinstance(data, dict) or not isinstance(data.get("latest"), str):
                    raise ValueError("Resposta invalida da API do itch.io.")
                latest_version = data["latest"].strip()
                if not latest_version:
                    raise ValueError("Resposta invalida da API do itch.io.")
                return {
                    "ok": True,
                    "has_update": is_newer_version(latest_version, current_version),
                    "current_version": current_version,
                    "latest_version": latest_version.lstrip("vV").strip() or latest_version,
                    "release_url": STORE_PAGE_URL,
                    "error": None,
                    "channel": "itch",
                }
            except urllib.error.HTTPError as exc:
                logger.warning("Falha HTTP ao verificar atualizações no itch.io: %s", exc)
                err_msg = f"HTTP {exc.code}"
            except urllib.error.URLError as exc:
                logger.warning("Falha de rede ao verificar atualizações no itch.io: %s", exc)
                err_msg = str(exc.reason or exc)
            except Exception as exc:
                logger.warning("Falha ao verificar atualizações no itch.io: %s", exc)
                err_msg = str(exc)
            return {
                "ok": False,
                "has_update": False,
                "current_version": current_version,
                "latest_version": None,
                "release_url": STORE_PAGE_URL,
                "error": err_msg if manual else None,
                "channel": "itch",
            }

        try:
            req = urllib.request.Request(
                GITHUB_RELEASES_API_URL,
                headers={
                    "User-Agent": f"HandwritePy/{current_version}",
                    "Accept": "application/vnd.github+json",
                },
            )
            opener = urllib.request.build_opener(_RestrictedUpdateRedirectHandler())
            with opener.open(req, timeout=UPDATE_CHECK_TIMEOUT_S) as resp:
                raw_bytes = resp.read(UPDATE_CHECK_MAX_BYTES + 1)
            if len(raw_bytes) > UPDATE_CHECK_MAX_BYTES:
                raise ValueError(
                    "Resposta da API do GitHub excede o limite de tamanho."
                )
            raw_body = raw_bytes.decode("utf-8", errors="replace")

            data = json.loads(raw_body)
            if not isinstance(data, dict):
                raise ValueError("Resposta invalida da API do GitHub.")

            tag_name = str(data.get("tag_name") or "").strip()
            if not tag_name:
                return {
                    "ok": True,
                    "has_update": False,
                    "current_version": current_version,
                    "latest_version": None,
                    "release_url": GITHUB_RELEASES_WEB_URL,
                    "error": None,
                    "channel": channel,
                }

            latest_version = tag_name.lstrip("vV").strip() or tag_name
            html_url = str(data.get("html_url") or "").strip()
            release_url = (
                html_url
                if _is_allowed_release_url(html_url)
                else GITHUB_RELEASES_WEB_URL
            )
            self._store_last_release_metadata(
                data,
                tag_name=tag_name,
                latest_version=latest_version,
                release_url=release_url,
            )
            has_update = is_newer_version(tag_name, current_version)
            return {
                "ok": True,
                "has_update": has_update,
                "current_version": current_version,
                "latest_version": latest_version,
                "release_url": release_url,
                "error": None,
                "channel": channel,
            }
        except urllib.error.HTTPError as exc:
            logger.warning("Falha HTTP ao verificar atualizações: %s", exc)
            err_msg = f"HTTP {exc.code}"
        except urllib.error.URLError as exc:
            logger.warning("Falha de rede ao verificar atualizações: %s", exc)
            err_msg = str(exc.reason or exc)
        except Exception as exc:
            logger.exception("Falha inesperada ao verificar atualizações")
            err_msg = str(exc)

        return {
            "ok": False,
            "has_update": False,
            "current_version": current_version,
            "latest_version": None,
            "release_url": GITHUB_RELEASES_WEB_URL,
            "error": err_msg if manual else None,
            "channel": channel,
        }

    def get_update_capabilities(self) -> dict[str, Any]:
        """Inspeciona a elegibilidade de auto-atualizacao sem realizar chamadas de rede."""
        try:
            import handwrite.bridge as _bridge

            return _ok(_bridge.get_update_capabilities(base_dir=self._base_dir))
        except Exception as exc:
            logger.exception("Falha ao consultar capacidades de atualização")
            return _err(exc)

    def open_release_page(self, url: str | None = None) -> dict[str, Any]:
        """Valida e abre a pagina da Release no navegador padrao."""
        try:
            import handwrite.bridge as _bridge

            if _bridge.get_channel() == "itch":
                target_url = str(url or "").strip() or STORE_PAGE_URL
                is_allowed = _is_allowed_store_url(target_url)
            else:
                target_url = str(url or "").strip() or GITHUB_RELEASES_WEB_URL
                is_allowed = _is_allowed_release_url(target_url)
            if not is_allowed:
                return _err(f"URL de release nao permitida: {target_url}")
            webbrowser.open(target_url)
            return _ok({"url": target_url})
        except Exception as exc:
            logger.exception("Falha ao abrir a página de release")
            return _err(exc)

    def start_update_download(
        self,
        tag: str | None = None,
        asset_url: str | None = None,
        checksums_url: str | None = None,
        expected_size: int | None = None,
    ) -> dict[str, Any]:
        """Inicia download em background para staging com verificacao SHA-256 e PE."""
        import handwrite.bridge as _bridge

        try:
            if _bridge.get_channel() in ("itch", "source"):
                return _err(
                    "Auto-atualizacao nao suportada neste canal.",
                    {"error_code": "not_capable", "reason": "store_channel"},
                )
            caps = _bridge.get_update_capabilities(base_dir=self._base_dir)
            if not caps.get("can_self_update"):
                return _err(
                    "Auto-atualizacao nao suportada neste ambiente.",
                    {
                        "error_code": "not_capable",
                        "reason": caps.get("reason"),
                        "capabilities": caps,
                    },
                )

            req_tag = str(tag).strip() if tag is not None and str(tag).strip() else None
            req_asset_url = (
                str(asset_url).strip()
                if asset_url is not None and str(asset_url).strip()
                else None
            )
            req_checksums_url = (
                str(checksums_url).strip()
                if checksums_url is not None and str(checksums_url).strip()
                else None
            )
            req_size = expected_size
            version: str | None = (
                req_tag.lstrip("vV").strip() if req_tag is not None else None
            )

            resolve_release = None
            if not req_asset_url:
                with self._state_lock:
                    cached = (
                        dict(self._last_update_release)
                        if self._last_update_release is not None
                        else None
                    )
                cache_matches = False
                if cached is not None:
                    if req_tag is None:
                        cache_matches = True
                    else:
                        cached_tag = str(cached.get("tag") or "")
                        cached_tag_name = str(cached.get("tag_name") or "")
                        cached_ver = str(cached.get("latest_version") or "")
                        norm_req = req_tag.lstrip("vV").strip()
                        cache_matches = req_tag in (
                            cached_tag,
                            cached_tag_name,
                            cached_ver,
                        ) or (bool(norm_req) and norm_req == cached_ver)
                if cache_matches and cached and cached.get("asset_url") and cached.get("checksums_url"):
                    req_tag = req_tag or cached.get("tag")
                    req_asset_url = cached.get("asset_url")
                    req_checksums_url = req_checksums_url or cached.get("checksums_url")
                    if req_size is None:
                        req_size = cached.get("asset_size")
                    version = cached.get("latest_version") or version
                else:
                    resolve_release = self._fetch_latest_release_metadata

            manager = self._get_update_download_manager()
            status = manager.start(
                tag=req_tag,
                version=version,
                asset_url=req_asset_url,
                checksums_url=req_checksums_url,
                expected_size=req_size,
                resolve_release=resolve_release,
                user_agent=f"HandwritePy/{__version__}",
            )
            return self._format_download_response(status)
        except _bridge.UpdateDownloadError as exc:
            logger.warning("Falha ao iniciar download de atualização: %s", exc)
            manager = self._get_update_download_manager()
            return _err(
                exc.message,
                {"error_code": exc.code, "download": manager.get_status()},
            )
        except Exception as exc:
            logger.exception("Falha inesperada ao iniciar download de atualização")
            return _err(exc)

    def get_update_download_status(self) -> dict[str, Any]:
        """Retorna o estado atual do worker de download sem chamadas de rede."""
        try:
            manager = self._get_update_download_manager()
            return self._format_download_response(manager.get_status())
        except Exception as exc:
            logger.exception("Falha ao consultar status do download de atualização")
            return _err(exc)

    def cancel_update_download(self) -> dict[str, Any]:
        """Solicita cancelamento cooperativo do download em andamento."""
        try:
            manager = self._get_update_download_manager()
            return self._format_download_response(manager.cancel())
        except Exception as exc:
            logger.exception("Falha ao cancelar download de atualização")
            return _err(exc)

    def _shutdown_window_for_update(self) -> None:
        """Limpa temporarios de drop e solicita destruicao graciosa da janela."""
        try:
            self._cleanup_dropped_temp_files()
        except Exception:
            logger.debug("Falha ao limpar arquivos temporários de drop", exc_info=True)
        win = self._get_active_window()
        if win is None:
            return
        destroy = getattr(win, "destroy", None)
        if callable(destroy):
            try:
                destroy()
            except Exception:
                logger.debug("Falha ao destruir a janela durante atualização", exc_info=True)

    def _schedule_window_shutdown(self, delay_s: float = 0.15) -> None:
        """Agenda destruicao graciosa da janela para permitir retorno da chamada JS."""
        with self._state_lock:
            prev_timer = self._shutdown_timer
            self._shutdown_timer = None
        if prev_timer is not None:
            prev_timer.cancel()

        eff_delay = max(0.0, float(delay_s))
        if eff_delay <= 0.0:
            self._shutdown_window_for_update()
            return

        timer = threading.Timer(eff_delay, self._shutdown_window_for_update)
        timer.daemon = True
        with self._state_lock:
            self._shutdown_timer = timer
        timer.start()

    def _cleanup_for_exit(self) -> None:
        """Encerra timers, download ativo e temporarios de drop ao finalizar o app."""
        with self._state_lock:
            timer = self._shutdown_timer
            self._shutdown_timer = None
            manager = self._update_download_manager
        if timer is not None:
            try:
                timer.cancel()
            except Exception:
                logger.debug("Falha ao cancelar timer de encerramento", exc_info=True)
        if manager is not None:
            try:
                if manager.is_active():
                    manager.cancel()
                    manager.wait(timeout=1.0)
            except Exception:
                logger.debug("Falha ao cancelar download durante encerramento", exc_info=True)
        try:
            self._cleanup_dropped_temp_files()
        except Exception:
            logger.debug("Falha ao limpar arquivos temporários ao encerrar", exc_info=True)

    def apply_staged_update(
        self,
        tag: str | None = None,
        *,
        close_delay_s: float = 0.15,
    ) -> dict[str, Any]:
        """Dispara helper externo de swap/rollback/relaunch e encerra a janela graciosamente."""
        import handwrite.bridge as _bridge

        apply_reserved = False
        try:
            if _bridge.get_channel() in ("itch", "source"):
                return _err(
                    "Auto-atualizacao nao suportada neste canal.",
                    {"error_code": "not_capable", "reason": "store_channel"},
                )
            caps = _bridge.get_update_capabilities(base_dir=self._base_dir)
            if not caps.get("can_self_update"):
                with self._state_lock:
                    cached_url = (
                        self._last_update_release.get("release_url")
                        if self._last_update_release is not None
                        else None
                    )
                release_url = (
                    cached_url
                    if cached_url and _is_allowed_release_url(cached_url)
                    else GITHUB_RELEASES_WEB_URL
                )
                return _err(
                    "Auto-atualizacao nao suportada neste ambiente.",
                    {
                        "error_code": "not_capable",
                        "reason": caps.get("reason"),
                        "capabilities": caps,
                        "release_url": release_url,
                    },
                )

            manager = self._get_update_download_manager()
            dl_status = manager.get_status()
            if dl_status.get("active"):
                return _err(
                    "Aguarde a conclusao do download de atualizacao.",
                    {
                        "error_code": "download_in_progress",
                        "download": dl_status,
                    },
                )

            req_tag = str(tag).strip() if tag is not None and str(tag).strip() else None
            staged_path: str | None = None
            resolved_tag: str | None = None
            expected_sha256: str | None = None
            version: str | None = None

            dl_ready = dl_status.get("status") == "ready" and bool(
                dl_status.get("staged_path")
            )
            if dl_ready:
                dl_tag = str(dl_status.get("tag") or "")
                dl_ver = str(dl_status.get("version") or "")
                norm_req = req_tag.lstrip("vV").strip() if req_tag else ""
                tag_matches = (
                    req_tag is None
                    or req_tag in (dl_tag, dl_ver)
                    or (bool(norm_req) and norm_req == dl_ver)
                )
                if tag_matches:
                    staged_path = str(dl_status["staged_path"])
                    resolved_tag = dl_tag or req_tag
                    expected_sha256 = dl_status.get("sha256")
                    version = dl_ver or (
                        resolved_tag.lstrip("vV").strip() if resolved_tag else None
                    )
                else:
                    resolved_tag = req_tag
                    version = norm_req or req_tag
            elif req_tag is not None:
                resolved_tag = req_tag
                version = req_tag.lstrip("vV").strip() or req_tag
            else:
                return _err(
                    "Nenhuma atualizacao validada disponivel em staging.",
                    {
                        "error_code": "not_ready",
                        "download": dl_status,
                    },
                )

            with self._state_lock:
                if self._update_apply_in_progress:
                    return _err(
                        "Aplicacao de atualizacao ja esta em andamento.",
                        {"error_code": "apply_in_progress"},
                    )
                self._update_apply_in_progress = True
                apply_reserved = True

            launch_res = _bridge.launch_apply_update_helper(
                base_dir=self._base_dir,
                tag=resolved_tag,
                staged_path=staged_path,
                expected_sha256=expected_sha256,
            )

            try:
                self._cleanup_dropped_temp_files()
            except Exception:
                logger.debug("Falha ao limpar arquivos temporários antes da aplicação", exc_info=True)
            self._schedule_window_shutdown(delay_s=close_delay_s)

            final_tag = launch_res.get("tag") or resolved_tag
            return _ok(
                {
                    "applying": True,
                    "helper_pid": launch_res.get("helper_pid"),
                    "script_path": launch_res.get("script_path"),
                    "target_exe": launch_res.get("target_exe"),
                    "backup_exe": launch_res.get("backup_exe"),
                    "staged_path": launch_res.get("staged_path"),
                    "log_path": launch_res.get("log_path"),
                    "tag": final_tag,
                    "version": version
                    or (str(final_tag).lstrip("vV").strip() if final_tag else None),
                    "sha256": launch_res.get("sha256"),
                }
            )
        except _bridge.UpdateDownloadError as exc:
            logger.warning("Falha ao aplicar atualização: %s", exc)
            if apply_reserved:
                with self._state_lock:
                    self._update_apply_in_progress = False
            return _err(exc.message, {"error_code": exc.code})
        except Exception as exc:
            logger.exception("Falha inesperada ao aplicar atualização")
            if apply_reserved:
                with self._state_lock:
                    self._update_apply_in_progress = False
            return _err(exc)
