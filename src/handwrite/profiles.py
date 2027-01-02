"""Gestao de perfis de caligrafia e inspetor de glifos."""

from __future__ import annotations

import base64
import importlib
import io
import json
import math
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
_RESERVED_PROFILE_IDS: frozenset[str] = frozenset({"demo", "demo_classic", "legacy_glifos"})

DIGITAL_GLYPH_MAX_SRC_DIM = 4096
DIGITAL_GLYPH_MAX_OUT_DIM = 2048

_LAZY_SHEET_EXPORTS = frozenset(
    {
        "BASELINE_RATIO",
        "BASELINE_RATIO_CENTRO",
        "CARACTERES_EN",
        "CARACTERES_ES",
        "CARACTERES_FR",
        "CARACTERES_MATEMATICA",
        "CARACTERES_PTBR",
        "CARACTERES_RU",
        "DELIMITADORES_2L",
        "OPERADORES_ALTOS",
        "SIMBOLOS_ALINHAMENTO_CENTRO",
        "TIPOS_FOLHA",
        "_NOMES_FALLBACK_MATEMATICA",
        "_ROTULOS_DELIMITADORES_2L",
        "_normalizar_tipo_folha",
    }
)


def _sheet_export(name: str) -> Any:
    if name in globals():
        return globals()[name]
    value = getattr(importlib.import_module("handwrite.sheets"), name)
    globals()[name] = value
    return value


def _get_numpy() -> Any:
    if "np" in globals():
        return globals()["np"]
    numpy = importlib.import_module("numpy")
    globals()["np"] = numpy
    return numpy


def _get_digital_math_set() -> frozenset[str]:
    if "_DIGITAL_MATH_SET" in globals():
        return globals()["_DIGITAL_MATH_SET"]
    values = frozenset(_sheet_export("CARACTERES_MATEMATICA"))
    globals()["_DIGITAL_MATH_SET"] = values
    return values


def __getattr__(name: str) -> Any:
    if name == "np":
        return _get_numpy()
    if name == "_DIGITAL_MATH_SET":
        return _get_digital_math_set()
    if name in _LAZY_SHEET_EXPORTS:
        return _sheet_export(name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}") from None


def is_unc_path(path: str | Path) -> bool:
    """Retorna True para caminhos UNC/rede (\\\\host\\..., //host/..., \\\\?\\UNC\\...)."""
    raw = str(path or "").strip()
    if not raw:
        return False
    norm = raw.replace("/", "\\")
    if not norm.startswith("\\\\"):
        return False
    low = norm.lower()
    if low.startswith("\\\\?\\unc\\") or low.startswith("\\\\.\\unc\\"):
        return True
    if low.startswith("\\\\?\\") or low.startswith("\\\\.\\"):
        rest = norm[4:]
        if len(rest) >= 2 and rest[0].isalpha() and rest[1] == ":":
            return False
        return True
    return True


def reject_unc_path(path: str | Path, context: str = "Caminho") -> str:
    """Rejeita caminhos UNC/rede para evitar vazamento NTLM ou travamentos SMB."""
    raw = str(path or "").strip()
    if is_unc_path(raw):
        raise ValueError(f"{context} UNC/rede nao permitido: {raw!r}")
    return raw


def _validate_finite_float(
    value: Any,
    field_name: str,
    *,
    positive: bool = False,
) -> float:
    """Valida numero float finito (rejeitando bool, None, NaN, Inf e opcionalmente <= 0)."""
    if isinstance(value, bool) or value is None:
        raise ValueError(f"Campo '{field_name}' deve ser um numero finito.")
    try:
        num = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"Campo '{field_name}' deve ser um numero finito.") from exc
    if not math.isfinite(num):
        raise ValueError(f"Campo '{field_name}' deve ser um numero finito.")
    if positive and num <= 0.0:
        raise ValueError(f"Campo '{field_name}' deve ser maior que zero.")
    return num


def _validate_strict_int(value: Any, field_name: str) -> int:
    """Valida inteiro estrito (rejeitando bool, float, None, NaN, Inf e overflow)."""
    if isinstance(value, (bool, float)) or value is None:
        raise ValueError(f"Campo '{field_name}' deve ser um numero inteiro valido.")
    try:
        return int(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"Campo '{field_name}' deve ser um numero inteiro valido.") from exc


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
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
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


