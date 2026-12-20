"""Coesao de responsabilidades extraidas de ``bridge.py``."""

from __future__ import annotations

from handwrite.bridge import (
    Any,
    GITHUB_RELEASES_API_URL,
    GITHUB_RELEASES_WEB_URL,
    UPDATE_CHECK_MAX_BYTES,
    UPDATE_CHECK_TIMEOUT_S,
    _RestrictedUpdateRedirectHandler,
    __version__,
    _err,
    _is_allowed_release_url,
    _ok,
    is_newer_version,
    json,
    urllib,
    webbrowser,
)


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
        current_version = __version__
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
            }
        except urllib.error.HTTPError as exc:
            err_msg = f"HTTP {exc.code}"
        except urllib.error.URLError as exc:
            err_msg = str(exc.reason or exc)
        except Exception as exc:
            err_msg = str(exc)

        return {
            "ok": False,
            "has_update": False,
            "current_version": current_version,
            "latest_version": None,
            "release_url": GITHUB_RELEASES_WEB_URL,
            "error": err_msg if manual else None,
        }

    def get_update_capabilities(self) -> dict[str, Any]:
        """Inspeciona a elegibilidade de auto-atualizacao sem realizar chamadas de rede."""
        try:
            import handwrite.bridge as _bridge

            return _ok(_bridge.get_update_capabilities(base_dir=self._base_dir))
        except Exception as exc:
            return _err(exc)

    def open_release_page(self, url: str | None = None) -> dict[str, Any]:
        """Valida e abre a pagina da Release no navegador padrao."""
        try:
            target_url = str(url or "").strip() or GITHUB_RELEASES_WEB_URL
            if not _is_allowed_release_url(target_url):
                return _err(f"URL de release nao permitida: {target_url}")
            webbrowser.open(target_url)
            return _ok({"url": target_url})
        except Exception as exc:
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
            manager = self._get_update_download_manager()
            return _err(
                exc.message,
                {"error_code": exc.code, "download": manager.get_status()},
            )
        except Exception as exc:
            return _err(exc)

    def get_update_download_status(self) -> dict[str, Any]:
        """Retorna o estado atual do worker de download sem chamadas de rede."""
        try:
            manager = self._get_update_download_manager()
            return self._format_download_response(manager.get_status())
        except Exception as exc:
            return _err(exc)

    def cancel_update_download(self) -> dict[str, Any]:
        """Solicita cancelamento cooperativo do download em andamento."""
        try:
            manager = self._get_update_download_manager()
            return self._format_download_response(manager.cancel())
        except Exception as exc:
            return _err(exc)
