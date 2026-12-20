from __future__ import annotations

import json
import re
from pathlib import Path


def _extract_i18n_dictionaries(i18n_path: Path) -> dict[str, dict[str, str]]:
    locales_dir = i18n_path.parent / "locales"
    languages = ("pt-BR", "en", "es", "ru", "fr")
    dictionaries = {}

    for language in languages:
        text = (locales_dir / f"{language}.js").read_text(encoding="utf-8")
        match = re.search(
            r"export\s+default\s*(\{.*\})\s*;\s*$",
            text,
            flags=re.DOTALL,
        )
        assert match is not None, f"Objeto de traduções não encontrado: {language}"
        normalized = re.sub(r",(\s*[}\]])", r"\1", match.group(1))
        dictionaries[language] = json.loads(normalized)

    return dictionaries
