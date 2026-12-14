"""Gestao de perfis de caligrafia e inspetor de glifos."""

from __future__ import annotations

import base64
import io
import json
import os
import re
import shutil
import sys
import tempfile
import threading
import unicodedata
from pathlib import Path
from typing import Any

from PIL import Image

from handwrite.sheets import (
    CARACTERES_EN,
    CARACTERES_ES,
    CARACTERES_MATEMATICA,
    CARACTERES_PTBR,
    CARACTERES_RU,
    _ROTULOS_DELIMITADORES_2L,
)

_WINDOWS_RESERVED_NAMES = frozenset(
    {
        "CON",
        "PRN",
        "AUX",
        "NUL",
        *(f"COM{i}" for i in range(1, 10)),
        *(f"LPT{i}" for i in range(1, 10)),
    }
)


def _sanitize_profile_slug(nome: str) -> str:
    """Converte nome de perfil em slug seguro para nome de diretorio."""
    limpo = nome.strip()
    if not limpo:
        raise ValueError("Informe um nome valido para o perfil.")

    sem_acentos = (
        unicodedata.normalize("NFKD", limpo)
        .encode("ascii", "ignore")
        .decode("ascii")
    )
    slug = re.sub(r"[^a-zA-Z0-9_-]+", "_", sem_acentos.lower()).strip("._-")
    if not slug:
        slug = "perfil"
    if slug.upper() in _WINDOWS_RESERVED_NAMES:
        slug = f"perfil_{slug}"
    return slug[:64]


def _ler_metadados(profile_dir: Path) -> dict[str, Any]:
    """Le e valida metadados.json de um diretorio de perfil."""
    meta_path = profile_dir / "metadados.json"
    if not meta_path.is_file():
        raise FileNotFoundError(
            f"Arquivo metadados.json nao encontrado em: {profile_dir}"
        )
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"metadados.json invalido em {profile_dir}: {exc}") from exc
    if not isinstance(meta, dict):
        raise ValueError(f"metadados.json invalido em {profile_dir}.")
    return meta


_PROFILE_LOCKS_GUARD = threading.Lock()
_PROFILE_LOCKS: dict[Path, threading.RLock] = {}


def get_profile_lock(profile_dir: str | Path) -> threading.RLock:
    """Retorna lock reentrante compartilhado por diretorio de perfil."""
    key = Path(profile_dir).resolve()
    with _PROFILE_LOCKS_GUARD:
        lock = _PROFILE_LOCKS.get(key)
        if lock is None:
            lock = threading.RLock()
            _PROFILE_LOCKS[key] = lock
        return lock


def atomic_write_json(target_path: Path, data: Any) -> None:
    """Grava JSON UTF-8 de forma atomica via arquivo temporario + os.replace()."""
    target = Path(target_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{target.name}.",
        suffix=".tmp",
        dir=str(target.parent),
    )
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as tmp_file:
            tmp_file.write(json.dumps(data, ensure_ascii=False, indent=2))
            tmp_file.flush()
            os.fsync(tmp_file.fileno())
        os.replace(tmp_path, target)
    except Exception:
        try:
            if tmp_path.exists():
                tmp_path.unlink()
        except OSError:
            pass
        raise


def _resolve_package_root(file_path: str | Path | None = None) -> Path:
    """Resolve raiz de recursos/codigo de forma segura (compativel com sys._MEIPASS)."""
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        return Path(meipass).resolve()
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    resolved = Path(file_path or __file__).resolve()
    if len(resolved.parents) >= 3:
        return resolved.parents[2]
    return resolved.parents[-1] if resolved.parents else resolved.parent


def _is_dir_writable(path: Path) -> bool:
    """Verifica se o diretorio existe e permite criacao/remocao de arquivos."""
    if not path.is_dir():
        return False
    try:
        with tempfile.NamedTemporaryFile(
            dir=str(path),
            prefix=".hw_write_probe_",
            delete=True,
        ):
            pass
        return True
    except (OSError, PermissionError):
        return False


def _is_portable_dir(path: Path) -> bool:
    """Indica se o diretorio do executavel ja opera em modo portatil."""
    return (
        (path / "portable.flag").is_file()
        or (path / ".portable").is_file()
        or (path / "perfis").is_dir()
        or (path / "preferencias.json").is_file()
        or (path / "glifos" / "metadados.json").is_file()
    )


