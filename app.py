"""Interface desktop CustomTkinter para o handwrite-py."""

from __future__ import annotations

import os
import re
import sys
import tempfile
import threading
import tkinter as tk
import warnings
import webbrowser
from pathlib import Path
from tkinter import filedialog, messagebox

import customtkinter as ctk
import pymupdf
from PIL import Image

from extrair_glifos import extrair_glifos
from gerar_folha import gerar_folha
from handwrite.projects import limpar_texto_ia
from renderizar_texto import parse_hex_color, renderizar_paginas, renderizar_texto


def resolver_recurso(caminho_relativo: str) -> Path:
    """Resolve recursos empacotados compativel com PyInstaller (sys._MEIPASS)."""
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    return base / caminho_relativo


def diretorio_app() -> Path:
    """Retorna o diretorio gravavel base do app (executavel ou script)."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def abrir_arquivo_sistema(caminho: Path) -> None:
    """Abre um arquivo no visualizador padrao do sistema operacional."""
    if not caminho.exists():
        messagebox.showwarning("Arquivo nao encontrado", f"Nao encontrado:\n{caminho}")
        return
    if hasattr(os, "startfile"):
        os.startfile(str(caminho))
    else:
        webbrowser.open(caminho.resolve().as_uri())


_PRESETS_PAUTA: dict[str, tuple[bool, float | None]] = {
    "Pauta Compacta (6 mm)": (True, 6.0),
    "Pauta Universitária (7 mm)": (True, 7.0),
    "Pauta Almaço (8 mm)": (True, 8.0),
    "Pauta Larga (10 mm)": (True, 10.0),
    "Sem pauta": (False, 8.0),
    "Folha personalizada (PDF/Img)": (False, None),
}


class HandwriteApp(ctk.CTk):
    """Janela principal do HandwritePy com 3 abas."""

    def __init__(self) -> None:
        super().__init__()
        ctk.set_appearance_mode("System")
        ctk.set_default_color_theme("blue")

        self.title("HandwritePy — Caligrafia PT-BR")
        self.geometry("1160x760")
        self.minsize(960, 660)

        self._base_dir = diretorio_app()
        self._ultimo_pdf_guia: Path | None = None
        self._ultimo_pdf_exportado: Path | None = None
        self._import_modo: str = ""
        self._import_pdf: Path | None = None
        self._import_imagens: list[Path] = []
        self._preview_ctk_img: ctk.CTkImage | None = None
        self._cor_padrao: str = "#141414"
        self._atualizando_cor_var: bool = False
        self._hex_aplicado_na_selecao: bool = False
        self._fundo_personalizado: Path | None = None

        self._construir_layout()

    def _construir_layout(self) -> None:
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)

        # Barra superior
        top_bar = ctk.CTkFrame(self, corner_radius=0, height=46)
        top_bar.grid(row=0, column=0, sticky="ew")
        top_bar.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            top_bar,
            text="HandwritePy",
            font=ctk.CTkFont(size=18, weight="bold"),
        ).grid(row=0, column=0, padx=16, pady=10, sticky="w")

        tema_frame = ctk.CTkFrame(top_bar, fg_color="transparent")
        tema_frame.grid(row=0, column=1, padx=16, pady=6, sticky="e")
        ctk.CTkLabel(tema_frame, text="Tema:").pack(side="left", padx=(0, 6))
        self._tema_menu = ctk.CTkOptionMenu(
            tema_frame,
            values=["Sistema", "Escuro", "Claro"],
            command=self._mudar_tema,
            width=110,
        )
        self._tema_menu.set("Sistema")
        self._tema_menu.pack(side="left")

        # Abas principais
        self._tabs = ctk.CTkTabview(self)
        self._tabs.grid(row=1, column=0, padx=14, pady=(8, 14), sticky="nsew")

        tab1 = self._tabs.add("Gerar Folha-Guia")
        tab2 = self._tabs.add("Importar Caligrafia")
        tab3 = self._tabs.add("Escrever e Exportar")

        self._montar_aba_gerar(tab1)
        self._montar_aba_importar(tab2)
        self._montar_aba_escrever(tab3)

    def _mudar_tema(self, escolha: str) -> None:
        mapa = {"Sistema": "System", "Escuro": "Dark", "Claro": "Light"}
        ctk.set_appearance_mode(mapa.get(escolha, "System"))
        self.after(20, self._atualizar_cores_editor_tema)

    # ------------------------------------------------------------------
    # Aba 1 — Gerar Folha-Guia
    # ------------------------------------------------------------------
    def _tipo_folha_selecionado(self) -> str:
        mapa = {
            "Texto Padrão PT-BR": "texto",
            "Matemática e Física": "matematica",
        }
        return mapa.get(self._var_tipo_folha.get(), "texto")

    def _nomes_padrao_folha(self, tipo: str) -> tuple[str, str]:
        if tipo == "matematica":
            return "folha_guia_matematica.pdf", "layout_matematica.json"
        return "folha_guia_texto.pdf", "layout_texto.json"

    def _montar_aba_gerar(self, tab: ctk.CTkFrame) -> None:
        tab.grid_columnconfigure(0, weight=1)

        card = ctk.CTkFrame(tab)
        card.grid(row=0, column=0, padx=24, pady=24, sticky="new")
        card.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(
            card,
            text="Configuracao da Folha-Guia A4",
            font=ctk.CTkFont(size=16, weight="bold"),
        ).grid(row=0, column=0, columnspan=3, padx=18, pady=(18, 12), sticky="w")

        ctk.CTkLabel(card, text="Tipo de folha:").grid(
            row=1, column=0, padx=18, pady=8, sticky="w"
        )
        self._var_tipo_folha = tk.StringVar(value="Texto Padrão PT-BR")
        ctk.CTkOptionMenu(
            card,
            values=["Texto Padrão PT-BR", "Matemática e Física"],
            variable=self._var_tipo_folha,
            width=220,
        ).grid(row=1, column=1, padx=8, pady=8, sticky="w")

        ctk.CTkLabel(card, text="Variacoes por caractere:").grid(
            row=2, column=0, padx=18, pady=8, sticky="w"
        )
        self._var_variacoes = tk.StringVar(value="3")
        ctk.CTkEntry(card, textvariable=self._var_variacoes, width=100).grid(
            row=2, column=1, padx=8, pady=8, sticky="w"
        )

        ctk.CTkLabel(card, text="Pasta de saida:").grid(
            row=3, column=0, padx=18, pady=8, sticky="w"
        )
        default_saida = self._base_dir / "saida"
        self._var_saida_guia = tk.StringVar(value=str(default_saida))
        ctk.CTkEntry(card, textvariable=self._var_saida_guia).grid(
            row=3, column=1, padx=8, pady=8, sticky="ew"
        )
        ctk.CTkButton(
            card,
            text="Escolher...",
            width=110,
            command=self._escolher_pasta_saida_guia,
        ).grid(row=3, column=2, padx=(8, 18), pady=8)

        botoes = ctk.CTkFrame(card, fg_color="transparent")
        botoes.grid(row=4, column=0, columnspan=3, padx=18, pady=(16, 10), sticky="w")

        self._btn_gerar_guia = ctk.CTkButton(
            botoes,
            text="Gerar Folha-Guia (PDF + layout.json)",
            command=self._iniciar_gerar_folha,
            height=38,
        )
        self._btn_gerar_guia.pack(side="left", padx=(0, 12))

        for nome_cand in ("folha_guia_texto.pdf", "folha_guia_matematica.pdf", "folha_guia.pdf"):
            pdf_cand = default_saida / nome_cand
            if pdf_cand.is_file():
                self._ultimo_pdf_guia = pdf_cand
                break

        self._btn_abrir_pdf_guia = ctk.CTkButton(
            botoes,
            text="Abrir PDF",
            command=lambda: abrir_arquivo_sistema(
                self._ultimo_pdf_guia
                or Path(self._var_saida_guia.get())
                / self._nomes_padrao_folha(self._tipo_folha_selecionado())[0]
            ),
            state="normal" if self._ultimo_pdf_guia else "disabled",
            height=38,
            fg_color="transparent",
            border_width=1,
        )
        self._btn_abrir_pdf_guia.pack(side="left")

        self._lbl_status_guia = ctk.CTkLabel(
            card,
            text="Pronto para gerar a folha-guia.",
            anchor="w",
            justify="left",
        )
        self._lbl_status_guia.grid(
            row=5, column=0, columnspan=3, padx=18, pady=(6, 18), sticky="ew"
        )

    def _escolher_pasta_saida_guia(self) -> None:
        pasta = filedialog.askdirectory(
            title="Escolher pasta de saida",
            initialdir=self._var_saida_guia.get() or str(self._base_dir),
        )
        if pasta:
            self._var_saida_guia.set(pasta)

    def _iniciar_gerar_folha(self) -> None:
        try:
            variacoes = int(self._var_variacoes.get().strip())
            if variacoes < 1:
                raise ValueError
        except ValueError:
            messagebox.showerror(
                "Valor invalido",
                "Informe um numero inteiro >= 1 para as variacoes.",
            )
            return

        tipo = self._tipo_folha_selecionado()
        pdf_nome, layout_nome = self._nomes_padrao_folha(tipo)
        saida_dir = Path(self._var_saida_guia.get().strip() or (self._base_dir / "saida"))
        pdf_path = saida_dir / pdf_nome
        layout_path = saida_dir / layout_nome

        self._btn_gerar_guia.configure(state="disabled")
        self._lbl_status_guia.configure(text="Gerando folha-guia...")

        def worker() -> None:
            try:
                layout = gerar_folha(
                    pdf_path=pdf_path,
                    layout_path=layout_path,
                    variacoes=variacoes,
                    tipo=tipo,
                )
            except Exception as exc:
                self.after(0, lambda e=exc: self._ao_erro_gerar_folha(e))
                return
            self.after(0, lambda: self._ao_concluir_gerar_folha(pdf_path, layout_path, layout))

        threading.Thread(target=worker, daemon=True).start()

    def _ao_erro_gerar_folha(self, exc: Exception) -> None:
        self._btn_gerar_guia.configure(state="normal")
        self._lbl_status_guia.configure(text=f"Erro: {exc}")
        messagebox.showerror("Erro ao gerar folha-guia", str(exc))

    def _ao_concluir_gerar_folha(
        self, pdf_path: Path, layout_path: Path, layout: dict
    ) -> None:
        self._btn_gerar_guia.configure(state="normal")
        self._ultimo_pdf_guia = pdf_path
        self._btn_abrir_pdf_guia.configure(state="normal")
        self._var_layout_import.set(str(layout_path))
        self._lbl_status_guia.configure(
            text=(
                f"Concluido: {layout['num_pages']} pagina(s), "
                f"{len(layout['cells'])} celulas salvas em {pdf_path}"
            )
        )

    # ------------------------------------------------------------------
    # Aba 2 — Importar Caligrafia
    # ------------------------------------------------------------------
    def _montar_aba_importar(self, tab: ctk.CTkFrame) -> None:
        tab.grid_columnconfigure(0, weight=1)

        card = ctk.CTkFrame(tab)
        card.grid(row=0, column=0, padx=24, pady=24, sticky="new")
        card.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(
            card,
            text="Importar Folha Preenchida e Extrair Glifos",
            font=ctk.CTkFont(size=16, weight="bold"),
        ).grid(row=0, column=0, columnspan=3, padx=18, pady=(18, 12), sticky="w")

        ctk.CTkLabel(card, text="Entrada escaneada:").grid(
            row=1, column=0, padx=18, pady=8, sticky="w"
        )
        origem_btns = ctk.CTkFrame(card, fg_color="transparent")
        origem_btns.grid(row=1, column=1, columnspan=2, padx=8, pady=8, sticky="w")

        ctk.CTkButton(
            origem_btns,
            text="Selecionar PDF escaneado...",
            command=self._selecionar_pdf_escaneado,
        ).pack(side="left", padx=(0, 10))
        ctk.CTkButton(
            origem_btns,
            text="Selecionar Imagens (PNG/JPG)...",
            command=self._selecionar_imagens_escaneadas,
        ).pack(side="left")

        self._lbl_origem_import = ctk.CTkLabel(
            card,
            text="Nenhum arquivo selecionado.",
            anchor="w",
            justify="left",
        )
        self._lbl_origem_import.grid(
            row=2, column=1, columnspan=2, padx=8, pady=(0, 8), sticky="ew"
        )

        ctk.CTkLabel(card, text="Arquivo layout.json:").grid(
            row=3, column=0, padx=18, pady=8, sticky="w"
        )
        self._var_layout_import = tk.StringVar(
            value=str(self._base_dir / "saida" / "layout.json")
        )
        ctk.CTkEntry(card, textvariable=self._var_layout_import).grid(
            row=3, column=1, padx=8, pady=8, sticky="ew"
        )
        ctk.CTkButton(
            card,
            text="Escolher...",
            width=110,
            command=self._escolher_layout_json,
        ).grid(row=3, column=2, padx=(8, 18), pady=8)

        ctk.CTkLabel(card, text="Pasta de destino (glifos):").grid(
            row=4, column=0, padx=18, pady=8, sticky="w"
        )
        self._var_destino_glifos = tk.StringVar(value=str(self._base_dir / "glifos"))
        ctk.CTkEntry(card, textvariable=self._var_destino_glifos).grid(
            row=4, column=1, padx=8, pady=8, sticky="ew"
        )
        ctk.CTkButton(
            card,
            text="Escolher...",
            width=110,
            command=self._escolher_pasta_destino_glifos,
        ).grid(row=4, column=2, padx=(8, 18), pady=8)

        self._var_acumular = tk.BooleanVar(value=True)
        ctk.CTkCheckBox(
            card,
            text="Acumular variações (manter glifos já existentes)",
            variable=self._var_acumular,
        ).grid(row=5, column=0, columnspan=3, padx=18, pady=(8, 4), sticky="w")

        self._btn_extrair = ctk.CTkButton(
            card,
            text="Extrair Glifos",
            command=self._iniciar_extracao,
            height=38,
        )
        self._btn_extrair.grid(row=6, column=0, padx=18, pady=(12, 8), sticky="w")

        self._prog_import = ctk.CTkProgressBar(card, mode="indeterminate")
        self._prog_import.grid(
            row=7, column=0, columnspan=3, padx=18, pady=(4, 6), sticky="ew"
        )
        self._prog_import.set(0)

        self._lbl_status_import = ctk.CTkLabel(
            card,
            text="Selecione um PDF escaneado ou as imagens ordenadas das paginas.",
            anchor="w",
            justify="left",
        )
        self._lbl_status_import.grid(
            row=8, column=0, columnspan=3, padx=18, pady=(4, 18), sticky="ew"
        )

    def _selecionar_pdf_escaneado(self) -> None:
        arquivo = filedialog.askopenfilename(
            title="Selecionar PDF escaneado",
            filetypes=[("Arquivos PDF", "*.pdf")],
        )
        if arquivo:
            self._import_modo = "pdf"
            self._import_pdf = Path(arquivo)
            self._import_imagens = []
            self._lbl_origem_import.configure(text=f"PDF: {self._import_pdf.name}")

    def _selecionar_imagens_escaneadas(self) -> None:
        arquivos = filedialog.askopenfilenames(
            title="Selecionar imagens ordenadas das paginas",
            filetypes=[("Imagens", "*.png;*.jpg;*.jpeg;*.bmp;*.tif;*.tiff")],
        )
        if arquivos:
            self._import_modo = "imagens"
            self._import_pdf = None
            self._import_imagens = [Path(a) for a in arquivos]
            nomes = ", ".join(p.name for p in self._import_imagens[:3])
            if len(self._import_imagens) > 3:
                nomes += f" (+{len(self._import_imagens) - 3})"
            self._lbl_origem_import.configure(
                text=f"{len(self._import_imagens)} imagem(ns): {nomes}"
            )

    def _escolher_layout_json(self) -> None:
        arquivo = filedialog.askopenfilename(
            title="Selecionar layout.json",
            filetypes=[("JSON", "*.json")],
        )
        if arquivo:
            self._var_layout_import.set(arquivo)

    def _escolher_pasta_destino_glifos(self) -> None:
        pasta = filedialog.askdirectory(
            title="Escolher pasta de destino dos glifos",
            initialdir=self._var_destino_glifos.get() or str(self._base_dir),
        )
        if pasta:
            self._var_destino_glifos.set(pasta)

    def _iniciar_extracao(self) -> None:
        if self._import_modo == "pdf" and self._import_pdf is not None:
            if not self._import_pdf.is_file():
                messagebox.showerror("Arquivo ausente", f"PDF nao encontrado:\n{self._import_pdf}")
                return
        elif self._import_modo == "imagens" and self._import_imagens:
            pass
        else:
            messagebox.showwarning(
                "Entrada necessaria",
                "Selecione um PDF escaneado ou imagens PNG/JPG antes de extrair.",
            )
            return

        layout_path = Path(self._var_layout_import.get().strip())
        if not layout_path.is_file():
            messagebox.showerror("Layout ausente", f"layout.json nao encontrado:\n{layout_path}")
            return

        saida_glifos = Path(
            self._var_destino_glifos.get().strip() or (self._base_dir / "glifos")
        )
        modo = self._import_modo
        pdf_origem = self._import_pdf
        imagens_origem = list(self._import_imagens)
        acumular = bool(self._var_acumular.get())

        self._btn_extrair.configure(state="disabled")
        self._prog_import.start()
        self._lbl_status_import.configure(text="Processando paginas e extraindo glifos...")

        def worker() -> None:
            try:
                if modo == "pdf" and pdf_origem is not None:
                    with tempfile.TemporaryDirectory(prefix="handwrite_scan_") as tmp_dir:
                        tmp_path = Path(tmp_dir)
                        pngs: list[Path] = []
                        with pymupdf.open(str(pdf_origem)) as doc:
                            total_pags = len(doc)
                            for idx, page in enumerate(doc):
                                self.after(
                                    0,
                                    lambda i=idx, t=total_pags: self._lbl_status_import.configure(
                                        text=f"Convertendo PDF para PNG 300 DPI ({i + 1}/{t})..."
                                    ),
                                )
                                img_out = tmp_path / f"pagina_{idx + 1:03d}.png"
                                pix = page.get_pixmap(dpi=300)
                                pix.save(str(img_out))
                                pngs.append(img_out)
                        self.after(
                            0,
                            lambda: self._lbl_status_import.configure(
                                text="Detectando fiduciais e extraindo glifos..."
                            ),
                        )
                        metadados = extrair_glifos(
                            imagens=pngs,
                            layout_path=layout_path,
                            saida_dir=saida_glifos,
                            acumular=acumular,
                        )
                else:
                    metadados = extrair_glifos(
                        imagens=imagens_origem,
                        layout_path=layout_path,
                        saida_dir=saida_glifos,
                        acumular=acumular,
                    )
            except Exception as exc:
                self.after(0, lambda e=exc: self._ao_erro_extracao(e))
                return

            self.after(0, lambda: self._ao_concluir_extracao(saida_glifos, metadados))

        threading.Thread(target=worker, daemon=True).start()

    def _ao_erro_extracao(self, exc: Exception) -> None:
        self._prog_import.stop()
        self._prog_import.set(0)
        self._btn_extrair.configure(state="normal")
        self._lbl_status_import.configure(text=f"Erro: {exc}")
        messagebox.showerror("Erro na extracao de glifos", str(exc))

    def _ao_concluir_extracao(self, saida_glifos: Path, metadados: dict) -> None:
        self._prog_import.stop()
        self._prog_import.set(1)
        self._btn_extrair.configure(state="normal")

        glifos_dict = metadados.get("glifos", {})
        total_chars = len(glifos_dict)
        total_variacoes = sum(len(v) for v in glifos_dict.values())
        self._var_glifos_escrever.set(str(saida_glifos))
        self._lbl_status_import.configure(
            text=(
                f"Concluido: {total_variacoes} glifos extraidos "
                f"({total_chars} caracteres unicos) em {saida_glifos}"
            )
        )

    # ------------------------------------------------------------------
    # Aba 3 — Escrever e Exportar
    # ------------------------------------------------------------------
    def _montar_aba_escrever(self, tab: ctk.CTkFrame) -> None:
        tab.grid_columnconfigure(0, weight=3)
        tab.grid_columnconfigure(1, weight=2)
        tab.grid_rowconfigure(0, weight=1)

        left = ctk.CTkFrame(tab)
        left.grid(row=0, column=0, padx=(10, 8), pady=10, sticky="nsew")
        left.grid_columnconfigure(0, weight=1)
        left.grid_rowconfigure(2, weight=1)

        # Pasta de glifos
        glifos_row = ctk.CTkFrame(left, fg_color="transparent")
        glifos_row.grid(row=0, column=0, padx=14, pady=(14, 6), sticky="ew")
        glifos_row.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(glifos_row, text="Pasta de glifos:").grid(
            row=0, column=0, padx=(0, 8), sticky="w"
        )
        self._var_glifos_escrever = tk.StringVar(value=str(self._base_dir / "glifos"))
        ctk.CTkEntry(glifos_row, textvariable=self._var_glifos_escrever).grid(
            row=0, column=1, sticky="ew"
        )
        ctk.CTkButton(
            glifos_row,
            text="Escolher...",
            width=100,
            command=self._escolher_pasta_glifos_escrever,
        ).grid(row=0, column=2, padx=(8, 0))

        # Cabecalho do editor + Limpar texto de IA + Carregar .txt
        txt_header = ctk.CTkFrame(left, fg_color="transparent")
        txt_header.grid(row=1, column=0, padx=14, pady=(6, 4), sticky="ew")
        txt_header.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(
            txt_header,
            text="Texto para renderizar:",
            font=ctk.CTkFont(weight="bold"),
        ).grid(row=0, column=0, sticky="w")
        header_btns = ctk.CTkFrame(txt_header, fg_color="transparent")
        header_btns.grid(row=0, column=1, sticky="e")
        ctk.CTkButton(
            header_btns,
            text="Limpar texto de IA",
            width=140,
            command=self._limpar_texto_ia,
            fg_color="transparent",
            border_width=1,
        ).pack(side="left", padx=(0, 8))
        ctk.CTkButton(
            header_btns,
            text="Carregar .txt",
            width=120,
            command=self._carregar_txt,
        ).pack(side="left")

        self._textbox = ctk.CTkTextbox(left, wrap="word", font=ctk.CTkFont(size=14))
        self._textbox.grid(row=2, column=0, padx=14, pady=4, sticky="nsew")
        tk_text = self._textbox._textbox
        tk_text.configure(
            undo=True,
            autoseparators=True,
            maxundo=-1,
            exportselection=False,
        )
        try:
            largura_tab = max(
                16, int(tk_text.tk.call("font", "measure", tk_text.cget("font"), "    "))
            )
            tk_text.configure(tabs=(largura_tab,), tabstyle="wordprocessor")
        except tk.TclError:
            pass
        tk_text.bind("<Tab>", self._inserir_tab)
        tk_text.bind("<Control-z>", self._desfazer_texto)
        tk_text.bind("<Control-Z>", self._ao_ctrl_z_maiusculo)
        tk_text.bind("<Control-Shift-z>", self._refazer_texto)
        tk_text.bind("<Control-Shift-Z>", self._refazer_texto)
        tk_text.bind("<Control-y>", self._refazer_texto)
        tk_text.bind("<Control-Y>", self._refazer_texto)

        # Controles de estilo
        controles = ctk.CTkFrame(left, fg_color="transparent")
        controles.grid(row=3, column=0, padx=14, pady=(8, 6), sticky="ew")
        controles.grid_columnconfigure(1, weight=1)

        # Cor da caneta
        ctk.CTkLabel(controles, text="Cor da caneta:").grid(
            row=0, column=0, padx=(0, 10), pady=6, sticky="nw"
        )
        cor_container = ctk.CTkFrame(controles, fg_color="transparent")
        cor_container.grid(row=0, column=1, pady=4, sticky="w")

        cor_row_btns = ctk.CTkFrame(cor_container, fg_color="transparent")
        cor_row_btns.pack(anchor="w")

        self._var_cor = tk.StringVar(value=self._cor_padrao)
        for nome, codigo in (
            ("Preta", "#141414"),
            ("Azul", "#1D4ED8"),
            ("Vermelha", "#B91C1C"),
        ):
            ctk.CTkButton(
                cor_row_btns,
                text=nome,
                width=74,
                height=28,
                command=lambda c=codigo: self._definir_cor(c),
            ).pack(side="left", padx=(0, 6))

        ctk.CTkButton(
            cor_row_btns,
            text="Limpar cores",
            width=102,
            height=28,
            command=self._limpar_cores,
            fg_color="transparent",
            border_width=1,
        ).pack(side="left", padx=(2, 0))

        cor_row_hex = ctk.CTkFrame(cor_container, fg_color="transparent")
        cor_row_hex.pack(anchor="w", pady=(6, 0))

        self._entry_cor = ctk.CTkEntry(cor_row_hex, textvariable=self._var_cor, width=90)
        self._entry_cor.pack(side="left", padx=(0, 8))
        self._entry_cor.bind("<Return>", self._aplicar_cor_hex)
        self._swatch_cor = ctk.CTkFrame(
            cor_row_hex, width=26, height=26, fg_color=self._cor_padrao, corner_radius=6
        )
        self._swatch_cor.pack(side="left", padx=(0, 8))
        ctk.CTkButton(
            cor_row_hex,
            text="Aplicar",
            width=72,
            height=28,
            command=self._aplicar_cor_hex,
        ).pack(side="left")
        self._var_cor.trace_add("write", lambda *_: self._ao_editar_var_cor())

        # Escala
        ctk.CTkLabel(controles, text="Tamanho da letra:").grid(
            row=1, column=0, padx=(0, 10), pady=6, sticky="w"
        )
        escala_row = ctk.CTkFrame(controles, fg_color="transparent")
        escala_row.grid(row=1, column=1, pady=6, sticky="ew")
        escala_row.grid_columnconfigure(0, weight=1)
        self._lbl_escala_val = ctk.CTkLabel(escala_row, text="0.68", width=46)
        self._slider_escala = ctk.CTkSlider(
            escala_row,
            from_=0.35,
            to=1.10,
            number_of_steps=75,
            command=lambda v: self._lbl_escala_val.configure(text=f"{v:.2f}"),
        )
        self._slider_escala.set(0.68)
        self._slider_escala.grid(row=0, column=0, sticky="ew", padx=(0, 8))
        self._lbl_escala_val.grid(row=0, column=1)

        # Espacamento
        ctk.CTkLabel(controles, text="Espacamento:").grid(
            row=2, column=0, padx=(0, 10), pady=6, sticky="w"
        )
        esp_row = ctk.CTkFrame(controles, fg_color="transparent")
        esp_row.grid(row=2, column=1, pady=6, sticky="ew")
        esp_row.grid_columnconfigure(0, weight=1)
        self._lbl_espacamento_val = ctk.CTkLabel(esp_row, text="0.85", width=46)
        self._slider_espacamento = ctk.CTkSlider(
            esp_row,
            from_=0.60,
            to=1.30,
            number_of_steps=70,
            command=lambda v: self._lbl_espacamento_val.configure(text=f"{v:.2f}"),
        )
        self._slider_espacamento.set(0.85)
        self._slider_espacamento.grid(row=0, column=0, sticky="ew", padx=(0, 8))
        self._lbl_espacamento_val.grid(row=0, column=1)

        # Papel / Pauta
        ctk.CTkLabel(controles, text="Papel / Pauta:").grid(
            row=3, column=0, padx=(0, 10), pady=6, sticky="w"
        )
        papel_row = ctk.CTkFrame(controles, fg_color="transparent")
        papel_row.grid(row=3, column=1, pady=6, sticky="ew")
        papel_row.grid_columnconfigure(2, weight=1)

        self._var_papel_pauta = tk.StringVar(value="Pauta Universitária (7 mm)")
        self._menu_papel_pauta = ctk.CTkOptionMenu(
            papel_row,
            values=list(_PRESETS_PAUTA.keys()),
            variable=self._var_papel_pauta,
            width=220,
        )
        self._menu_papel_pauta.grid(row=0, column=0, padx=(0, 8), sticky="w")

        ctk.CTkButton(
            papel_row,
            text="Escolher folha...",
            width=116,
            height=28,
            command=self._escolher_fundo_personalizado,
        ).grid(row=0, column=1, padx=(0, 8), sticky="w")

        self._lbl_fundo_nome = ctk.CTkLabel(
            papel_row,
            text="",
            anchor="w",
        )
        self._lbl_fundo_nome.grid(row=0, column=2, sticky="ew")

        # Interpretacao LaTeX e centralizacao de equacoes
        opcoes_row = ctk.CTkFrame(controles, fg_color="transparent")
        opcoes_row.grid(row=4, column=0, columnspan=2, pady=(4, 4), sticky="w")

        self._var_latex = tk.BooleanVar(value=True)
        ctk.CTkCheckBox(
            opcoes_row,
            text="Interpretar LaTeX (símbolos, índices e vetores)",
            variable=self._var_latex,
        ).pack(side="left", padx=(0, 16))

        self._var_centralizar_equacoes = tk.BooleanVar(value=True)
        ctk.CTkCheckBox(
            opcoes_row,
            text="Centralizar equações em bloco",
            variable=self._var_centralizar_equacoes,
        ).pack(side="left")

        opcoes_row2 = ctk.CTkFrame(controles, fg_color="transparent")
        opcoes_row2.grid(row=5, column=0, columnspan=2, pady=(2, 4), sticky="w")

        self._var_ritmo_humano = tk.BooleanVar(value=True)
        ctk.CTkCheckBox(
            opcoes_row2,
            text="Ritmo humano (margem e linha orgânicas)",
            variable=self._var_ritmo_humano,
        ).pack(side="left", padx=(0, 16))

        self._var_modo_escaneado = tk.BooleanVar(value=True)
        ctk.CTkCheckBox(
            opcoes_row2,
            text="Modo folha escaneada",
            variable=self._var_modo_escaneado,
        ).pack(side="left")

        # Botoes de acao
        acoes = ctk.CTkFrame(left, fg_color="transparent")
        acoes.grid(row=4, column=0, padx=14, pady=(8, 6), sticky="w")

        self._btn_preview = ctk.CTkButton(
            acoes,
            text="Pre-visualizar (Pag. 1)",
            command=self._iniciar_preview,
            height=36,
        )
        self._btn_preview.pack(side="left", padx=(0, 10))

        self._btn_exportar = ctk.CTkButton(
            acoes,
            text="Exportar PDF",
            command=self._iniciar_exportar_pdf,
            height=36,
        )
        self._btn_exportar.pack(side="left", padx=(0, 10))

        self._btn_abrir_exportado = ctk.CTkButton(
            acoes,
            text="Abrir PDF",
            command=lambda: self._ultimo_pdf_exportado
            and abrir_arquivo_sistema(self._ultimo_pdf_exportado),
            state="disabled",
            height=36,
            fg_color="transparent",
            border_width=1,
        )
        self._btn_abrir_exportado.pack(side="left")

        self._lbl_status_escrever = ctk.CTkLabel(
            left,
            text="Digite ou carregue um arquivo .txt para pre-visualizar ou exportar.",
            anchor="w",
            justify="left",
        )
        self._lbl_status_escrever.grid(
            row=5, column=0, padx=14, pady=(4, 12), sticky="ew"
        )

        # Painel direito de pre-visualizacao
        right = ctk.CTkFrame(tab)
        right.grid(row=0, column=1, padx=(8, 10), pady=10, sticky="nsew")
        right.grid_columnconfigure(0, weight=1)
        right.grid_rowconfigure(1, weight=1)

        ctk.CTkLabel(
            right,
            text="Pre-visualizacao (Pag. 1)",
            font=ctk.CTkFont(size=14, weight="bold"),
        ).grid(row=0, column=0, padx=12, pady=(12, 6), sticky="w")

        self._lbl_preview = ctk.CTkLabel(
            right,
            text="Clique em \"Pre-visualizar (Pag. 1)\"\npara visualizar a pagina A4.",
            justify="center",
        )
        self._lbl_preview.grid(row=1, column=0, padx=12, pady=12, sticky="nsew")

    def _escolher_pasta_glifos_escrever(self) -> None:
        pasta = filedialog.askdirectory(
            title="Escolher pasta de glifos",
            initialdir=self._var_glifos_escrever.get() or str(self._base_dir),
        )
        if pasta:
            self._var_glifos_escrever.set(pasta)

    def _escolher_fundo_personalizado(self) -> None:
        arquivo = filedialog.askopenfilename(
            title="Escolher folha pautada (PDF ou imagem)",
            filetypes=[
                ("PDF ou Imagens", "*.pdf;*.png;*.jpg;*.jpeg"),
                ("Arquivos PDF", "*.pdf"),
                ("Imagens PNG/JPG", "*.png;*.jpg;*.jpeg"),
            ],
        )
        if not arquivo:
            return
        caminho = Path(arquivo)
        self._fundo_personalizado = caminho
        self._var_papel_pauta.set("Folha personalizada (PDF/Img)")
        nome = caminho.name
        if len(nome) > 26:
            nome = f"{nome[:23]}..."
        self._lbl_fundo_nome.configure(text=nome)
        self._lbl_status_escrever.configure(
            text=f"Folha personalizada selecionada: {caminho.name}"
        )

    def _carregar_txt(self) -> None:
        arquivo = filedialog.askopenfilename(
            title="Carregar arquivo de texto",
            filetypes=[("Arquivos de texto", "*.txt"), ("Todos os arquivos", "*.*")],
        )
        if not arquivo:
            return
        try:
            conteudo = Path(arquivo).read_text(encoding="utf-8")
        except Exception as exc:
            messagebox.showerror("Erro ao ler .txt", str(exc))
            return
        tk_text = self._textbox._textbox
        tk_text.edit_separator()
        tk_text.configure(autoseparators=False)
        try:
            for tag in tk_text.tag_names():
                if tag.startswith("cor_"):
                    tk_text.tag_remove(tag, "1.0", "end")
            tk_text.delete("1.0", "end")
            tk_text.insert("1.0", conteudo)
        finally:
            tk_text.configure(autoseparators=True)
            tk_text.edit_separator()
        self._lbl_status_escrever.configure(text=f"Carregado: {Path(arquivo).name}")

    def _inserir_tab(self, _event: tk.Event | None = None) -> str:
        tk_text = self._textbox._textbox
        try:
            tk_text.insert("insert", "\t")
            tk_text.see("insert")
        except tk.TclError:
            pass
        return "break"

    def _desfazer_texto(self, _event: tk.Event | None = None) -> str:
        try:
            self._textbox._textbox.edit_undo()
        except tk.TclError:
            pass
        return "break"

    def _refazer_texto(self, _event: tk.Event | None = None) -> str:
        try:
            self._textbox._textbox.edit_redo()
        except tk.TclError:
            pass
        return "break"

    def _ao_ctrl_z_maiusculo(self, event: tk.Event) -> str:
        # Trata Ctrl+Shift+Z mesmo com Caps Lock ligado no Windows
        if int(getattr(event, "state", 0)) & 0x0001:
            return self._refazer_texto(event)
        return self._desfazer_texto(event)

    def _limpar_texto_ia(self) -> None:
        tk_text = self._textbox._textbox
        atual = tk_text.get("1.0", "end-1c")
        if not atual.strip():
            return
        limpo = limpar_texto_ia(atual, preservar_latex=bool(self._var_latex.get()))
        if limpo == atual:
            self._lbl_status_escrever.configure(
                text="Nenhuma formatacao de IA encontrada para limpar."
            )
            return

        tk_text.edit_separator()
        tk_text.configure(autoseparators=False)
        try:
            tk_text.delete("1.0", "end-1c")
            tk_text.insert("1.0", limpo)
        finally:
            tk_text.configure(autoseparators=True)
            tk_text.edit_separator()
        self._lbl_status_escrever.configure(
            text="Texto higienizado (Ctrl+Z para desfazer)."
        )

    def _cor_visual_editor(self, hex_norm: str) -> str:
        r, g, b = parse_hex_color(hex_norm)
        luminancia = 0.299 * r + 0.587 * g + 0.114 * b
        if ctk.get_appearance_mode() == "Dark" and luminancia < 55:
            return "#D4D4D8"
        return hex_norm

    def _atualizar_cor_texto_padrao_editor(self) -> None:
        if self._cor_padrao.upper() == "#141414":
            self._textbox.configure(text_color=("#141414", "#DCE4EE"))
        else:
            self._textbox.configure(text_color=self._cor_visual_editor(self._cor_padrao))

    def _atualizar_cores_editor_tema(self) -> None:
        self._atualizar_cor_texto_padrao_editor()
        tk_text = self._textbox._textbox
        for tag in tk_text.tag_names():
            if tag.startswith("cor_"):
                hex_norm = tag[4:].upper()
                try:
                    tk_text.tag_configure(
                        tag, foreground=self._cor_visual_editor(hex_norm)
                    )
                except ValueError:
                    pass

    def _ao_editar_var_cor(self) -> None:
        if not self._atualizando_cor_var:
            self._hex_aplicado_na_selecao = False
        self._atualizar_swatch()

    def _aplicar_cor(self, hex_cor: str, origem_entry: bool = False) -> None:
        r, g, b = parse_hex_color(hex_cor)
        hex_norm = f"#{r:02X}{g:02X}{b:02X}"
        tk_text = self._textbox._textbox
        selecao = tk_text.tag_ranges("sel")

        if selecao:
            sel_inicio, sel_fim = selecao[0], selecao[1]
            for tag in tk_text.tag_names():
                if tag.startswith("cor_"):
                    tk_text.tag_remove(tag, sel_inicio, sel_fim)
            tag_nome = f"cor_{hex_norm.lower()}"
            tk_text.tag_configure(
                tag_nome, foreground=self._cor_visual_editor(hex_norm)
            )
            tk_text.tag_add(tag_nome, sel_inicio, sel_fim)
            if origem_entry:
                self._hex_aplicado_na_selecao = True
            self._swatch_cor.configure(fg_color=hex_norm)
            self._lbl_status_escrever.configure(
                text=f"Cor {hex_norm} aplicada ao trecho selecionado."
            )
            return

        self._cor_padrao = hex_norm
        self._hex_aplicado_na_selecao = False
        self._atualizando_cor_var = True
        try:
            self._var_cor.set(hex_norm)
        finally:
            self._atualizando_cor_var = False
        self._swatch_cor.configure(fg_color=hex_norm)
        self._atualizar_cor_texto_padrao_editor()
        self._lbl_status_escrever.configure(text=f"Cor padrao definida para {hex_norm}.")

    def _definir_cor(self, hex_cor: str) -> None:
        self._aplicar_cor(hex_cor, origem_entry=False)

    def _aplicar_cor_hex(self, _event: tk.Event | None = None) -> None:
        raw = self._var_cor.get().strip()
        try:
            parse_hex_color(raw)
        except ValueError as exc:
            messagebox.showerror("Cor invalida", str(exc))
            return
        self._aplicar_cor(raw, origem_entry=True)

    def _limpar_cores(self) -> None:
        tk_text = self._textbox._textbox
        for tag in tk_text.tag_names():
            if tag.startswith("cor_"):
                tk_text.tag_remove(tag, "1.0", "end")
        self._hex_aplicado_na_selecao = False
        self._lbl_status_escrever.configure(
            text="Cores por trecho removidas; texto voltou a cor padrao."
        )

    def _extrair_segmentos_coloridos(self, cor_padrao: str) -> list[tuple[str, str]]:
        tk_text = self._textbox._textbox
        segmentos: list[tuple[str, str]] = []
        ativas: list[str] = []

        for tipo, valor, _idx in tk_text.dump("1.0", "end-1c", text=True, tag=True):
            if tipo == "tagon" and valor.startswith("cor_"):
                if valor in ativas:
                    ativas.remove(valor)
                ativas.append(valor)
            elif tipo == "tagoff" and valor.startswith("cor_"):
                if valor in ativas:
                    ativas.remove(valor)
            elif tipo == "text" and valor:
                cor_seg = ativas[-1][4:].upper() if ativas else cor_padrao
                if segmentos and segmentos[-1][1] == cor_seg:
                    segmentos[-1] = (segmentos[-1][0] + valor, cor_seg)
                else:
                    segmentos.append((valor, cor_seg))

        return segmentos

    def _atualizar_swatch(self) -> None:
        try:
            r, g, b = parse_hex_color(self._var_cor.get())
            self._swatch_cor.configure(fg_color=f"#{r:02x}{g:02x}{b:02x}")
        except ValueError:
            pass

    def _coletar_parametros_render(
        self,
    ) -> (
        tuple[
            list[tuple[str, str]],
            Path,
            bool,
            str,
            float,
            float,
            bool,
            bool,
            bool,
            bool,
            float | None,
            Path | None,
        ]
        | None
    ):
        texto = self._textbox.get("1.0", "end-1c")
        if not texto.strip():
            messagebox.showwarning("Texto vazio", "Digite ou carregue um texto antes.")
            return None

        glifos_dir = Path(self._var_glifos_escrever.get().strip() or (self._base_dir / "glifos"))
        if not (glifos_dir / "metadados.json").is_file():
            messagebox.showerror(
                "Glifos nao encontrados",
                f"metadados.json nao encontrado em:\n{glifos_dir}",
            )
            return None

        if self._hex_aplicado_na_selecao:
            cor_padrao = self._cor_padrao
        else:
            raw_cor = self._var_cor.get().strip()
            try:
                r, g, b = parse_hex_color(raw_cor)
            except ValueError as exc:
                messagebox.showerror("Cor invalida", str(exc))
                return None
            cor_padrao = f"#{r:02X}{g:02X}{b:02X}"
            self._cor_padrao = cor_padrao

        escolha_papel = self._var_papel_pauta.get()
        fundo_personalizado: Path | None = None
        if escolha_papel == "Folha personalizada (PDF/Img)":
            if self._fundo_personalizado is None or not self._fundo_personalizado.is_file():
                messagebox.showwarning(
                    "Folha personalizada",
                    "Escolha um arquivo PDF, PNG ou JPG usando 'Escolher folha...'.",
                )
                return None
            pauta = False
            pauta_mm = None
            fundo_personalizado = self._fundo_personalizado
        else:
            pauta, pauta_mm = _PRESETS_PAUTA.get(escolha_papel, (True, 7.0))

        segmentos = self._extrair_segmentos_coloridos(cor_padrao)
        escala = round(float(self._slider_escala.get()), 2)
        espacamento = round(float(self._slider_espacamento.get()), 2)
        latex = bool(self._var_latex.get())
        ritmo_humano = bool(self._var_ritmo_humano.get())
        modo_escaneado = bool(self._var_modo_escaneado.get())
        centralizar_equacoes = bool(self._var_centralizar_equacoes.get())
        return (
            segmentos,
            glifos_dir,
            pauta,
            cor_padrao,
            escala,
            espacamento,
            latex,
            ritmo_humano,
            modo_escaneado,
            centralizar_equacoes,
            pauta_mm,
            fundo_personalizado,
        )

    def _iniciar_preview(self) -> None:
        params = self._coletar_parametros_render()
        if params is None:
            return
        (
            segmentos,
            glifos_dir,
            pauta,
            cor,
            escala,
            espacamento,
            latex,
            ritmo_humano,
            modo_escaneado,
            centralizar_equacoes,
            pauta_mm,
            fundo_personalizado,
        ) = params

        self._btn_preview.configure(state="disabled")
        self._btn_exportar.configure(state="disabled")
        self._lbl_status_escrever.configure(text="Gerando pre-visualizacao...")

        def worker() -> None:
            try:
                with warnings.catch_warnings(record=True):
                    warnings.simplefilter("always")
                    paginas, ausentes = renderizar_paginas(
                        texto="",
                        glifos_dir=glifos_dir,
                        pauta=pauta,
                        cor=cor,
                        escala=escala,
                        espacamento=espacamento,
                        max_paginas=1,
                        segmentos=segmentos,
                        latex=latex,
                        ritmo_humano=ritmo_humano,
                        modo_escaneado=modo_escaneado,
                        centralizar_equacoes=centralizar_equacoes,
                        pauta_mm=pauta_mm,
                        fundo_personalizado=fundo_personalizado,
                    )
                img_rgb = paginas[0].convert("RGB")
            except Exception as exc:
                self.after(0, lambda e=exc: self._ao_erro_render(e))
                return
            self.after(0, lambda: self._ao_concluir_preview(img_rgb, ausentes))

        threading.Thread(target=worker, daemon=True).start()

    def _ao_concluir_preview(self, img_rgb: Image.Image, ausentes: list[str]) -> None:
        self._btn_preview.configure(state="normal")
        self._btn_exportar.configure(state="normal")

        max_w = max(320, self._lbl_preview.winfo_width() - 20)
        max_h = max(460, self._lbl_preview.winfo_height() - 20)
        scale = min(max_w / img_rgb.width, max_h / img_rgb.height)
        disp_w = max(1, int(round(img_rgb.width * scale)))
        disp_h = max(1, int(round(img_rgb.height * scale)))

        thumb = img_rgb.resize((disp_w, disp_h), resample=Image.Resampling.LANCZOS)
        self._preview_ctk_img = ctk.CTkImage(
            light_image=thumb,
            dark_image=thumb,
            size=(disp_w, disp_h),
        )
        self._lbl_preview.configure(image=self._preview_ctk_img, text="")

        aviso = (
            f" | Ausentes: {''.join(ausentes)}" if ausentes else ""
        )
        self._lbl_status_escrever.configure(
            text=f"Pre-visualizacao atualizada (Pag. 1){aviso}."
        )

    def _iniciar_exportar_pdf(self) -> None:
        params = self._coletar_parametros_render()
        if params is None:
            return
        (
            segmentos,
            glifos_dir,
            pauta,
            cor,
            escala,
            espacamento,
            latex,
            ritmo_humano,
            modo_escaneado,
            centralizar_equacoes,
            pauta_mm,
            fundo_personalizado,
        ) = params

        destino = filedialog.asksaveasfilename(
            title="Exportar PDF",
            defaultextension=".pdf",
            filetypes=[("Documento PDF", "*.pdf")],
            initialfile="documento.pdf",
        )
        if not destino:
            return
        saida_pdf = Path(destino)

        self._btn_preview.configure(state="disabled")
        self._btn_exportar.configure(state="disabled")
        self._lbl_status_escrever.configure(text="Exportando PDF...")

        def worker() -> None:
            try:
                with warnings.catch_warnings(record=True):
                    warnings.simplefilter("always")
                    res = renderizar_texto(
                        texto_path=None,
                        glifos_dir=glifos_dir,
                        saida_path=saida_pdf,
                        pauta=pauta,
                        cor=cor,
                        escala=escala,
                        espacamento=espacamento,
                        segmentos=segmentos,
                        latex=latex,
                        ritmo_humano=ritmo_humano,
                        modo_escaneado=modo_escaneado,
                        centralizar_equacoes=centralizar_equacoes,
                        pauta_mm=pauta_mm,
                        fundo_personalizado=fundo_personalizado,
                    )
            except Exception as exc:
                self.after(0, lambda e=exc: self._ao_erro_render(e))
                return
            self.after(0, lambda: self._ao_concluir_exportar(saida_pdf, res))

        threading.Thread(target=worker, daemon=True).start()

    def _ao_erro_render(self, exc: Exception) -> None:
        self._btn_preview.configure(state="normal")
        self._btn_exportar.configure(state="normal")
        self._lbl_status_escrever.configure(text=f"Erro: {exc}")
        messagebox.showerror("Erro ao renderizar", str(exc))

    def _ao_concluir_exportar(self, saida_pdf: Path, res: dict) -> None:
        self._btn_preview.configure(state="normal")
        self._btn_exportar.configure(state="normal")
        self._ultimo_pdf_exportado = saida_pdf
        self._btn_abrir_exportado.configure(state="normal")

        ausentes = res.get("caracteres_ausentes", [])
        aviso = f" | Ausentes: {''.join(ausentes)}" if ausentes else ""
        self._lbl_status_escrever.configure(
            text=(
                f"PDF exportado ({res['num_paginas']} pagina(s)) em {saida_pdf}{aviso}"
            )
        )


def main() -> None:
    app = HandwriteApp()
    app.mainloop()


if __name__ == "__main__":
    main()
