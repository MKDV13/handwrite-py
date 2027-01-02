"""Galeria offline de 6 kits/templates estruturais localizados (stdlib puro)."""

from __future__ import annotations

import copy
from typing import Any

SUPPORTED_TEMPLATE_LANGUAGES: tuple[str, ...] = ("pt-BR", "en", "es", "ru", "fr")

TEMPLATE_IDS: tuple[str, ...] = (
    "university_notebook",
    "pdf_exam",
    "rpg_letter",
    "a5_journal",
    "manga_page",
    "foldable_zine",
)


def normalizar_idioma_template(lang: str | None) -> str:
    """Normaliza o codigo de idioma para um dos 5 idiomas suportados pelos templates."""
    raw = str(lang or "").strip().lower().replace("_", "-")
    if raw in ("pt", "pt-br") or raw.startswith("pt-"):
        return "pt-BR"
    if raw == "en" or raw.startswith("en-"):
        return "en"
    if raw == "es" or raw.startswith("es-"):
        return "es"
    if raw == "ru" or raw.startswith("ru-"):
        return "ru"
    if raw == "fr" or raw.startswith("fr-"):
        return "fr"
    return "pt-BR"


_TEMPLATES_DATA: dict[str, dict[str, Any]] = {
    "university_notebook": {
        "base_state": {
            "mode": "continuous",
            "papel_preset": "grid_5mm",
            "paper_style": "grid_5mm",
            "pauta": True,
            "pauta_mm": 5.0,
            "fundo_personalizado": None,
            "pen_instrument": "gel",
            "cor_padrao": "#1D4ED8",
            "fold_mode": "none",
            "finish_mode": "clean",
            "modo_escaneado": False,
            "escala": 0.66,
            "espacamento": 0.85,
            "latex": True,
            "ritmo_humano": True,
            "micro_variacao": 0.5,
            "centralizar_equacoes": True,
            "pular_primeira_linha": False,
            "page_size_preset": "a4",
            "page_width_mm": 210.0,
            "page_height_mm": 297.0,
            "page_orientation": "portrait",
            "page_fit_mode": "contain",
            "export_quality": "standard_300",
            "scan_effect_scope": "ink_only",
            "booklet_mode": False,
            "booklet_direction": "ltr",
            "booklet_sheet": "auto",
            "booklet_blank_position": "before_back_cover",
            "booklet_fold_guide": True,
            "profile": "",
            "seed": None,
            "figures": [],
            "regions": [],
            "region_presets": [],
            "page_adjustments": {},
            "pdf_document": None,
        },
        "i18n": {
            "pt-BR": {
                "title": "Caderno Universitário",
                "description": "Folha quadriculada de 5 mm com caneta gel azul, pronta para aulas, destaques e fórmulas.",
                "category": "Estudos",
                "badges": ["Quadriculado 5 mm", "Gel azul", "LaTeX"],
                "sample_text": (
                    "[u]Aula 04 — Cálculo Integral[/u]\n\n"
                    "Ideia central: [hl]a integral definida calcula a área líquida[/hl] sob a curva no intervalo dado.\n\n"
                    "$$\n\\int_{0}^{\\pi} \\sin(x)\\,dx = 2\n$$\n\n"
                    "Resumo rápido:\n"
                    "- Identifique os limites de integração.\n"
                    "- Encontre a primitiva e avalie nos extremos."
                ),
            },
            "en": {
                "title": "University Notebook",
                "description": "5 mm grid sheet with blue gel pen, ready for lectures, highlights, and formulas.",
                "category": "Study",
                "badges": ["5 mm grid", "Blue gel", "LaTeX"],
                "sample_text": (
                    "[u]Lecture 04 — Integral Calculus[/u]\n\n"
                    "Key idea: [hl]a definite integral measures the net area[/hl] under the curve on the interval.\n\n"
                    "$$\n\\int_{0}^{\\pi} \\sin(x)\\,dx = 2\n$$\n\n"
                    "Quick notes:\n"
                    "- Identify the integration limits.\n"
                    "- Find the antiderivative and evaluate at both bounds."
                ),
            },
            "es": {
                "title": "Cuaderno Universitario",
                "description": "Hoja cuadriculada de 5 mm con bolígrafo de gel azul, lista para apuntes y fórmulas.",
                "category": "Estudios",
                "badges": ["Cuadrícula 5 mm", "Gel azul", "LaTeX"],
                "sample_text": (
                    "[u]Clase 04 — Cálculo Integral[/u]\n\n"
                    "Idea clave: [hl]la integral definida calcula el área neta[/hl] bajo la curva en el intervalo.\n\n"
                    "$$\n\\int_{0}^{\\pi} \\sin(x)\\,dx = 2\n$$\n\n"
                    "Resumen rápido:\n"
                    "- Identifica los límites de integración.\n"
                    "- Halla la primitiva y evalúa en los extremos."
                ),
            },
            "ru": {
                "title": "Студенческая тетрадь",
                "description": "Лист в клетку 5 мм и синяя гелевая ручка для конспектов, выделений и формул.",
                "category": "Учёба",
                "badges": ["Клетка 5 мм", "Гелевая синяя", "LaTeX"],
                "sample_text": (
                    "[u]Лекция 04 — Определённый интеграл[/u]\n\n"
                    "Главная мысль: [hl]определённый интеграл равен площади[/hl] под графиком на отрезке.\n\n"
                    "$$\n\\int_{0}^{\\pi} \\sin(x)\\,dx = 2\n$$\n\n"
                    "Краткий план:\n"
                    "- Определите пределы интегрирования.\n"
                    "- Найдите первообразную и подставьте границы."
                ),
            },
            "fr": {
                "title": "Cahier universitaire",
                "description": "Feuille quadrillée 5 mm au stylo gel bleu, prête pour les cours, surlignages et formules.",
                "category": "Études",
                "badges": ["Quadrillé 5 mm", "Gel bleu", "LaTeX"],
                "sample_text": (
                    "[u]Cours 04 — Calcul intégral[/u]\n\n"
                    "Idée clé : [hl]l'intégrale définie mesure l'aire nette[/hl] sous la courbe sur l'intervalle.\n\n"
                    "$$\n\\int_{0}^{\\pi} \\sin(x)\\,dx = 2\n$$\n\n"
                    "À retenir :\n"
                    "- Repérer les bornes d'intégration.\n"
                    "- Trouver la primitive puis évaluer aux bornes."
                ),
            },
        },
    },
    "pdf_exam": {
        "base_state": {
            "mode": "pdf_regions",
            "papel_preset": "Pauta Universitária (7 mm)",
            "paper_style": "ruled",
            "pauta": True,
            "pauta_mm": 7.0,
            "fundo_personalizado": None,
            "pen_instrument": "ballpoint",
            "cor_padrao": "#1D4ED8",
            "fold_mode": "none",
            "finish_mode": "clean",
            "modo_escaneado": False,
            "escala": 0.64,
            "espacamento": 0.84,
            "latex": True,
            "ritmo_humano": True,
            "micro_variacao": 0.45,
            "centralizar_equacoes": True,
            "pular_primeira_linha": False,
            "page_size_preset": "original",
            "page_width_mm": 210.0,
            "page_height_mm": 297.0,
            "page_orientation": "portrait",
            "page_fit_mode": "contain",
            "export_quality": "lossless",
            "scan_effect_scope": "ink_only",
            "booklet_mode": False,
            "booklet_direction": "ltr",
            "booklet_sheet": "auto",
            "booklet_blank_position": "before_back_cover",
            "booklet_fold_guide": True,
            "profile": "",
            "seed": None,
            "figures": [],
            "regions": [],
            "region_presets": [],
            "page_adjustments": {},
            "pdf_document": None,
        },
        "i18n": {
            "pt-BR": {
                "title": "Prova / Lista em PDF",
                "description": "Abre no modo Regiões com esferográfica azul e tamanho original para preencher exercícios.",
                "category": "Documentos",
                "badges": ["Modo Regiões", "Esferográfica azul", "Original"],
                "sample_text": (
                    "[u]Fluxo rápido — Prova ou Lista em PDF[/u]\n\n"
                    "1. Clique em \"Carregar PDF / Imagem\".\n"
                    "2. Use \"Detectar caixas\" ou arraste sobre a folha para criar regiões.\n"
                    "3. Preencha cada resposta e clique em \"Exportar PDF\"."
                ),
            },
            "en": {
                "title": "PDF Exam / Worksheet",
                "description": "Opens in Regions mode with blue ballpoint ink and original page size for worksheets.",
                "category": "Documents",
                "badges": ["Regions mode", "Blue ballpoint", "Original size"],
                "sample_text": (
                    "[u]Quick workflow — PDF Exam or Worksheet[/u]\n\n"
                    "1. Click \"Load PDF / Image\".\n"
                    "2. Use \"Detect boxes\" or drag on the page to create answer regions.\n"
                    "3. Type each answer and click \"Export PDF\"."
                ),
            },
            "es": {
                "title": "Examen / Lista en PDF",
                "description": "Abre en modo Regiones con bolígrafo azul y tamaño original para rellenar ejercicios.",
                "category": "Documentos",
                "badges": ["Modo Regiones", "Bolígrafo azul", "Original"],
                "sample_text": (
                    "[u]Flujo rápido — Examen o Lista en PDF[/u]\n\n"
                    "1. Pulsa \"Cargar PDF / Imagen\".\n"
                    "2. Usa \"Detectar cajas\" o arrastra sobre la hoja para crear regiones.\n"
                    "3. Escribe cada respuesta y pulsa \"Exportar PDF\"."
                ),
            },
            "ru": {
                "title": "Тест / Лист заданий PDF",
                "description": "Открывается в режиме областей с синей шариковой ручкой и исходным размером страницы.",
                "category": "Документы",
                "badges": ["Режим областей", "Синяя ручка", "Оригинал"],
                "sample_text": (
                    "[u]Быстрый порядок — Тест или задания PDF[/u]\n\n"
                    "1. Нажмите «Загрузить PDF / Изображение».\n"
                    "2. Используйте «Найти поля» или выделите области на листе.\n"
                    "3. Заполните ответы и нажмите «Экспорт PDF»."
                ),
            },
            "fr": {
                "title": "Examen / Fiche PDF",
                "description": "Ouvre en mode Zones au stylo bille bleu et format d'origine pour remplir des exercices.",
                "category": "Documents",
                "badges": ["Mode Zones", "Bille bleu", "Format d'origine"],
                "sample_text": (
                    "[u]Flux rapide — Examen ou fiche PDF[/u]\n\n"
                    "1. Cliquez sur « Charger PDF / Image ».\n"
                    "2. Utilisez « Détecter zones » ou tracez les cadres sur la page.\n"
                    "3. Rédigez chaque réponse puis cliquez sur « Exporter PDF »."
                ),
            },
        },
    },
    "rpg_letter": {
        "base_state": {
            "mode": "continuous",
            "papel_preset": "parchment_aged",
            "paper_style": "parchment_aged",
            "pauta": False,
            "pauta_mm": 8.0,
            "fundo_personalizado": None,
            "pen_instrument": "fountain",
            "cor_padrao": "#3B2314",
            "fold_mode": "trifold",
            "finish_mode": "desk_photo",
            "modo_escaneado": True,
            "escala": 0.72,
            "espacamento": 0.88,
            "latex": False,
            "ritmo_humano": True,
            "micro_variacao": 0.65,
            "centralizar_equacoes": True,
            "pular_primeira_linha": False,
            "page_size_preset": "a5",
            "page_width_mm": 148.0,
            "page_height_mm": 210.0,
            "page_orientation": "portrait",
            "page_fit_mode": "contain",
            "export_quality": "standard_300",
            "scan_effect_scope": "full_page",
            "booklet_mode": False,
            "booklet_direction": "ltr",
            "booklet_sheet": "auto",
            "booklet_blank_position": "before_back_cover",
            "booklet_fold_guide": True,
            "profile": "",
            "seed": None,
            "figures": [],
            "regions": [],
            "region_presets": [],
            "page_adjustments": {},
            "pdf_document": None,
        },
        "i18n": {
            "pt-BR": {
                "title": "Carta Antiga / Prop RPG",
                "description": "Pergaminho envelhecido com pena tinteiro sépia, dobra em 3 partes e foto na mesa.",
                "category": "Criativo",
                "badges": ["Pergaminho", "Tinteiro sépia", "Foto na mesa"],
                "sample_text": (
                    "Porto de Valen, 14 de Outubro\n\n"
                    "Caro viajante,\n\n"
                    "Se esta carta chegou às suas mãos intacta, parta antes do amanhecer. "
                    "O selo da torre sul foi quebrado na última lua cheia e o mapa sob a mesa "
                    "guarda a única rota segura pelo pântano.\n\n"
                    "Queime este aviso após a leitura.\n"
                    "— E. Monteiro"
                ),
            },
            "en": {
                "title": "Aged Letter / RPG Prop",
                "description": "Aged parchment with sepia fountain pen, trifold creases, and desk photo finish.",
                "category": "Creative",
                "badges": ["Parchment", "Sepia fountain", "Desk photo"],
                "sample_text": (
                    "Port of Valen, October 14th\n\n"
                    "Dear traveler,\n\n"
                    "If this letter reached you with its seal unbroken, depart before dawn. "
                    "The watchtower gate fell silent at midnight, and the chart hidden beneath "
                    "the floorboards marks the last safe crossing through the marsh.\n\n"
                    "Burn this warning once read.\n"
                    "— E. Monroe"
                ),
            },
            "es": {
                "title": "Carta Antigua / Prop RPG",
                "description": "Pergamino envejecido con pluma estilográfica sepia, triple doblez y foto en mesa.",
                "category": "Creativo",
                "badges": ["Pergamino", "Pluma sepia", "Foto en mesa"],
                "sample_text": (
                    "Puerto de Valen, 14 de Octubre\n\n"
                    "Estimado viajero:\n\n"
                    "Si esta carta llegó intacta a tus manos, parte antes del amanecer. "
                    "El sello de la torre sur se rompió anoche y el mapa bajo la tabla "
                    "guarda la única ruta segura a través del pantano.\n\n"
                    "Quema este aviso tras leerlo.\n"
                    "— E. Montero"
                ),
            },
            "ru": {
                "title": "Старинное письмо / RPG",
                "description": "Состаренный пергамент, перьевая ручка сепия, сгиб втрое и фото на столе.",
                "category": "Творчество",
                "badges": ["Пергамент", "Перо сепия", "Фото на столе"],
                "sample_text": (
                    "Порт Вален, 14 октября\n\n"
                    "Дорогой путник,\n\n"
                    "Если печать на этом письме цела, отправляйся в путь до рассвета. "
                    "Южная башня замолкла в полночь, а карта под половицей хранит "
                    "единственную безопасную тропу через болото.\n\n"
                    "Сожги записку после прочтения.\n"
                    "— Э. Монро"
                ),
            },
            "fr": {
                "title": "Lettre ancienne / Prop JDR",
                "description": "Parchemin vieilli à la plume sépia, pliage en trois et rendu photo sur table.",
                "category": "Créatif",
                "badges": ["Parchemin", "Plume sépia", "Photo sur table"],
                "sample_text": (
                    "Port de Valen, le 14 octobre\n\n"
                    "Cher voyageur,\n\n"
                    "Si cette lettre vous parvient scellée, quittez la ville avant l'aube. "
                    "La tour sud a cédé cette nuit et la carte cachée sous le plancher "
                    "indique l'unique passage sûr à travers les marais.\n\n"
                    "Brûlez ce message après lecture.\n"
                    "— E. Moreau"
                ),
            },
        },
    },
    "a5_journal": {
        "base_state": {
            "mode": "continuous",
            "papel_preset": "dot_grid_5mm",
            "paper_style": "dot_grid_5mm",
            "pauta": True,
            "pauta_mm": 5.0,
            "fundo_personalizado": None,
            "pen_instrument": "pencil",
            "cor_padrao": "#2B2D32",
            "fold_mode": "none",
            "finish_mode": "clean",
            "modo_escaneado": False,
            "escala": 0.64,
            "espacamento": 0.84,
            "latex": True,
            "ritmo_humano": True,
            "micro_variacao": 0.55,
            "centralizar_equacoes": True,
            "pular_primeira_linha": False,
            "page_size_preset": "a5",
            "page_width_mm": 148.0,
            "page_height_mm": 210.0,
            "page_orientation": "portrait",
            "page_fit_mode": "contain",
            "export_quality": "standard_300",
            "scan_effect_scope": "ink_only",
            "booklet_mode": True,
            "booklet_direction": "ltr",
            "booklet_sheet": "a4_landscape",
            "booklet_blank_position": "before_back_cover",
            "booklet_fold_guide": True,
            "profile": "",
            "seed": None,
            "figures": [],
            "regions": [],
            "region_presets": [],
            "page_adjustments": {},
            "pdf_document": None,
        },
        "i18n": {
            "pt-BR": {
                "title": "Diário de Investigação (Livreto A5)",
                "description": "Pontilhado A5 com lápis grafite e imposição de livreto 2-por-folha pronta para imprimir.",
                "category": "Editorial",
                "badges": ["Pontilhado 5 mm", "Lápis grafite", "Livreto A5"],
                "sample_text": (
                    "[u]Registro 07 — Arquivo Central[/u]\n\n"
                    "Horário: 22:15 · Chuva leve.\n"
                    "A pista principal aponta para [hl]a caixa nº 12 no subsolo[/hl].\n\n"
                    "- Conferir carimbo da entrega.\n"
                    "- Fotografar a planta antes da troca de turno."
                ),
            },
            "en": {
                "title": "Investigation Journal (A5 Booklet)",
                "description": "A5 dot grid with graphite pencil and 2-up booklet imposition ready to print.",
                "category": "Editorial",
                "badges": ["5 mm dot grid", "Pencil", "A5 booklet"],
                "sample_text": (
                    "[u]Entry 07 — Central Archive[/u]\n\n"
                    "Time: 22:15 · Light rain.\n"
                    "The strongest lead points to [hl]crate #12 in the basement[/hl].\n\n"
                    "- Check the delivery stamp.\n"
                    "- Sketch the floor plan before the shift change."
                ),
            },
            "es": {
                "title": "Diario de Investigación (Libreto A5)",
                "description": "Punteado A5 con lápiz grafito e imposición de libreto 2 por hoja listo para imprimir.",
                "category": "Editorial",
                "badges": ["Punteado 5 mm", "Lápiz grafito", "Libreto A5"],
                "sample_text": (
                    "[u]Registro 07 — Archivo Central[/u]\n\n"
                    "Hora: 22:15 · Lluvia ligera.\n"
                    "La pista principal señala [hl]la caja n.º 12 del sótano[/hl].\n\n"
                    "- Revisar el sello de entrega.\n"
                    "- Dibujar el plano antes del cambio de turno."
                ),
            },
            "ru": {
                "title": "Дневник расследования (буклет A5)",
                "description": "Точечная сетка A5, графитный карандаш и печать буклетом 2 страницы на листе.",
                "category": "Издание",
                "badges": ["Точки 5 мм", "Карандаш", "Буклет A5"],
                "sample_text": (
                    "[u]Запись 07 — Центральный архив[/u]\n\n"
                    "Время: 22:15 · Мелкий дождь.\n"
                    "Главная зацепка ведёт к [hl]ящику № 12 в подвале[/hl].\n\n"
                    "- Сверить штамп доставки.\n"
                    "- Зарисовать план до смены охраны."
                ),
            },
            "fr": {
                "title": "Journal d'enquête (Livret A5)",
                "description": "Pointillé A5 au crayon graphite avec imposition livret 2 pages par feuille.",
                "category": "Éditorial",
                "badges": ["Pointillé 5 mm", "Crayon", "Livret A5"],
                "sample_text": (
                    "[u]Note 07 — Archives centrales[/u]\n\n"
                    "Heure : 22 h 15 · Pluie fine.\n"
                    "La piste majeure mène à [hl]la caisse n° 12 au sous-sol[/hl].\n\n"
                    "- Vérifier le tampon de livraison.\n"
                    "- Croquer le plan avant la relève."
                ),
            },
        },
    },
    "manga_page": {
        "base_state": {
            "mode": "pdf_regions",
            "papel_preset": "Sem pauta",
            "paper_style": "blank",
            "pauta": False,
            "pauta_mm": 8.0,
            "fundo_personalizado": None,
            "pen_instrument": "gel",
            "cor_padrao": "#141414",
            "fold_mode": "none",
            "finish_mode": "clean",
            "modo_escaneado": False,
            "escala": 0.62,
            "espacamento": 0.82,
            "latex": False,
            "ritmo_humano": True,
            "micro_variacao": 0.35,
            "centralizar_equacoes": True,
            "pular_primeira_linha": False,
            "page_size_preset": "b5",
            "page_width_mm": 176.0,
            "page_height_mm": 250.0,
            "page_orientation": "portrait",
            "page_fit_mode": "contain",
            "export_quality": "print_600",
            "scan_effect_scope": "ink_only",
            "booklet_mode": False,
            "booklet_direction": "rtl",
            "booklet_sheet": "auto",
            "booklet_blank_position": "before_back_cover",
            "booklet_fold_guide": True,
            "profile": "",
            "seed": None,
            "figures": [],
            "regions": [],
            "region_presets": [],
            "page_adjustments": {},
            "pdf_document": None,
        },
        "i18n": {
            "pt-BR": {
                "title": "Página de Mangá / HQ",
                "description": "Formato B5 em 600 DPI no modo Regiões para letreiramento de balões, sprites e CBZ.",
                "category": "Quadrinhos",
                "badges": ["B5 · 600 DPI", "Modo Regiões", "CBZ / Sprites"],
                "sample_text": (
                    "[u]Dicas de letreiramento B5[/u]\n\n"
                    "Carregue a arte em alta resolução, desenhe balões com fundo branco oval "
                    "e exporte em CBZ ou sprites PNG por região."
                ),
            },
            "en": {
                "title": "Manga / Comic Page",
                "description": "B5 format at 600 DPI in Regions mode for speech balloons, sprites, and CBZ export.",
                "category": "Comics",
                "badges": ["B5 · 600 DPI", "Regions mode", "CBZ / Sprites"],
                "sample_text": (
                    "[u]B5 lettering tips[/u]\n\n"
                    "Load your high-res artwork, draw rounded/ellipse white balloons, "
                    "and export as CBZ or per-region PNG sprites."
                ),
            },
            "es": {
                "title": "Página de Manga / Cómic",
                "description": "Formato B5 a 600 DPI en modo Regiones para globos, sprites y exportación CBZ.",
                "category": "Cómics",
                "badges": ["B5 · 600 DPI", "Modo Regiones", "CBZ / Sprites"],
                "sample_text": (
                    "[u]Consejos de rotulación B5[/u]\n\n"
                    "Carga tu página en alta resolución, crea globos ovalados con fondo blanco "
                    "y exporta a CBZ o sprites PNG por región."
                ),
            },
            "ru": {
                "title": "Страница манги / комикса",
                "description": "Формат B5 в 600 DPI и режим областей для пузырей, спрайтов и экспорта CBZ.",
                "category": "Комиксы",
                "badges": ["B5 · 600 DPI", "Режим областей", "CBZ / Спрайты"],
                "sample_text": (
                    "[u]Подсказки для леттеринга B5[/u]\n\n"
                    "Загрузите страницу в высоком разрешении, разметьте овальные белые пузыри "
                    "и экспортируйте в CBZ или отдельные PNG-спрайты."
                ),
            },
            "fr": {
                "title": "Page Manga / BD",
                "description": "Format B5 en 600 DPI en mode Zones pour les bulles, sprites et export CBZ.",
                "category": "BD & Manga",
                "badges": ["B5 · 600 DPI", "Mode Zones", "CBZ / Sprites"],
                "sample_text": (
                    "[u]Astuces de lettrage B5[/u]\n\n"
                    "Chargez la planche en haute résolution, tracez des bulles ovales blanches "
                    "et exportez en CBZ ou sprites PNG par zone."
                ),
            },
        },
    },
    "foldable_zine": {
        "base_state": {
            "mode": "continuous",
            "papel_preset": "kraft_vintage",
            "paper_style": "kraft_vintage",
            "pauta": False,
            "pauta_mm": 8.0,
            "fundo_personalizado": None,
            "pen_instrument": "marker",
            "cor_padrao": "#1E1B18",
            "fold_mode": "single_fold",
            "finish_mode": "flat_scanner",
            "modo_escaneado": True,
            "escala": 0.74,
            "espacamento": 0.90,
            "latex": False,
            "ritmo_humano": True,
            "micro_variacao": 0.60,
            "centralizar_equacoes": True,
            "pular_primeira_linha": False,
            "page_size_preset": "a5",
            "page_width_mm": 148.0,
            "page_height_mm": 210.0,
            "page_orientation": "portrait",
            "page_fit_mode": "contain",
            "export_quality": "standard_300",
            "scan_effect_scope": "full_page",
            "booklet_mode": False,
            "booklet_direction": "ltr",
            "booklet_sheet": "auto",
            "booklet_blank_position": "before_back_cover",
            "booklet_fold_guide": True,
            "profile": "",
            "seed": None,
            "figures": [],
            "regions": [],
            "region_presets": [],
            "page_adjustments": {},
            "pdf_document": None,
        },
        "i18n": {
            "pt-BR": {
                "title": "Zine Dobrável",
                "description": "Papel kraft vintage, traço marcador, 1 dobra central e acabamento de scanner plano.",
                "category": "Criativo",
                "badges": ["Kraft vintage", "Marcador", "1 dobra"],
                "sample_text": (
                    "[u]EDIÇÃO #01 — FEITO À MÃO[/u]\n\n"
                    "Ideias pequenas merecem papel de verdade.\n"
                    "Dobre ao meio, recorte a margem e distribua por aí.\n\n"
                    "[hl]Manifesto rápido:[/hl] criar primeiro, polir depois."
                ),
            },
            "en": {
                "title": "Foldable Zine",
                "description": "Vintage kraft paper, marker stroke, single center fold, and flat scanner finish.",
                "category": "Creative",
                "badges": ["Kraft vintage", "Marker", "Single fold"],
                "sample_text": (
                    "[u]ISSUE #01 — HANDMADE[/u]\n\n"
                    "Small ideas deserve real paper.\n"
                    "Fold in half, trim the edge, and pass it along.\n\n"
                    "[hl]Quick manifesto:[/hl] make it first, polish it later."
                ),
            },
            "es": {
                "title": "Fanzine Plegable",
                "description": "Papel kraft vintage, trazo rotulador, 1 doblez central y acabado de escáner plano.",
                "category": "Creativo",
                "badges": ["Kraft vintage", "Rotulador", "1 doblez"],
                "sample_text": (
                    "[u]NÚMERO #01 — HECHO A MANO[/u]\n\n"
                    "Las ideas pequeñas merecen papel real.\n"
                    "Dobla por la mitad, recorta el borde y compártelo.\n\n"
                    "[hl]Manifiesto breve:[/hl] crear primero, pulir después."
                ),
            },
            "ru": {
                "title": "Складной зин",
                "description": "Винтажный крафт, маркер, один сгиб по центру и эффект планшетного сканера.",
                "category": "Творчество",
                "badges": ["Крафт винтаж", "Маркер", "1 сгиб"],
                "sample_text": (
                    "[u]ВЫПУСК #01 — СДЕЛАНО ВРУЧНУЮ[/u]\n\n"
                    "Небольшие идеи заслуживают настоящей бумаги.\n"
                    "Сложи пополам, подравняй край и передай дальше.\n\n"
                    "[hl]Короткий манифест:[/hl] сначала создать, потом отточить."
                ),
            },
            "fr": {
                "title": "Zine pliable",
                "description": "Papier kraft vintage, feutre marqueur, 1 pli central et rendu scanner à plat.",
                "category": "Créatif",
                "badges": ["Kraft vintage", "Marqueur", "1 pli"],
                "sample_text": (
                    "[u]NUMÉRO #01 — FAIT MAIN[/u]\n\n"
                    "Les petites idées méritent du vrai papier.\n"
                    "Pliez en deux, recoupez la marge et faites circuler.\n\n"
                    "[hl]Manifeste express :[/hl] créer d'abord, peaufiner ensuite."
                ),
            },
        },
    },
}


