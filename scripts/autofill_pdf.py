"""CLI offline para deteccao de regioes em PDFs, mapa Set-of-Mark e preenchimento em lote."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT_DIR / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from handwrite.profiles import atomic_write_json, reject_unc_path  # noqa: E402
from handwrite.projects import load_project  # noqa: E402
from handwrite.region_detect import (  # noqa: E402
    apply_answers_to_project,
    detect_pdf_regions,
    render_annotated_pages,
)
from handwrite.renderer_pdf_regions import renderizar_lista_pdf_regioes  # noqa: E402


def parse_pages_spec(spec: str, page_count: int | None = None) -> list[int]:
    """Converte especificacao 1-indexed (ex.: '1,3-4') para indices 0-based ordenados."""
    raw = str(spec or "").strip()
    if not raw:
        raise ValueError("Especificacao de paginas vazia.")

    indices: set[int] = set()
    for token in raw.split(","):
        part = token.strip()
        if not part:
            continue
        if "-" in part:
            pieces = part.split("-")
            if len(pieces) != 2:
                raise ValueError(f"Intervalo de paginas invalido: {part!r}")
            try:
                start = int(pieces[0].strip())
                end = int(pieces[1].strip())
            except ValueError as exc:
                raise ValueError(f"Intervalo de paginas invalido: {part!r}") from exc
            if start < 1 or end < start:
                raise ValueError(f"Intervalo de paginas invalido: {part!r}")
            for p_num in range(start, end + 1):
                indices.add(p_num - 1)
        else:
            try:
                p_num = int(part)
            except ValueError as exc:
                raise ValueError(f"Numero de pagina invalido: {part!r}") from exc
            if p_num < 1:
                raise ValueError(f"Numero de pagina deve ser >= 1: {p_num}")
            indices.add(p_num - 1)

    if not indices:
        raise ValueError(f"Nenhuma pagina valida em: {spec!r}")
    ordered = sorted(indices)
    if page_count is not None:
        for idx in ordered:
            if idx < 0 or idx >= page_count:
                raise IndexError(
                    f"Pagina {idx + 1} fora do intervalo (total: {page_count})."
                )
    return ordered


def _cmd_detect(args: argparse.Namespace) -> int:
    pdf_path = Path(reject_unc_path(args.pdf, "Caminho do PDF")).resolve()
    out_dir = Path(reject_unc_path(args.out_dir, "Diretorio de saida"))
    pages = parse_pages_spec(args.pages) if args.pages else None

    result = detect_pdf_regions(
        pdf_path,
        pages=pages,
        dpi=args.dpi,
        include_acroform=not args.no_acroform,
        include_tables=not args.no_tables,
        include_lines=not args.no_lines,
    )

    out_dir.mkdir(parents=True, exist_ok=True)
    slots_path = out_dir / "slots.json"
    atomic_write_json(slots_path, result)

    template = {str(reg["id"]): "" for reg in result["regions"]}
    template_path = out_dir / "answers_template.json"
    atomic_write_json(template_path, template)

    annotated_dir = out_dir / "annotated"
    annotated_paths = render_annotated_pages(
        pdf_path,
        result,
        annotated_dir,
        dpi=args.dpi,
        pages=result["detected_pages"],
    )

    print(
        f"Detectadas {len(result['regions'])} regioes em "
        f"{len(result['detected_pages'])} pagina(s)."
    )
    print(f"Slots: {slots_path}")
    print(f"Template: {template_path}")
    print(f"Anotadas: {annotated_dir} ({len(annotated_paths)} arquivo(s))")
    return 0


def _carregar_origem_apply(
    source_path: Path,
    pdf_override: str | None,
) -> tuple[Path, list[dict[str, Any]], dict[str, Any] | None]:
    if source_path.suffix.lower() == ".hwpy":
        base_state = load_project(source_path)
        regions = list(base_state.get("regions") or [])
        pdf_doc = base_state.get("pdf_document") or {}
        pdf_str = pdf_override or pdf_doc.get("path")
        if not pdf_str:
            raise ValueError(
                "O projeto .hwpy nao possui pdf_document.path; informe --pdf."
            )
        return Path(reject_unc_path(pdf_str, "Caminho do PDF")), regions, base_state

    try:
        data = json.loads(source_path.read_text(encoding="utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"Arquivo slots.json invalido: {exc}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("regions"), list):
        raise ValueError("O arquivo slots.json deve conter a lista 'regions'.")
    pdf_str = pdf_override or data.get("pdf_path")
    if not pdf_str:
        raise ValueError("slots.json nao possui 'pdf_path'; informe --pdf.")
    return Path(reject_unc_path(pdf_str, "Caminho do PDF")), list(data["regions"]), None


def _cmd_apply(args: argparse.Namespace) -> int:
    source_path = Path(reject_unc_path(args.source, "Arquivo slots ou projeto .hwpy"))
    if not source_path.is_file():
        raise FileNotFoundError(f"Arquivo nao encontrado: {source_path}")

    pdf_path, regions, base_state = _carregar_origem_apply(source_path, args.pdf)

    summary = apply_answers_to_project(
        pdf_path,
        regions,
        args.answers,
        args.profile,
        args.out,
        auto_fit=not args.no_autofit,
        base_state=base_state,
        base_dir=args.base_dir,
        embed_pdf=bool(args.embed_pdf),
        seed=args.seed,
    )

    print(
        f"Aplicadas {summary['filled_count']}/{summary['total_regions']} regioes "
        f"com perfil '{summary['profile']}'."
    )
    print(f"Projeto salvo: {summary['output_hwpy']}")

    export_overflow: list[str] = []
    if args.export_pdf:
        loaded = load_project(summary["output_hwpy"])
        render_res = renderizar_lista_pdf_regioes(
            documento=summary["pdf_path"],
            regioes=loaded["regions"],
            dir_glifos=summary["profile_dir"],
            cor_hex=loaded["cor_padrao"],
            escala=loaded["escala"],
            espacamento=loaded["espacamento"],
            ritmo_humano=loaded["ritmo_humano"],
            micro_variacao=loaded["micro_variacao"],
            usar_latex=loaded["latex"],
            modo_escaneado=loaded["modo_escaneado"],
            centralizar_equacoes=loaded["centralizar_equacoes"],
            seed=loaded["seed"],
            dpi=args.dpi,
            saida_pdf=args.export_pdf,
            retornar_paginas=False,
            page_size_preset=loaded["page_size_preset"],
            page_width_mm=loaded["page_width_mm"],
            page_height_mm=loaded["page_height_mm"],
            page_orientation=loaded["page_orientation"],
            page_fit_mode=loaded["page_fit_mode"],
            export_quality=loaded["export_quality"],
            scan_effect_scope=loaded["scan_effect_scope"],
            page_adjustments=loaded["page_adjustments"],
        )
        for pg in render_res.get("pages", ()):
            pg.close()
        export_overflow = list(render_res.get("overflow_ids") or [])
        print(f"PDF exportado: {render_res['pdf']}")

    all_overflow = sorted(set(summary["overflow_ids"]) | set(export_overflow))
    if all_overflow:
        print(f"AVISO overflow_ids: {', '.join(all_overflow)}")
    else:
        print("overflow_ids: nenhum")
    return 0


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Deteccao offline e preenchimento em lote de PDFs no handwrite-py."
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_det = sub.add_parser(
        "detect",
        help="Detecta regioes editaveis e gera slots.json, PNGs anotados e template.",
    )
    p_det.add_argument("pdf", help="Caminho do arquivo PDF de entrada.")
    p_det.add_argument("--out-dir", required=True, help="Diretorio de saida.")
    p_det.add_argument(
        "--pages",
        default=None,
        help="Paginas 1-indexed (ex.: 1,3-4). Padrao: todas.",
    )
    p_det.add_argument("--dpi", type=int, default=150, help="DPI de rasterizacao.")
    p_det.add_argument(
        "--no-acroform", action="store_true", help="Desativa deteccao de AcroForm."
    )
    p_det.add_argument(
        "--no-tables",
        action="store_true",
        help="Desativa deteccao de celulas de tabela vazias.",
    )
    p_det.add_argument(
        "--no-lines",
        action="store_true",
        help="Desativa deteccao de blocos de linhas horizontais.",
    )

    p_app = sub.add_parser(
        "apply",
        help="Aplica respostas JSON em slots.json/.hwpy com auto-fit e gera .hwpy.",
    )
    p_app.add_argument("source", help="Caminho de slots.json ou projeto .hwpy.")
    p_app.add_argument("--answers", required=True, help="Caminho do JSON de respostas.")
    p_app.add_argument(
        "--profile", required=True, help="Nome, ID ou pasta do perfil de caligrafia."
    )
    p_app.add_argument("--out", required=True, help="Caminho do arquivo .hwpy de saida.")
    p_app.add_argument(
        "--no-autofit", action="store_true", help="Desativa auto-fit de escala em lote."
    )
    p_app.add_argument(
        "--export-pdf",
        default=None,
        help="Caminho opcional para exportar o PDF final preenchido.",
    )
    p_app.add_argument(
        "--pdf",
        default=None,
        help="Caminho alternativo para o PDF de fundo (sobrescreve slots/.hwpy).",
    )
    p_app.add_argument(
        "--dpi", type=int, default=300, help="DPI da exportacao PDF (padrao: 300)."
    )
    p_app.add_argument("--seed", type=int, default=None, help="Seed deterministica.")
    p_app.add_argument(
        "--embed-pdf", action="store_true", help="Embute o PDF em base64 no .hwpy."
    )
    p_app.add_argument(
        "--base-dir",
        default=None,
        help="Diretorio base para resolver perfis de caligrafia.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    if args.command == "detect":
        return _cmd_detect(args)
    if args.command == "apply":
        return _cmd_apply(args)
    parser.error(f"Comando desconhecido: {args.command}")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