def _atomic_write_bytes(target_path: Path, data: bytes) -> None:
    """Grava bytes de forma atomica via arquivo temporario + os.replace()."""
    target = Path(target_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{target.name}.",
        suffix=".tmp",
        dir=str(target.parent),
    )
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as tmp_file:
            tmp_file.write(data)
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


def atomic_write_json(
    target_path: Path, data: Any, *, allow_nan: bool = False
) -> None:
    """Grava JSON UTF-8 de forma atomica via arquivo temporario + os.replace()."""
    serialized = json.dumps(data, ensure_ascii=False, indent=2, allow_nan=allow_nan)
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
            tmp_file.write(serialized)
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

        if os.name == "posix":
            if hasattr(os, "getuid"):
                uid = os.getuid()
                temp_dir = Path(tempfile.gettempdir()) / f"HandwritePy-{uid}"
                try:
                    temp_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
                    try:
                        os.chmod(temp_dir, 0o700)
                    except OSError:
                        pass
                    if (
                        not temp_dir.is_symlink()
                        and os.lstat(temp_dir).st_uid == uid
                        and _is_dir_writable(temp_dir)
                    ):
                        return temp_dir.resolve()
                except OSError:
                    pass
            return Path(tempfile.mkdtemp(prefix="HandwritePy-")).resolve()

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


def _builtin_demo_classic_candidates(base_dir: Path) -> list[Path]:
    """Retorna caminhos candidatos para o perfil Demo (Classica) embutido."""
    repo_root = _resolve_package_root()
    meipass = getattr(sys, "_MEIPASS", None)
    candidatos = [base_dir / "assets" / "demo_classic_profile"]
    if meipass:
        candidatos.append(Path(meipass).resolve() / "assets" / "demo_classic_profile")
    candidatos.append(repo_root / "assets" / "demo_classic_profile")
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


def _resolve_demo_classic_dir(
    base_dir: Path,
    demo_classic_dir: Path | None = None,
) -> Path | None:
    """Localiza o diretorio do perfil Demo (Classica), se existir."""
    if demo_classic_dir is not None:
        return demo_classic_dir if (demo_classic_dir / "metadados.json").is_file() else None
    for cand in _builtin_demo_classic_candidates(base_dir):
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
    for cand in _builtin_demo_classic_candidates(resolved.parent.parent):
        if cand.exists() and cand.resolve() == resolved:
            return True
    repo_root = _resolve_package_root()
    for rel in ("demo_profile", "demo_classic_profile"):
        repo_demo = repo_root / "assets" / rel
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
    try:
        with Image.open(img_path) as im:
            rgba = im.convert("RGBA")
            if max(rgba.size) > max_side:
                rgba.thumbnail((max_side, max_side), resample=Image.Resampling.LANCZOS)
            buf = io.BytesIO()
            rgba.save(buf, format="PNG", optimize=True)
    except (OSError, ValueError, Image.DecompressionBombError):
        return None
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    return f"data:image/png;base64,{b64}"


def _glyph_label(char: str) -> str:
    """Retorna rotulo legivel para exibicao no inspetor de glifos."""
    if char in _sheet_export('_ROTULOS_DELIMITADORES_2L'):
        return _sheet_export('_ROTULOS_DELIMITADORES_2L')[char]
    if char == "\u20d7":
        return "vec →"
    return char