def resolve_writable_base_dir(fallback_dir: Path | None = None) -> Path:
    """Resolve diretorio gravavel padrao (User Data no modo frozen ou modo portatil)."""
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        if _is_portable_dir(exe_dir) and _is_dir_writable(exe_dir):
            return exe_dir

        if sys.platform == "win32" or os.environ.get("LOCALAPPDATA"):
            local_app_data = os.environ.get("LOCALAPPDATA", "").strip()
            base_user = (
                Path(local_app_data)
                if local_app_data
                else Path.home() / "AppData" / "Local"
            )
            user_dir = base_user / "HandwritePy"
        elif sys.platform == "darwin":
            user_dir = Path.home() / "Library" / "Application Support" / "HandwritePy"
        else:
            xdg_data = os.environ.get("XDG_DATA_HOME", "").strip()
            base_user = Path(xdg_data) if xdg_data else Path.home() / ".local" / "share"
            user_dir = base_user / "HandwritePy"

        try:
            user_dir.mkdir(parents=True, exist_ok=True)
            if _is_dir_writable(user_dir):
                return user_dir.resolve()
        except OSError:
            pass

        if _is_dir_writable(exe_dir):
            return exe_dir

        temp_dir = Path(tempfile.gettempdir()) / "HandwritePy"
        temp_dir.mkdir(parents=True, exist_ok=True)
        return temp_dir.resolve()

    if fallback_dir is not None:
        return Path(fallback_dir).resolve()
    return _resolve_package_root()


def _salvar_metadados(profile_dir: Path, meta: dict[str, Any]) -> None:
    """Persiste metadados.json com formatacao UTF-8 padrao, lock e escrita atomica."""
    with get_profile_lock(profile_dir):
        atomic_write_json(profile_dir / "metadados.json", meta)


def _builtin_demo_candidates(base_dir: Path) -> list[Path]:
    """Retorna caminhos candidatos para o perfil Demo embutido."""
    repo_root = _resolve_package_root()
    meipass = getattr(sys, "_MEIPASS", None)
    candidatos = [base_dir / "assets" / "demo_profile"]
    if meipass:
        candidatos.append(Path(meipass).resolve() / "assets" / "demo_profile")
    candidatos.append(repo_root / "assets" / "demo_profile")
    return candidatos


def _resolve_demo_dir(
    base_dir: Path,
    demo_dir: Path | None = None,
) -> Path | None:
    """Localiza o diretorio do perfil Demo, se existir."""
    if demo_dir is not None:
        return demo_dir if (demo_dir / "metadados.json").is_file() else None
    for cand in _builtin_demo_candidates(base_dir):
        if (cand / "metadados.json").is_file():
            return cand
    return None


def _is_readonly_profile(
    profile_dir: Path,
    meta: dict[str, Any] | None = None,
) -> bool:
    """Verifica se o perfil e somente-leitura (Demo embutido ou marcado readonly)."""
    if meta is not None and bool(meta.get("readonly", False)):
        return True
    resolved = profile_dir.resolve()
    for cand in _builtin_demo_candidates(resolved.parent.parent):
        if cand.exists() and cand.resolve() == resolved:
            return True
    repo_demo = _resolve_package_root() / "assets" / "demo_profile"
    if repo_demo.exists() and repo_demo.resolve() == resolved:
        return True
    return False


def _summarize_profile(
    profile_dir: Path,
    *,
    nome_override: str | None = None,
    readonly: bool | None = None,
    profile_id: str | None = None,
    source: str = "user",
) -> dict[str, Any]:
    """Resume metadados e contagens de um perfil de caligrafia."""
    meta = _ler_metadados(profile_dir)
    glifos = meta.get("glifos", {})
    if not isinstance(glifos, dict):
        glifos = {}

    caracteres_unicos = 0
    total_variacoes = 0
    for variacoes in glifos.values():
        if isinstance(variacoes, list) and variacoes:
            caracteres_unicos += 1
            total_variacoes += len(variacoes)

    nome = nome_override or str(meta.get("nome") or profile_dir.name)
    is_ro = _is_readonly_profile(profile_dir, meta) if readonly is None else readonly
    resolved = profile_dir.resolve()

    return {
        "id": profile_id or profile_dir.name,
        "nome": nome,
        "caminho": str(resolved),
        "readonly": is_ro,
        "source": source,
        "caracteres_unicos": caracteres_unicos,
        "total_variacoes": total_variacoes,
    }