def _build_metadata(template_id: str, lang_key: str) -> dict[str, Any]:
    entry = _TEMPLATES_DATA[template_id]
    base = entry["base_state"]
    loc = entry["i18n"][lang_key]
    return {
        "id": template_id,
        "title": loc["title"],
        "description": loc["description"],
        "category": loc["category"],
        "badges": list(loc["badges"]),
        "mode": base["mode"],
        "write_mode": base["mode"],
        "paper_style": base["paper_style"],
        "pen_instrument": base["pen_instrument"],
        "fold_mode": base["fold_mode"],
        "finish_mode": base["finish_mode"],
        "booklet_mode": bool(base["booklet_mode"]),
        "page_size_preset": base["page_size_preset"],
    }


def list_templates(lang: str | None = None) -> list[dict[str, Any]]:
    """Lista os 6 kits/templates com metadados localizados no idioma solicitado."""
    lang_key = normalizar_idioma_template(lang)
    return [_build_metadata(tid, lang_key) for tid in TEMPLATE_IDS]


def get_template_metadata(template_id: str, lang: str | None = None) -> dict[str, Any]:
    """Retorna os metadados localizados de um template especifico."""
    tid = str(template_id or "").strip()
    if tid not in _TEMPLATES_DATA:
        raise KeyError(f"Template desconhecido: {template_id!r}")
    lang_key = normalizar_idioma_template(lang)
    return _build_metadata(tid, lang_key)


def get_template_state(template_id: str, lang: str | None = None) -> dict[str, Any]:
    """Retorna o estado inicial completo (localizado) pronto para normalizacao."""
    tid = str(template_id or "").strip()
    if tid not in _TEMPLATES_DATA:
        raise KeyError(f"Template desconhecido: {template_id!r}")
    lang_key = normalizar_idioma_template(lang)
    entry = _TEMPLATES_DATA[tid]
    state = copy.deepcopy(entry["base_state"])
    sample_text = str(entry["i18n"][lang_key]["sample_text"])
    state["segments"] = [[sample_text, state["cor_padrao"]]]
    return state


def get_template(template_id: str, lang: str | None = None) -> dict[str, Any]:
    """Retorna metadados e estado inicial completo de um template localizado."""
    return {
        "template": get_template_metadata(template_id, lang),
        "state": get_template_state(template_id, lang),
    }