def list_profiles(
    base_dir: str | Path,
    *,
    demo_dir: str | Path | None = None,
    include_builtin_demo: bool = True,
    demo_classic_dir: str | Path | None = None,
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
                readonly=None,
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

    # 4. Perfil Demo (Classica) embutido somente-leitura
    explicit_demo_classic = (
        Path(demo_classic_dir) if demo_classic_dir is not None else None
    )
    if include_builtin_demo or explicit_demo_classic is not None:
        resolved_demo_classic = _resolve_demo_classic_dir(root, explicit_demo_classic)
        if (
            resolved_demo_classic is not None
            and resolved_demo_classic.resolve() not in vistos
        ):
            try:
                perfis.append(
                    _summarize_profile(
                        resolved_demo_classic,
                        nome_override="Demo (Clássica)",
                        readonly=True,
                        profile_id="demo_classic",
                        source="demo_classic",
                    )
                )
                vistos.add(resolved_demo_classic.resolve())
            except (OSError, ValueError):
                pass

    return perfis


def _copy_profile_tree_safe(
    origem_root: Path,
    destino_root: Path,
    *,
    current_dir: Path | None = None,
    current_dest: Path | None = None,
    visited_dirs: set[Path] | None = None,
) -> None:
    """Copia arvore de perfil ignorando .tmp e bloqueando symlinks externos."""
    src_dir = origem_root if current_dir is None else current_dir
    dst_dir = destino_root if current_dest is None else current_dest
    visited = set() if visited_dirs is None else visited_dirs
    src_resolved = src_dir.resolve()
    if src_resolved in visited:
        return
    visited.add(src_resolved)

    dst_dir.mkdir(parents=True, exist_ok=True)
    is_root = src_dir == origem_root
    for entry in src_dir.iterdir():
        if is_root and entry.name == "metadados.json":
            continue
        if entry.name.lower().endswith(".tmp"):
            continue
        if entry.is_symlink():
            target = entry.resolve()
            if not target.exists() or (
                target != origem_root and not target.is_relative_to(origem_root)
            ):
                raise ValueError(
                    f"Symlink externo bloqueado na clonagem de perfil: {entry.name!r}"
                )
        alvo = dst_dir / entry.name
        if entry.is_dir():
            _copy_profile_tree_safe(
                origem_root,
                destino_root,
                current_dir=entry,
                current_dest=alvo,
                visited_dirs=visited,
            )
        elif entry.is_file():
            shutil.copy2(entry, alvo)


def create_profile(base_dir: str | Path, nome: str) -> dict[str, Any]:
    """Cria novo perfil de caligrafia em perfis/ com metadados.json inicial."""
    nome_limpo = nome.strip()
    if not nome_limpo:
        raise ValueError("Informe um nome valido para o perfil.")

    root = Path(base_dir)
    perfis_root = root / "perfis"
    perfis_root.mkdir(parents=True, exist_ok=True)

    with get_profile_lock(perfis_root):
        existentes = list_profiles(root, include_builtin_demo=True)
        for item in existentes:
            if item["nome"].casefold() == nome_limpo.casefold():
                raise ValueError(f"Ja existe um perfil chamado '{nome_limpo}'.")

        reserved_ids = {r.casefold() for r in _RESERVED_PROFILE_IDS} | {
            str(item["id"]).casefold() for item in existentes
        }
        slug_base = _sanitize_profile_slug(nome_limpo)
        slug = slug_base
        sufixo = 2
        while slug.casefold() in reserved_ids or (perfis_root / slug).exists():
            slug = f"{slug_base}_{sufixo}"
            sufixo += 1

        destino = perfis_root / slug
        destino.mkdir(parents=True, exist_ok=False)
        meta_inicial: dict[str, Any] = {
            "version": 1,
            "nome": nome_limpo,
            "canonical_size_px": [2480, 3508],
            "cell_height_px": 195.0,
            "glifos": {},
        }
        try:
            _salvar_metadados(destino, meta_inicial)
        except Exception:
            shutil.rmtree(destino, ignore_errors=True)
            raise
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
    origem_resolved = Path(source_dir).resolve()
    perfis_root = (Path(base_dir) / "perfis").resolve()
    perfis_root.mkdir(parents=True, exist_ok=True)

    with get_profile_lock(perfis_root), get_profile_lock(origem_resolved):
        meta = _ler_metadados(origem_resolved)
        criado = create_profile(base_dir, novo_nome)
        destino = Path(criado["caminho"])

        try:
            _copy_profile_tree_safe(origem_resolved, destino)
            meta["nome"] = criado["nome"]
            meta.pop("readonly", None)
            _salvar_metadados(destino, meta)
        except Exception:
            shutil.rmtree(destino, ignore_errors=True)
            raise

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
        "pt": list(dict.fromkeys(_sheet_export('CARACTERES_PTBR'))),
        "en": list(dict.fromkeys(_sheet_export('CARACTERES_EN'))),
        "es": list(dict.fromkeys(_sheet_export('CARACTERES_ES'))),
        "ru": list(dict.fromkeys(_sheet_export('CARACTERES_RU'))),
        "fr": list(dict.fromkeys(_sheet_export('CARACTERES_FR'))),
        "math": list(dict.fromkeys(_sheet_export('CARACTERES_MATEMATICA'))),
    }
    conjuntos_sets: dict[str, set[str]] = {
        k: set(v) for k, v in conjuntos_chars.items()
    }
    texto_sets_union = (
        conjuntos_sets["pt"]
        | conjuntos_sets["en"]
        | conjuntos_sets["es"]
        | conjuntos_sets["ru"]
        | conjuntos_sets["fr"]
    )
    math_set = conjuntos_sets["math"]

    presentes = {
        ch
        for ch, vars_list in glifos_raw.items()
        if isinstance(ch, str)
        and len(ch) == 1
        and isinstance(vars_list, list)
        and len(vars_list) > 0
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
        *conjuntos_chars["fr"],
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
        pdir_resolved = pdir.resolve()
        for idx, item in enumerate(vars_raw):
            if not isinstance(item, dict):
                continue
            arquivo = str(item.get("arquivo", ""))
            preview: str | None = None
            if arquivo:
                try:
                    img_path = (pdir / arquivo).resolve()
                    if img_path == pdir_resolved or pdir_resolved in img_path.parents:
                        preview = _encode_glyph_preview(img_path)
                except (OSError, ValueError):
                    preview = None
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
    idx = _validate_strict_int(index, "index")
    delta_val = _validate_finite_float(delta_px, "delta_px")
    pdir = Path(profile_dir)
    with get_profile_lock(pdir):
        meta = _ler_metadados(pdir)
        if _is_readonly_profile(pdir, meta):
            raise PermissionError("Perfil somente-leitura nao pode ser editado.")

        glifos = meta.get("glifos", {})
        if char not in glifos or not isinstance(glifos[char], list):
            raise KeyError(f"Caractere nao encontrado no perfil: {char!r}")

        variacoes = glifos[char]
        if idx < 0 or idx >= len(variacoes):
            raise IndexError(
                f"Indice de variacao invalido ({idx}) para {char!r}."
            )

        item = variacoes[idx]
        novo_offset = round(float(item.get("baseline_offset", 0.0)) + delta_val, 2)
        item["baseline_offset"] = novo_offset
        _salvar_metadados(pdir, meta)

    return {
        "char": char,
        "index": idx,
        "variacao": int(item.get("variacao", idx)),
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
    idx = _validate_strict_int(index, "index")
    pdir = Path(profile_dir)
    with get_profile_lock(pdir):
        meta = _ler_metadados(pdir)
        if _is_readonly_profile(pdir, meta):
            raise PermissionError("Perfil somente-leitura nao pode ser editado.")

        glifos = meta.get("glifos", {})
        if char not in glifos or not isinstance(glifos[char], list):
            raise KeyError(f"Caractere nao encontrado no perfil: {char!r}")

        variacoes = glifos[char]
        if idx < 0 or idx >= len(variacoes):
            raise IndexError(
                f"Indice de variacao invalido ({idx}) para {char!r}."
            )

        item_alvo = variacoes[idx]
        arquivo_rel = str(item_alvo.get("arquivo", ""))
        alvo: Path | None = None
        pdir_resolved = pdir.resolve()
        if arquivo_rel:
            alvo = (pdir / arquivo_rel).resolve()
            if pdir_resolved not in alvo.parents:
                raise ValueError(f"Caminho de glifo invalido: {arquivo_rel!r}")
            if alvo.suffix.lower() != ".png":
                raise ValueError(f"Extensao de glifo invalida para exclusao: {arquivo_rel!r}")

        variacoes.pop(idx)
        char_removed = False
        if not variacoes:
            del glifos[char]
            char_removed = True

        _salvar_metadados(pdir, meta)

        if alvo is not None:
            if alvo.is_file():
                alvo.unlink()
            if alvo.parent != pdir_resolved and alvo.parent.is_dir():
                try:
                    next(alvo.parent.iterdir())
                except StopIteration:
                    try:
                        alvo.parent.rmdir()
                    except OSError:
                        pass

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


_DIGITAL_HINT_EXACT: dict[str, str] = {
    "0": "digital.hint.zero",
    "O": "digital.hint.upperO",
    "o": "digital.hint.lowerO",
    "1": "digital.hint.one",
    "I": "digital.hint.upperI",
    "l": "digital.hint.lowerL",
    "|": "digital.hint.pipe",
    "'": "digital.hint.apostrophe",
    '"': "digital.hint.quote",
    ",": "digital.hint.comma",
    ".": "digital.hint.period",
    "-": "digital.hint.hyphen",
    "ª": "digital.hint.ordFem",
    "º": "digital.hint.ordMasc",
    "°": "digital.hint.degree",
    "·": "digital.hint.cdot",
    "×": "digital.hint.times",
    "\u20d7": "digital.hint.vecArrow",
    "œ": "digital.hint.ligatureLower",
    "æ": "digital.hint.ligatureLower",
    "Œ": "digital.hint.ligatureUpper",
    "Æ": "digital.hint.ligatureUpper",
    "«": "digital.hint.guillemet",
    "»": "digital.hint.guillemet",
    "€": "digital.hint.euro",
    "’": "digital.hint.apostrophe",
}

_DIGITAL_DESCENDERS = frozenset("gjpqyÿçдруфцщ")


def _next_variation_index(
    profile_dir: Path,
    unicode_code: str,
    itens_existentes: list[dict[str, Any]],
) -> int:
    """Descobre o proximo indice de variacao livre sem sobrescrever PNGs existentes."""
    maior = -1
    for item in itens_existentes:
        if not isinstance(item, dict):
            continue
        var_val = item.get("variacao")
        if isinstance(var_val, int) and not isinstance(var_val, bool):
            maior = max(maior, var_val)
        arq = item.get("arquivo")
        if isinstance(arq, str):
            stem = Path(arq).stem
            if stem.isdigit():
                maior = max(maior, int(stem))

    char_dir = profile_dir / unicode_code
    if char_dir.is_dir():
        for png_file in char_dir.glob("*.png"):
            if png_file.stem.isdigit():
                maior = max(maior, int(png_file.stem))

    return maior + 1


def _digital_char_hint_key(ch: str) -> str:
    """Retorna a chave i18n de dica de diferenciacao para um caractere."""
    if ch in _DIGITAL_HINT_EXACT:
        return _DIGITAL_HINT_EXACT[ch]
    if ch in _sheet_export('DELIMITADORES_2L'):
        return "digital.hint.delim2L"
    if ch in _sheet_export('OPERADORES_ALTOS'):
        return "digital.hint.tallOp"
    if ch in _DIGITAL_DESCENDERS:
        return "digital.hint.descender"
    code = ord(ch)
    if 0x0400 <= code <= 0x04FF:
        return "digital.hint.cyrillicUpper" if ch.isupper() else "digital.hint.cyrillicLower"
    if ch in _get_digital_math_set() and (
        code > 127 or ch in _sheet_export("_NOMES_FALLBACK_MATEMATICA")
    ):
        return "digital.hint.mathSymbol"
    if ch.isdigit():
        return "digital.hint.digit"
    if ch.isupper():
        return "digital.hint.latinUpper"
    if ch.islower():
        return "digital.hint.latinLower"
    return "digital.hint.punctuation"


def build_digital_capture_queue(
    charset: str = "pt",
    profile_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Monta a fila de captura digital reaproveitando os conjuntos reais de sheets.py."""
    tipo_norm = _sheet_export('_normalizar_tipo_folha')(str(charset or "pt"))
    if tipo_norm not in _sheet_export('TIPOS_FOLHA'):
        tipos_validos = ", ".join(repr(k) for k in _sheet_export('TIPOS_FOLHA'))
        raise ValueError(
            f"Conjunto de caracteres invalido: {charset!r}. Use um de: {tipos_validos}."
        )

    chars_unicos = list(dict.fromkeys(_sheet_export('TIPOS_FOLHA')[tipo_norm]))
    glifos_raw: dict[str, Any] = {}
    resolved_dir: str | None = None
    readonly_flag = False

    if profile_dir is not None and str(profile_dir).strip() != "":
        pdir = Path(profile_dir)
        meta = _ler_metadados(pdir)
        resolved_dir = str(pdir.resolve())
        readonly_flag = _is_readonly_profile(pdir, meta)
        raw = meta.get("glifos", {})
        if isinstance(raw, dict):
            glifos_raw = raw

    items: list[dict[str, Any]] = []
    for ch in chars_unicos:
        vars_list = glifos_raw.get(ch, [])
        saved_count = len(vars_list) if isinstance(vars_list, list) else 0
        is_center = ch in _sheet_export('SIMBOLOS_ALINHAMENTO_CENTRO')
        items.append(
            {
                "char": ch,
                "label": _glyph_label(ch),
                "unicode": f"U+{ord(ch):04X}",
                "alinhamento": "centro" if is_center else "base",
                "baseline_ratio": _sheet_export('BASELINE_RATIO_CENTRO') if is_center else _sheet_export('BASELINE_RATIO'),
                "saved_count": saved_count,
                "hint_key": _digital_char_hint_key(ch),
                "math_name": _sheet_export('_NOMES_FALLBACK_MATEMATICA').get(ch, ""),
            }
        )

    return {
        "charset": tipo_norm,
        "total": len(items),
        "profile_dir": resolved_dir,
        "readonly": readonly_flag,
        "items": items,
    }


def salvar_glifo_digital(
    dir_perfil: str | Path,
    caractere: str,
    png_bytes: bytes,
    baseline_ratio: float | None = None,
) -> dict[str, Any]:
    """Normaliza, recorta, calcula baseline_offset e salva um glifo desenhado digitalmente."""
    if not isinstance(caractere, str) or len(caractere) != 1:
        raise ValueError("Informe exatamente um caractere valido.")

    alinhamento = "centro" if caractere in _sheet_export('SIMBOLOS_ALINHAMENTO_CENTRO') else "base"
    if baseline_ratio is None:
        eff_baseline_ratio = (
            _sheet_export('BASELINE_RATIO_CENTRO') if alinhamento == "centro" else _sheet_export('BASELINE_RATIO')
        )
    else:
        if (
            isinstance(baseline_ratio, bool)
            or not isinstance(baseline_ratio, (int, float))
            or not math.isfinite(float(baseline_ratio))
            or not (0.0 < float(baseline_ratio) < 1.0)
        ):
            raise ValueError("baseline_ratio deve ser um numero finito entre 0 e 1.")
        eff_baseline_ratio = float(baseline_ratio)

    if not isinstance(png_bytes, (bytes, bytearray, memoryview)):
        raise ValueError("png_bytes invalido.")
    raw_bytes = bytes(png_bytes)
    if not raw_bytes:
        raise ValueError("Imagem PNG vazia.")

    np = _get_numpy()

    pdir = Path(dir_perfil)
    with get_profile_lock(pdir):
        meta = _ler_metadados(pdir)
        if _is_readonly_profile(pdir, meta):
            raise PermissionError("Perfil somente-leitura nao pode ser editado.")

        try:
            with Image.open(io.BytesIO(raw_bytes)) as im:
                if (
                    im.width <= 0
                    or im.height <= 0
                    or im.width > DIGITAL_GLYPH_MAX_SRC_DIM
                    or im.height > DIGITAL_GLYPH_MAX_SRC_DIM
                ):
                    raise ValueError(
                        f"Dimensoes do PNG invalidas ou acima do limite ({DIGITAL_GLYPH_MAX_SRC_DIM}px)."
                    )
                rgba_src = im.convert("RGBA")
                arr = np.asarray(rgba_src, dtype=np.uint8)
        except ValueError:
            raise
        except (Image.DecompressionBombError, OSError) as exc:
            raise ValueError(
                "Imagem PNG invalida ou excede os limites permitidos."
            ) from exc

        if arr.ndim != 3 or arr.shape[2] != 4 or arr.shape[0] < 1 or arr.shape[1] < 1:
            raise ValueError("Imagem RGBA invalida.")

        src_h = arr.shape[0]
        r = arr[:, :, 0].astype(np.float32)
        g = arr[:, :, 1].astype(np.float32)
        b = arr[:, :, 2].astype(np.float32)
        a = arr[:, :, 3].astype(np.float32)
        gray = 0.299 * r + 0.587 * g + 0.114 * b
        ink_strength = (a / 255.0) * ((255.0 - gray) / 255.0)

        ink_mask = ink_strength > 0.05
        if int(np.count_nonzero(ink_mask)) < 4 or float(ink_strength.max()) < 0.12:
            raise ValueError("Canvas vazio: desenhe o caractere antes de salvar.")

        p90 = float(np.percentile(ink_strength[ink_mask], 90))
        high = max(0.35, min(p90, 0.96))
        low = 0.02
        norm = np.clip((ink_strength - low) / max(1e-5, high - low), 0.0, 1.0)
        alpha_u8 = np.clip(np.rint(np.power(norm, 0.85) * 255.0), 0, 255).astype(np.uint8)

        bin_mask = alpha_u8 >= 16
        if not np.any(bin_mask):
            bin_mask = alpha_u8 > 0
        ys, xs = np.nonzero(bin_mask)
        sbx0, sbx1 = int(xs.min()), int(xs.max()) + 1
        sby0, sby1 = int(ys.min()), int(ys.max()) + 1
        alpha_crop = alpha_u8[sby0:sby1, sbx0:sbx1]

        raw_cell_h = meta.get("cell_height_px")
        try:
            target_cell_h = (
                float(raw_cell_h)
                if raw_cell_h is not None and not isinstance(raw_cell_h, bool)
                else 195.0
            )
        except (TypeError, ValueError, OverflowError):
            target_cell_h = 195.0
        if not math.isfinite(target_cell_h) or target_cell_h <= 0.0:
            target_cell_h = 195.0
        scale = target_cell_h / float(src_h)
        crop_h, crop_w = alpha_crop.shape
        if abs(scale - 1.0) > 1e-4:
            new_w = max(1, int(round(crop_w * scale)))
            new_h = max(1, int(round(crop_h * scale)))
            if new_w > DIGITAL_GLYPH_MAX_OUT_DIM or new_h > DIGITAL_GLYPH_MAX_OUT_DIM:
                raise ValueError(
                    f"Glifo redimensionado excede o limite de {DIGITAL_GLYPH_MAX_OUT_DIM}px."
                )
            orig_max = float(alpha_crop.max())
            alpha_img = Image.fromarray(alpha_crop, mode="L").resize(
                (new_w, new_h),
                resample=Image.Resampling.LANCZOS,
            )
            alpha_scaled = np.asarray(alpha_img, dtype=np.uint8).copy()
            scaled_max = float(alpha_scaled.max())
            if scaled_max > 0 and scaled_max < 0.85 * orig_max:
                gain = min(2.0, orig_max / scaled_max)
                alpha_scaled = np.clip(
                    np.rint(alpha_scaled.astype(np.float32) * gain), 0, 255
                ).astype(np.uint8)
        else:
            alpha_scaled = alpha_crop
            new_h, new_w = crop_h, crop_w
            if new_w > DIGITAL_GLYPH_MAX_OUT_DIM or new_h > DIGITAL_GLYPH_MAX_OUT_DIM:
                raise ValueError(
                    f"Glifo excede o limite de {DIGITAL_GLYPH_MAX_OUT_DIM}px."
                )

        pad = 2
        out_h = new_h + 2 * pad
        out_w = new_w + 2 * pad
        rgba_out = np.zeros((out_h, out_w, 4), dtype=np.uint8)
        rgba_out[pad : pad + new_h, pad : pad + new_w, 3] = alpha_scaled

        y_baseline_src = eff_baseline_ratio * float(src_h)
        baseline_offset = round((y_baseline_src - float(sby0)) * scale + float(pad), 2)

        unicode_code = f"U+{ord(caractere):04X}"
        glifos_meta = meta.get("glifos")
        if not isinstance(glifos_meta, dict):
            glifos_meta = {}
            meta["glifos"] = glifos_meta

        existentes = glifos_meta.get(caractere)
        if not isinstance(existentes, list):
            existentes = []
            glifos_meta[caractere] = existentes

        var_idx = _next_variation_index(pdir, unicode_code, existentes)
        rel_file = f"{unicode_code}/{var_idx}.png"
        out_path = pdir / rel_file

        buf = io.BytesIO()
        Image.fromarray(rgba_out, mode="RGBA").save(buf, format="PNG")
        _atomic_write_bytes(out_path, buf.getvalue())

        novo_item: dict[str, Any] = {
            "variacao": var_idx,
            "unicode": unicode_code,
            "arquivo": rel_file,
            "largura": int(out_w),
            "altura": int(out_h),
            "baseline_offset": baseline_offset,
            "alinhamento": alinhamento,
        }
        existentes.append(novo_item)
        existentes.sort(key=lambda item: int(item.get("variacao", 0)))

        try:
            _salvar_metadados(pdir, meta)
        except Exception:
            try:
                if out_path.is_file():
                    out_path.unlink()
            except OSError:
                pass
            raise

        novo_index = next(
            (i for i, item in enumerate(existentes) if item.get("variacao") == var_idx),
            len(existentes) - 1,
        )
        preview_url = _encode_glyph_preview(out_path)

    return {
        "char": caractere,
        "label": _glyph_label(caractere),
        "unicode": unicode_code,
        "index": novo_index,
        "variacao": var_idx,
        "arquivo": rel_file,
        "largura": int(out_w),
        "altura": int(out_h),
        "baseline_offset": baseline_offset,
        "alinhamento": alinhamento,
        "total_variacoes_char": len(existentes),
        "preview_data_url": preview_url,
    }