def _encode_glyph_preview(img_path: Path, max_side: int = 96) -> str | None:
    """Gera data URL PNG base64 leve de um glifo para exibicao na grade."""
    if not img_path.is_file():
        return None
    with Image.open(img_path) as im:
        rgba = im.convert("RGBA")
        if max(rgba.size) > max_side:
            rgba.thumbnail((max_side, max_side), resample=Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        rgba.save(buf, format="PNG", optimize=True)
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    return f"data:image/png;base64,{b64}"


def _glyph_label(char: str) -> str:
    """Retorna rotulo legivel para exibicao no inspetor de glifos."""
    if char in _ROTULOS_DELIMITADORES_2L:
        return _ROTULOS_DELIMITADORES_2L[char]
    if char == "\u20d7":
        return "vec →"
    return char


def list_profiles(
    base_dir: str | Path,
    *,
    demo_dir: str | Path | None = None,
    include_builtin_demo: bool = True,
) -> list[dict[str, Any]]:
    """Lista perfis em perfis/, pasta legada glifos/ e perfil Demo embutido."""
    root = Path(base_dir)
    perfis: list[dict[str, Any]] = []
    vistos: set[Path] = set()

    # 1. Pasta legada glifos/ -> "Minha Caligrafia"
    legado_dir = root / "glifos"
    if (legado_dir / "metadados.json").is_file():
        try:
            resumo = _summarize_profile(
                legado_dir,
                nome_override="Minha Caligrafia",
                readonly=False,
                profile_id="legacy_glifos",
                source="legacy",
            )
            perfis.append(resumo)
            vistos.add(legado_dir.resolve())
        except (OSError, ValueError):
            pass

    # 2. Perfis gerenciados em perfis/
    perfis_root = root / "perfis"
    if perfis_root.is_dir():
        user_items: list[dict[str, Any]] = []
        try:
            subdirs = list(perfis_root.iterdir())
        except OSError:
            subdirs = []
        for sub in subdirs:
            try:
                if not sub.is_dir():
                    continue
                if not (sub / "metadados.json").is_file():
                    continue
                resolved = sub.resolve()
                if resolved in vistos:
                    continue
                resumo = _summarize_profile(
                    sub,
                    profile_id=sub.name,
                    source="user",
                )
            except (OSError, ValueError):
                continue
            vistos.add(resolved)
            user_items.append(resumo)
        user_items.sort(key=lambda item: item["nome"].casefold())
        perfis.extend(user_items)

    # 3. Perfil Demo embutido somente-leitura
    explicit_demo = Path(demo_dir) if demo_dir is not None else None
    if include_builtin_demo or explicit_demo is not None:
        resolved_demo = _resolve_demo_dir(root, explicit_demo)
        if resolved_demo is not None and resolved_demo.resolve() not in vistos:
            try:
                perfis.append(
                    _summarize_profile(
                        resolved_demo,
                        nome_override="Demo",
                        readonly=True,
                        profile_id="demo",
                        source="demo",
                    )
                )
                vistos.add(resolved_demo.resolve())
            except (OSError, ValueError):
                pass

    return perfis


def create_profile(base_dir: str | Path, nome: str) -> dict[str, Any]:
    """Cria novo perfil de caligrafia em perfis/ com metadados.json inicial."""
    nome_limpo = nome.strip()
    if not nome_limpo:
        raise ValueError("Informe um nome valido para o perfil.")

    root = Path(base_dir)
    perfis_root = root / "perfis"
    perfis_root.mkdir(parents=True, exist_ok=True)

    existentes = list_profiles(root, include_builtin_demo=True)
    for item in existentes:
        if item["nome"].casefold() == nome_limpo.casefold():
            raise ValueError(f"Ja existe um perfil chamado '{nome_limpo}'.")

    slug_base = _sanitize_profile_slug(nome_limpo)
    destino = perfis_root / slug_base
    sufixo = 2
    while destino.exists():
        destino = perfis_root / f"{slug_base}_{sufixo}"
        sufixo += 1

    destino.mkdir(parents=True, exist_ok=False)
    meta_inicial: dict[str, Any] = {
        "version": 1,
        "nome": nome_limpo,
        "canonical_size_px": [2480, 3508],
        "cell_height_px": 195.0,
        "glifos": {},
    }
    _salvar_metadados(destino, meta_inicial)
    return _summarize_profile(
        destino,
        nome_override=nome_limpo,
        readonly=False,
        profile_id=destino.name,
        source="user",
    )


def clone_profile(
    source_dir: str | Path,
    base_dir: str | Path,
    novo_nome: str,
) -> dict[str, Any]:
    """Clona um perfil existente (ex.: Demo) para um novo perfil editavel em perfis/."""
    origem = Path(source_dir)
    _ler_metadados(origem)

    criado = create_profile(base_dir, novo_nome)
    destino = Path(criado["caminho"])

    for item in origem.iterdir():
        if item.name == "metadados.json":
            continue
        alvo = destino / item.name
        if item.is_dir():
            shutil.copytree(item, alvo, dirs_exist_ok=True)
        elif item.is_file():
            shutil.copy2(item, alvo)

    meta = _ler_metadados(origem)
    meta["nome"] = criado["nome"]
    meta.pop("readonly", None)
    _salvar_metadados(destino, meta)

    return _summarize_profile(
        destino,
        nome_override=criado["nome"],
        readonly=False,
        profile_id=destino.name,
        source="user",
    )


def _calcular_cobertura_conjunto(
    chars_lista: list[str],
    presentes: set[str],
) -> tuple[dict[str, Any], list[str]]:
    """Calcula estatisticas de cobertura e lista de caracteres ausentes de um conjunto."""
    ausentes = [ch for ch in chars_lista if ch not in presentes]
    total = len(chars_lista)
    qtd_presentes = total - len(ausentes)
    resumo = {
        "presentes": qtd_presentes,
        "total": total,
        "percentual": round(100.0 * qtd_presentes / max(1, total), 1),
    }
    return resumo, ausentes


def list_glyphs(profile_dir: str | Path) -> dict[str, Any]:
    """Lista glifos existentes, variacoes com preview base64 e cobertura por conjunto."""
    pdir = Path(profile_dir)
    meta = _ler_metadados(pdir)
    glifos_raw = meta.get("glifos", {})
    if not isinstance(glifos_raw, dict):
        glifos_raw = {}

    conjuntos_chars: dict[str, list[str]] = {
        "pt": list(dict.fromkeys(CARACTERES_PTBR)),
        "en": list(dict.fromkeys(CARACTERES_EN)),
        "es": list(dict.fromkeys(CARACTERES_ES)),
        "ru": list(dict.fromkeys(CARACTERES_RU)),
        "math": list(dict.fromkeys(CARACTERES_MATEMATICA)),
    }
    conjuntos_sets: dict[str, set[str]] = {
        k: set(v) for k, v in conjuntos_chars.items()
    }
    texto_sets_union = (
        conjuntos_sets["pt"]
        | conjuntos_sets["en"]
        | conjuntos_sets["es"]
        | conjuntos_sets["ru"]
    )
    math_set = conjuntos_sets["math"]

    presentes = {
        ch
        for ch, vars_list in glifos_raw.items()
        if isinstance(vars_list, list) and len(vars_list) > 0
    }

    cobertura: dict[str, dict[str, Any]] = {}
    ausentes: dict[str, list[str]] = {}
    for chave, chars_lista in conjuntos_chars.items():
        resumo, lista_ausentes = _calcular_cobertura_conjunto(chars_lista, presentes)
        cobertura[chave] = resumo
        ausentes[chave] = lista_ausentes

    cobertura["texto"] = cobertura["pt"]
    cobertura["matematica"] = cobertura["math"]
    ausentes["texto"] = ausentes["pt"]
    ausentes["matematica"] = ausentes["math"]
    todos_ausentes = set().union(*ausentes.values()) if ausentes else set()
    ausentes_labels = {ch: _glyph_label(ch) for ch in todos_ausentes}

    ordem_chars: list[str] = []
    vistos: set[str] = set()
    for ch in [
        *conjuntos_chars["pt"],
        *conjuntos_chars["en"],
        *conjuntos_chars["es"],
        *conjuntos_chars["ru"],
        *conjuntos_chars["math"],
        *glifos_raw.keys(),
    ]:
        if ch in presentes and ch not in vistos:
            vistos.add(ch)
            ordem_chars.append(ch)

    glifos_lista: list[dict[str, Any]] = []
    total_variacoes = 0
    for ch in ordem_chars:
        vars_raw = glifos_raw.get(ch, [])
        em_texto = ch in texto_sets_union
        em_math = ch in math_set
        if em_texto and em_math:
            categoria = "ambos"
        elif em_math:
            categoria = "matematica"
        elif em_texto:
            categoria = "texto"
        else:
            categoria = "extra"

        conjuntos_do_glifo = [
            chave for chave, ch_set in conjuntos_sets.items() if ch in ch_set
        ]

        variacoes_out: list[dict[str, Any]] = []
        for idx, item in enumerate(vars_raw):
            arquivo = str(item.get("arquivo", ""))
            img_path = (pdir / arquivo).resolve()
            pdir_resolved = pdir.resolve()
            preview = (
                _encode_glyph_preview(img_path)
                if img_path == pdir_resolved or pdir_resolved in img_path.parents
                else None
            )
            variacoes_out.append(
                {
                    "index": idx,
                    "variacao": int(item.get("variacao", idx)),
                    "arquivo": arquivo,
                    "largura": int(item.get("largura", 0)),
                    "altura": int(item.get("altura", 0)),
                    "baseline_offset": round(float(item.get("baseline_offset", 0.0)), 2),
                    "alinhamento": str(item.get("alinhamento", "base")),
                    "preview_data_url": preview,
                }
            )
        total_variacoes += len(variacoes_out)
        glifos_lista.append(
            {
                "char": ch,
                "unicode": f"U+{ord(ch):04X}",
                "label": _glyph_label(ch),
                "categoria": categoria,
                "conjuntos": conjuntos_do_glifo,
                "variacoes": variacoes_out,
            }
        )

    return {
        "profile_dir": str(pdir.resolve()),
        "readonly": _is_readonly_profile(pdir, meta),
        "caracteres_unicos": len(glifos_lista),
        "total_variacoes": total_variacoes,
        "cobertura": cobertura,
        "ausentes": ausentes,
        "ausentes_labels": ausentes_labels,
        "glifos": glifos_lista,
    }


def update_glyph_offset(
    profile_dir: str | Path,
    char: str,
    index: int,
    delta_px: float,
) -> dict[str, Any]:
    """Ajusta baseline_offset de uma variacao especifica e persiste em metadados.json."""
    pdir = Path(profile_dir)
    with get_profile_lock(pdir):
        meta = _ler_metadados(pdir)
        if _is_readonly_profile(pdir, meta):
            raise PermissionError("Perfil somente-leitura nao pode ser editado.")

        glifos = meta.get("glifos", {})
        if char not in glifos or not isinstance(glifos[char], list):
            raise KeyError(f"Caractere nao encontrado no perfil: {char!r}")

        variacoes = glifos[char]
        if index < 0 or index >= len(variacoes):
            raise IndexError(
                f"Indice de variacao invalido ({index}) para {char!r}."
            )

        item = variacoes[index]
        novo_offset = round(float(item.get("baseline_offset", 0.0)) + float(delta_px), 2)
        item["baseline_offset"] = novo_offset
        _salvar_metadados(pdir, meta)

    return {
        "char": char,
        "index": index,
        "variacao": int(item.get("variacao", index)),
        "arquivo": str(item.get("arquivo", "")),
        "largura": int(item.get("largura", 0)),
        "altura": int(item.get("altura", 0)),
        "baseline_offset": novo_offset,
        "alinhamento": str(item.get("alinhamento", "base")),
    }


def delete_glyph_variation(
    profile_dir: str | Path,
    char: str,
    index: int,
) -> dict[str, Any]:
    """Remove o PNG da variacao do disco, atualiza metadados.json e retorna estado."""
    pdir = Path(profile_dir)
    with get_profile_lock(pdir):
        meta = _ler_metadados(pdir)
        if _is_readonly_profile(pdir, meta):
            raise PermissionError("Perfil somente-leitura nao pode ser editado.")

        glifos = meta.get("glifos", {})
        if char not in glifos or not isinstance(glifos[char], list):
            raise KeyError(f"Caractere nao encontrado no perfil: {char!r}")

        variacoes = glifos[char]
        if index < 0 or index >= len(variacoes):
            raise IndexError(
                f"Indice de variacao invalido ({index}) para {char!r}."
            )

        removido = variacoes.pop(index)
        arquivo_rel = str(removido.get("arquivo", ""))
        if arquivo_rel:
            pdir_resolved = pdir.resolve()
            alvo = (pdir / arquivo_rel).resolve()
            if pdir_resolved not in alvo.parents:
                raise ValueError(f"Caminho de glifo invalido: {arquivo_rel!r}")
            if alvo.is_file():
                alvo.unlink()
            if alvo.parent != pdir_resolved and alvo.parent.is_dir():
                try:
                    next(alvo.parent.iterdir())
                except StopIteration:
                    alvo.parent.rmdir()

        char_removed = False
        if not variacoes:
            del glifos[char]
            char_removed = True

        _salvar_metadados(pdir, meta)

    variacoes_restantes = [
        {
            "index": idx,
            "variacao": int(item.get("variacao", idx)),
            "arquivo": str(item.get("arquivo", "")),
            "largura": int(item.get("largura", 0)),
            "altura": int(item.get("altura", 0)),
            "baseline_offset": round(float(item.get("baseline_offset", 0.0)), 2),
            "alinhamento": str(item.get("alinhamento", "base")),
        }
        for idx, item in enumerate(variacoes)
    ]

    return {
        "char": char,
        "removed_arquivo": arquivo_rel,
        "remaining_count": len(variacoes_restantes),
        "char_removed": char_removed,
        "variacoes": variacoes_restantes,
    }
