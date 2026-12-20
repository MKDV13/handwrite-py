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
