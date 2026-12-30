"""Desktop GUI for Semente built with Tkinter."""

from __future__ import annotations

import os
import queue
import shutil
import subprocess
import sys
import threading
import tkinter as tk
from dataclasses import dataclass
from pathlib import Path
from tkinter import colorchooser, filedialog, messagebox, scrolledtext, ttk

from engine import __version__
from engine.ai.clips import Clip, validate_clip
from engine.core.config import Settings, SubtitleStyle
from engine.core.timeparse import format_time, parse_time
from engine.interfaces.cli import output_paths, write_metadata

# Palette: calm slate light theme that renders cleanly with ttk "clam" on Windows/macOS/Linux.
BG = "#F4F6F9"
CARD_BG = "#FFFFFF"
TEXT = "#1E293B"
MUTED = "#64748B"
ACCENT = "#2563EB"
ACCENT_HOVER = "#1D4ED8"
BORDER = "#CBD5E1"
LOG_BG = "#0F172A"
LOG_FG = "#E2E8F0"


@dataclass
class _ProposalItem:
    clip: Clip
    selected: bool = True


def _enable_dpi_awareness() -> None:
    if sys.platform != "win32":
        return
    try:
        import ctypes

        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass


def _open_path(path: Path) -> None:
    target = path if path.is_dir() else path.parent
    target.mkdir(parents=True, exist_ok=True)
    if sys.platform == "win32":
        os.startfile(str(target))  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        subprocess.run(["open", str(target)], check=False)
    else:
        subprocess.run(["xdg-open", str(target)], check=False)


def _make_moviepy_logger(progress_cb):
    """Build a proglog logger that forwards MoviePy frame/chunk progress to ``progress_cb``."""
    try:
        from proglog import ProgressBarLogger
    except ImportError:
        return None

    class _GuiLogger(ProgressBarLogger):
        def __init__(self):
            super().__init__()
            self._last_pct = -1.0

        def callback(self, **changes):
            pass

        def bars_callback(self, bar, attr, value, old_value=None):
            if attr != "index":
                return
            info = self.bars.get(bar)
            if not info:
                return
            total = info.get("total") or 0
            if total <= 0:
                return
            pct = min(100.0, max(0.0, (value / total) * 100.0))
            if bar == "chunk":
                label = f"Áudio: {value}/{total}"
            elif bar == "frame_index":
                label = f"Vídeo: {value}/{total} frames"
            else:
                label = f"{bar}: {value}/{total}"
            if pct - self._last_pct >= 0.5 or pct >= 100.0 or pct < self._last_pct:
                self._last_pct = pct
                progress_cb(pct, label)

    return _GuiLogger()


class MiscoshortsApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title(f"Semente v{__version__}")
        self.root.geometry("980x740")
        self.root.minsize(860, 640)
        self.root.configure(bg=BG)

        self._queue: queue.Queue = queue.Queue()
        self._busy = False
        self._source = None
        self._source_input = ""
        self._transcript: dict | None = None
        self._transcript_file: Path | None = None
        self._duration: float | None = None
        self._proposals: list[_ProposalItem] = []
        self._selected_idx: int | None = None
        self._progress_mode = "determinate"
        self._show_key = False

        self._init_vars()
        self._setup_styles()
        self._build_ui()
        self._load_settings_into_vars(Settings.from_env())
        self._on_mode_change()
        self._on_backend_change()
        self._on_whisper_api_toggle()

        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.root.after(80, self._poll_queue)

    # ------------------------------------------------------------------
    # Variables & styling
    # ------------------------------------------------------------------

    def _init_vars(self) -> None:
        # General
        self.var_source = tk.StringVar()
        self.var_output = tk.StringVar(value=str(Path.cwd() / "short_con_subs.mp4"))
        self.var_mode = tk.StringVar(value="auto")  # auto | manual
        self.var_count = tk.StringVar(value="1")
        self.var_min_s = tk.StringVar(value="30")
        self.var_max_s = tk.StringVar(value="60")
        self.var_manual_start = tk.StringVar()
        self.var_manual_end = tk.StringVar()
        self.var_range_start = tk.StringVar()
        self.var_range_end = tk.StringVar()

        # LLM
        self.var_backend = tk.StringVar(value="gemini")
        self.var_gemini_model = tk.StringVar()
        self.var_gemini_key = tk.StringVar()
        self.var_openai_url = tk.StringVar()
        self.var_openai_model = tk.StringVar()
        self.var_openai_key = tk.StringVar()
        self.var_chunk_chars = tk.StringVar()
        self.var_temperature = tk.StringVar(value="0.7")

        # Transcription
        self.var_whisper_engine = tk.StringVar(value="faster-whisper")
        self.var_whisper_model = tk.StringVar(value="base")
        self.var_language = tk.StringVar()
        self.var_use_whisper_api = tk.BooleanVar(value=False)
        self.var_whisper_api_url = tk.StringVar()
        self.var_use_cache = tk.BooleanVar(value=True)
        self.var_cache_dir = tk.StringVar()

        # Video & subtitles
        self.var_crop = tk.StringVar(value="auto")
        self.var_resolution = tk.StringVar(value="1080x1920")
        self.var_sub_font = tk.StringVar()
        self.var_sub_words = tk.StringVar(value="3")
        self.var_sub_size = tk.StringVar(value="0.06")
        self.var_sub_pos = tk.StringVar(value="0.68")
        self.var_sub_color = tk.StringVar(value="white")
        self.var_sub_highlight = tk.StringVar(value="#FFD400")
        self.var_sub_stroke_color = tk.StringVar(value="black")
        self.var_sub_uppercase = tk.BooleanVar(value=True)
        self.var_sub_animate = tk.BooleanVar(value=True)
        self.var_sub_pop_scale = tk.StringVar(value="1.12")
        self.var_sub_pop_ms = tk.StringVar(value="130")
        self.var_sub_shadow = tk.BooleanVar(value=True)
        self.var_sub_pill = tk.BooleanVar(value=False)

        # Editing polish
        self.var_snap_words = tk.BooleanVar(value=True)
        self.var_pad_start = tk.StringVar(value="0.15")
        self.var_pad_end = tk.StringVar(value="0.45")
        self.var_audio_fade_in = tk.StringVar(value="0.08")
        self.var_audio_fade_out = tk.StringVar(value="0.45")
        self.var_video_fade_out = tk.StringVar(value="0.35")
        self.var_dynamic_zoom = tk.BooleanVar(value=True)
        self.var_progress_bar = tk.BooleanVar(value=False)
        self.var_render_engine = tk.StringVar(value="ffmpeg")
        self.var_video_encoder = tk.StringVar(value="auto")

        # Proposal editor
        self.var_edit_title = tk.StringVar()
        self.var_edit_start = tk.StringVar()
        self.var_edit_end = tk.StringVar()
        self.var_edit_score = tk.StringVar()
        self.var_edit_hashtags = tk.StringVar()

        # Footer status
        self.var_status = tk.StringVar(value="Pronto")
        self.var_pct = tk.StringVar(value="0.0%")
        self.var_detail = tk.StringVar(value="")

    def _setup_styles(self) -> None:
        style = ttk.Style(self.root)
        if "clam" in style.theme_names():
            style.theme_use("clam")

        style.configure(".", background=BG, foreground=TEXT, font=("Segoe UI", 10))
        style.configure("TFrame", background=BG)
        style.configure("Card.TFrame", background=CARD_BG)
        style.configure("TLabelframe", background=CARD_BG, bordercolor=BORDER, relief="solid")
        style.configure(
            "TLabelframe.Label",
            background=CARD_BG,
            foreground=TEXT,
            font=("Segoe UI", 10, "bold"),
        )
        style.configure("TLabel", background=BG, foreground=TEXT)
        style.configure("Card.TLabel", background=CARD_BG, foreground=TEXT)
        style.configure("Muted.TLabel", background=BG, foreground=MUTED, font=("Segoe UI", 9))
        style.configure("CardMuted.TLabel", background=CARD_BG, foreground=MUTED, font=("Segoe UI", 9))
        style.configure("Header.TLabel", background=BG, foreground=TEXT, font=("Segoe UI", 16, "bold"))
        style.configure("TCheckbutton", background=CARD_BG, foreground=TEXT)
        style.configure("TRadiobutton", background=CARD_BG, foreground=TEXT)
        style.configure("TNotebook", background=BG, borderwidth=0)
        style.configure("TNotebook.Tab", padding=(14, 7), font=("Segoe UI", 10))
        style.map(
            "TNotebook.Tab",
            background=[("selected", CARD_BG), ("!selected", "#E2E8F0")],
            foreground=[("selected", ACCENT), ("!selected", TEXT)],
        )
        style.configure(
            "Accent.TButton",
            background=ACCENT,
            foreground="white",
            font=("Segoe UI", 10, "bold"),
            padding=(14, 8),
            borderwidth=0,
        )
        style.map(
            "Accent.TButton",
            background=[("active", ACCENT_HOVER), ("disabled", "#94A3B8")],
            foreground=[("disabled", "#F1F5F9")],
        )
        style.configure("TButton", padding=(10, 6))
        style.configure(
            "Horizontal.TProgressbar",
            troughcolor="#E2E8F0",
            background=ACCENT,
            bordercolor="#E2E8F0",
            lightcolor=ACCENT,
            darkcolor=ACCENT,
            thickness=16,
        )
        style.configure("Treeview", rowheight=26, font=("Segoe UI", 9))
        style.configure("Treeview.Heading", font=("Segoe UI", 9, "bold"))

    # ------------------------------------------------------------------
    # UI construction
    # ------------------------------------------------------------------

    def _build_ui(self) -> None:
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(1, weight=1)

        # Header
        header = ttk.Frame(self.root, padding=(16, 12, 16, 6))
        header.grid(row=0, column=0, sticky="ew")
        header.columnconfigure(0, weight=1)
        ttk.Label(header, text="Semente", style="Header.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(
            header,
            text="Transforme vídeos longos em Shorts verticais com legendas e IA",
            style="Muted.TLabel",
        ).grid(row=1, column=0, sticky="w")
        ttk.Label(header, text=f"v{__version__}", style="Muted.TLabel").grid(row=0, column=1, sticky="e")

        # Main notebook
        self.notebook = ttk.Notebook(self.root)
        self.notebook.grid(row=1, column=0, sticky="nsew", padx=16, pady=(4, 6))

        self.tab_general = ttk.Frame(self.notebook, style="Card.TFrame", padding=14)
        self.tab_proposals = ttk.Frame(self.notebook, style="Card.TFrame", padding=14)
        self.tab_settings = ttk.Frame(self.notebook, style="Card.TFrame", padding=10)
        self.tab_transcript = ttk.Frame(self.notebook, style="Card.TFrame", padding=14)

        self.notebook.add(self.tab_general, text="  Geral  ")
        self.notebook.add(self.tab_proposals, text="  Propostas  ")
        self.notebook.add(self.tab_settings, text="  Configurações  ")
        self.notebook.add(self.tab_transcript, text="  Transcrição  ")

        self._build_general_tab()
        self._build_proposals_tab()
        self._build_settings_tab()
        self._build_transcript_tab()

        # Footer: progress + log
        self._build_footer()

    def _build_general_tab(self) -> None:
        f = self.tab_general
        f.columnconfigure(0, weight=1)

        # Source section
        src_box = ttk.LabelFrame(f, text="Vídeo de entrada e saída", padding=12)
        src_box.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        src_box.columnconfigure(1, weight=1)

        ttk.Label(src_box, text="URL ou arquivo local:", style="Card.TLabel").grid(
            row=0, column=0, sticky="w", padx=(0, 8), pady=5
        )
        ttk.Entry(src_box, textvariable=self.var_source).grid(row=0, column=1, sticky="ew", pady=5)
        ttk.Button(src_box, text="Escolher arquivo…", command=self._browse_source).grid(
            row=0, column=2, padx=(8, 0), pady=5
        )

        ttk.Label(src_box, text="Arquivo de saída (.mp4):", style="Card.TLabel").grid(
            row=1, column=0, sticky="w", padx=(0, 8), pady=5
        )
        ttk.Entry(src_box, textvariable=self.var_output).grid(row=1, column=1, sticky="ew", pady=5)
        ttk.Button(src_box, text="Salvar como…", command=self._browse_output).grid(
            row=1, column=2, padx=(8, 0), pady=5
        )
        ttk.Label(
            src_box,
            text="Com vários Shorts, os arquivos serão numerados como nome_1.mp4, nome_2.mp4…",
            style="CardMuted.TLabel",
        ).grid(row=2, column=1, columnspan=2, sticky="w", pady=(0, 6))

        range_row = ttk.Frame(src_box, style="Card.TFrame")
        range_row.grid(row=3, column=0, columnspan=3, sticky="w", pady=(2, 0))
        ttk.Label(range_row, text="Período da mensagem (opcional):", style="Card.TLabel").grid(
            row=0, column=0, sticky="w", padx=(0, 8)
        )
        ttk.Label(range_row, text="Início:", style="Card.TLabel").grid(row=0, column=1, sticky="w")
        ttk.Entry(range_row, width=10, textvariable=self.var_range_start).grid(
            row=0, column=2, padx=(4, 12)
        )
        ttk.Label(range_row, text="Fim:", style="Card.TLabel").grid(row=0, column=3, sticky="w")
        ttk.Entry(range_row, width=10, textvariable=self.var_range_end).grid(row=0, column=4, padx=(4, 10))
        ttk.Label(
            range_row,
            text="Ex.: 45:00 até 1:35:00 (vazio = vídeo inteiro)",
            style="CardMuted.TLabel",
        ).grid(row=0, column=5, sticky="w")

        # Selection mode section
        mode_box = ttk.LabelFrame(f, text="Seleção de trechos", padding=12)
        mode_box.grid(row=1, column=0, sticky="ew", pady=(0, 12))
        mode_box.columnconfigure(1, weight=1)

        ttk.Radiobutton(
            mode_box,
            text="Automático (a IA analisa a transcrição e propõe os melhores trechos)",
            variable=self.var_mode,
            value="auto",
            command=self._on_mode_change,
        ).grid(row=0, column=0, columnspan=6, sticky="w", pady=(0, 6))

        self.auto_frame = ttk.Frame(mode_box, style="Card.TFrame")
        self.auto_frame.grid(row=1, column=0, columnspan=6, sticky="w", padx=(24, 0), pady=(0, 10))
        ttk.Label(self.auto_frame, text="Nº de Shorts:", style="Card.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Spinbox(self.auto_frame, from_=1, to=20, width=6, textvariable=self.var_count).grid(
            row=0, column=1, padx=(6, 18)
        )
        ttk.Label(self.auto_frame, text="Duração mín. (s):", style="Card.TLabel").grid(
            row=0, column=2, sticky="w"
        )
        ttk.Entry(self.auto_frame, width=7, textvariable=self.var_min_s).grid(row=0, column=3, padx=(6, 18))
        ttk.Label(self.auto_frame, text="Duração máx. (s):", style="Card.TLabel").grid(
            row=0, column=4, sticky="w"
        )
        ttk.Entry(self.auto_frame, width=7, textvariable=self.var_max_s).grid(row=0, column=5, padx=(6, 0))

        ttk.Radiobutton(
            mode_box,
            text="Manual (definir início e fim sem usar a IA)",
            variable=self.var_mode,
            value="manual",
            command=self._on_mode_change,
        ).grid(row=2, column=0, columnspan=6, sticky="w", pady=(0, 6))

        self.manual_frame = ttk.Frame(mode_box, style="Card.TFrame")
        self.manual_frame.grid(row=3, column=0, columnspan=6, sticky="w", padx=(24, 0))
        ttk.Label(self.manual_frame, text="Início:", style="Card.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Entry(self.manual_frame, width=10, textvariable=self.var_manual_start).grid(
            row=0, column=1, padx=(6, 18)
        )
        ttk.Label(self.manual_frame, text="Fim:", style="Card.TLabel").grid(row=0, column=2, sticky="w")
        ttk.Entry(self.manual_frame, width=10, textvariable=self.var_manual_end).grid(
            row=0, column=3, padx=(6, 12)
        )
        ttk.Label(
            self.manual_frame,
            text="Ex.: 120, 2:00 ou 1:02:03.5",
            style="CardMuted.TLabel",
        ).grid(row=0, column=4, sticky="w")

        # Quick summary / action bar
        actions = ttk.Frame(f, style="Card.TFrame", padding=(0, 6))
        actions.grid(row=2, column=0, sticky="ew")

        self.btn_analyze = ttk.Button(
            actions,
            text="1. Transcrever e analisar",
            style="Accent.TButton",
            command=self._start_analyze,
        )
        self.btn_analyze.pack(side="left", padx=(0, 10))

        self.btn_render_main = ttk.Button(
            actions,
            text="2. Renderizar Shorts",
            command=self._start_render,
        )
        self.btn_render_main.pack(side="left", padx=(0, 10))

        self.btn_open_dir = ttk.Button(
            actions,
            text="Abrir pasta de saída",
            command=lambda: _open_path(Path(self.var_output.get() or "short_con_subs.mp4")),
        )
        self.btn_open_dir.pack(side="right")

        # Info card
        info_box = ttk.LabelFrame(f, text="Como funciona", padding=10)
        info_box.grid(row=3, column=0, sticky="ew", pady=(14, 0))
        ttk.Label(
            info_box,
            text=(
                "• Passo 1 baixa/carrega o vídeo, transcreve com progresso em tempo real e pede à IA "
                "os melhores trechos (ou valida seu trecho manual).\n"
                "• Revise, edite ou marque os trechos desejados na aba 'Propostas'.\n"
                "• Passo 2 recorta em 9:16, aplica as legendas destacadas e salva o .mp4 junto com o .json."
            ),
            style="CardMuted.TLabel",
            justify="left",
        ).grid(row=0, column=0, sticky="w")

    def _build_proposals_tab(self) -> None:
        f = self.tab_proposals
        f.columnconfigure(0, weight=1)
        f.rowconfigure(0, weight=1)

        # Treeview of clips
        table_frame = ttk.Frame(f, style="Card.TFrame")
        table_frame.grid(row=0, column=0, sticky="nsew")
        table_frame.columnconfigure(0, weight=1)
        table_frame.rowconfigure(0, weight=1)

        cols = ("use", "idx", "score", "start", "end", "dur", "title")
        self.tree = ttk.Treeview(table_frame, columns=cols, show="headings", selectmode="browse", height=8)
        self.tree.heading("use", text="Usar")
        self.tree.heading("idx", text="#")
        self.tree.heading("score", text="Nota")
        self.tree.heading("start", text="Início")
        self.tree.heading("end", text="Fim")
        self.tree.heading("dur", text="Duração")
        self.tree.heading("title", text="Título")

        self.tree.column("use", width=50, anchor="center", stretch=False)
        self.tree.column("idx", width=36, anchor="center", stretch=False)
        self.tree.column("score", width=56, anchor="center", stretch=False)
        self.tree.column("start", width=76, anchor="center", stretch=False)
        self.tree.column("end", width=76, anchor="center", stretch=False)
        self.tree.column("dur", width=68, anchor="center", stretch=False)
        self.tree.column("title", width=420, anchor="w", stretch=True)

        yscroll = ttk.Scrollbar(table_frame, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=yscroll.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        yscroll.grid(row=0, column=1, sticky="ns")

        self.tree.bind("<<TreeviewSelect>>", self._on_tree_select)
        self.tree.bind("<Button-1>", self._on_tree_click)

        # Table action buttons
        tbar = ttk.Frame(f, style="Card.TFrame", padding=(0, 8))
        tbar.grid(row=1, column=0, sticky="ew")
        ttk.Button(tbar, text="Marcar todos", command=lambda: self._set_all_selected(True)).pack(
            side="left", padx=(0, 6)
        )
        ttk.Button(tbar, text="Desmarcar todos", command=lambda: self._set_all_selected(False)).pack(
            side="left", padx=(0, 6)
        )
        ttk.Button(tbar, text="Adicionar trecho manual", command=self._add_manual_proposal).pack(
            side="left", padx=(0, 6)
        )
        ttk.Button(tbar, text="Remover selecionado", command=self._remove_selected_proposal).pack(side="left")

        self.btn_render_proposals = ttk.Button(
            tbar,
            text="Renderizar marcados",
            style="Accent.TButton",
            command=self._start_render,
        )
        self.btn_render_proposals.pack(side="right")

        # Details / editor panel
        edit = ttk.LabelFrame(f, text="Detalhes e edição do trecho selecionado", padding=10)
        edit.grid(row=2, column=0, sticky="ew", pady=(4, 0))
        edit.columnconfigure(1, weight=1)
        edit.columnconfigure(3, weight=1)

        ttk.Label(edit, text="Título:", style="Card.TLabel").grid(
            row=0, column=0, sticky="w", padx=(0, 6), pady=3
        )
        ttk.Entry(edit, textvariable=self.var_edit_title).grid(
            row=0, column=1, columnspan=5, sticky="ew", pady=3
        )

        ttk.Label(edit, text="Início:", style="Card.TLabel").grid(
            row=1, column=0, sticky="w", padx=(0, 6), pady=3
        )
        ttk.Entry(edit, width=12, textvariable=self.var_edit_start).grid(
            row=1, column=1, sticky="w", pady=3
        )
        ttk.Label(edit, text="Fim:", style="Card.TLabel").grid(
            row=1, column=2, sticky="w", padx=(12, 6), pady=3
        )
        ttk.Entry(edit, width=12, textvariable=self.var_edit_end).grid(row=1, column=3, sticky="w", pady=3)
        ttk.Label(edit, text="Nota:", style="Card.TLabel").grid(
            row=1, column=4, sticky="w", padx=(12, 6), pady=3
        )
        ttk.Entry(edit, width=8, textvariable=self.var_edit_score).grid(row=1, column=5, sticky="w", pady=3)

        ttk.Label(edit, text="Motivo:", style="Card.TLabel").grid(
            row=2, column=0, sticky="nw", padx=(0, 6), pady=3
        )
        self.txt_edit_reason = tk.Text(edit, height=2, wrap="word", font=("Segoe UI", 9), relief="solid", bd=1)
        self.txt_edit_reason.grid(row=2, column=1, columnspan=5, sticky="ew", pady=3)

        ttk.Label(edit, text="Descrição:", style="Card.TLabel").grid(
            row=3, column=0, sticky="nw", padx=(0, 6), pady=3
        )
        self.txt_edit_desc = tk.Text(edit, height=2, wrap="word", font=("Segoe UI", 9), relief="solid", bd=1)
        self.txt_edit_desc.grid(row=3, column=1, columnspan=5, sticky="ew", pady=3)

        ttk.Label(edit, text="Hashtags:", style="Card.TLabel").grid(
            row=4, column=0, sticky="w", padx=(0, 6), pady=3
        )
        ttk.Entry(edit, textvariable=self.var_edit_hashtags).grid(
            row=4, column=1, columnspan=4, sticky="ew", pady=3
        )
        ttk.Button(edit, text="Aplicar alterações", command=self._apply_proposal_edit).grid(
            row=4, column=5, padx=(8, 0), pady=3
        )

    def _build_settings_tab(self) -> None:
        # Scrollable container so smaller screens can access every option cleanly.
        outer = self.tab_settings
        outer.columnconfigure(0, weight=1)
        outer.rowconfigure(0, weight=1)

        canvas = tk.Canvas(outer, bg=CARD_BG, highlightthickness=0)
        vscroll = ttk.Scrollbar(outer, orient="vertical", command=canvas.yview)
        inner = ttk.Frame(canvas, style="Card.TFrame", padding=6)
        inner.columnconfigure(0, weight=1)

        win_id = canvas.create_window((0, 0), window=inner, anchor="nw")
        canvas.configure(yscrollcommand=vscroll.set)
        canvas.grid(row=0, column=0, sticky="nsew")
        vscroll.grid(row=0, column=1, sticky="ns")

        inner.bind("<Configure>", lambda _e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.bind("<Configure>", lambda e: canvas.itemconfigure(win_id, width=e.width))

        def _on_mousewheel(event):
            canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")

        canvas.bind("<Enter>", lambda _e: canvas.bind_all("<MouseWheel>", _on_mousewheel))
        canvas.bind("<Leave>", lambda _e: canvas.unbind_all("<MouseWheel>"))

        # --- LLM box ---
        llm_box = ttk.LabelFrame(inner, text="IA (LLM)", padding=10)
        llm_box.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        llm_box.columnconfigure(1, weight=1)
        llm_box.columnconfigure(3, weight=1)

        ttk.Label(llm_box, text="Backend:", style="Card.TLabel").grid(
            row=0, column=0, sticky="w", padx=(0, 8), pady=4
        )
        cb_backend = ttk.Combobox(
            llm_box, textvariable=self.var_backend, values=("gemini", "openai"), state="readonly", width=14
        )
        cb_backend.grid(row=0, column=1, sticky="w", pady=4)
        cb_backend.bind("<<ComboboxSelected>>", lambda _e: self._on_backend_change())

        ttk.Label(llm_box, text="Temperatura:", style="Card.TLabel").grid(
            row=0, column=2, sticky="w", padx=(14, 8), pady=4
        )
        ttk.Entry(llm_box, textvariable=self.var_temperature, width=8).grid(row=0, column=3, sticky="w", pady=4)

        ttk.Label(llm_box, text="Modelo Gemini:", style="Card.TLabel").grid(
            row=1, column=0, sticky="w", padx=(0, 8), pady=4
        )
        self.ent_gemini_model = ttk.Entry(llm_box, textvariable=self.var_gemini_model)
        self.ent_gemini_model.grid(row=1, column=1, sticky="ew", pady=4)

        ttk.Label(llm_box, text="Gemini API Key:", style="Card.TLabel").grid(
            row=1, column=2, sticky="w", padx=(14, 8), pady=4
        )
        key_wrap = ttk.Frame(llm_box, style="Card.TFrame")
        key_wrap.grid(row=1, column=3, sticky="ew", pady=4)
        key_wrap.columnconfigure(0, weight=1)
        self.ent_gemini_key = ttk.Entry(key_wrap, textvariable=self.var_gemini_key, show="•")
        self.ent_gemini_key.grid(row=0, column=0, sticky="ew")
        ttk.Button(key_wrap, text="Ver", width=4, command=self._toggle_api_key).grid(
            row=0, column=1, padx=(4, 0)
        )

        ttk.Label(llm_box, text="Modelo OpenAI/local:", style="Card.TLabel").grid(
            row=2, column=0, sticky="w", padx=(0, 8), pady=4
        )
        self.ent_openai_model = ttk.Entry(llm_box, textvariable=self.var_openai_model)
        self.ent_openai_model.grid(row=2, column=1, sticky="ew", pady=4)

        ttk.Label(llm_box, text="OpenAI Base URL:", style="Card.TLabel").grid(
            row=2, column=2, sticky="w", padx=(14, 8), pady=4
        )
        self.ent_openai_url = ttk.Entry(llm_box, textvariable=self.var_openai_url)
        self.ent_openai_url.grid(row=2, column=3, sticky="ew", pady=4)

        ttk.Label(llm_box, text="OpenAI API Key:", style="Card.TLabel").grid(
            row=3, column=0, sticky="w", padx=(0, 8), pady=4
        )
        self.ent_openai_key = ttk.Entry(llm_box, textvariable=self.var_openai_key)
        self.ent_openai_key.grid(row=3, column=1, sticky="ew", pady=4)

        ttk.Label(llm_box, text="Chunk chars (opcional):", style="Card.TLabel").grid(
            row=3, column=2, sticky="w", padx=(14, 8), pady=4
        )
        ttk.Entry(llm_box, textvariable=self.var_chunk_chars, width=12).grid(
            row=3, column=3, sticky="w", pady=4
        )

        # --- Transcription box ---
        tr_box = ttk.LabelFrame(inner, text="Transcrição (Whisper)", padding=10)
        tr_box.grid(row=1, column=0, sticky="ew", pady=(0, 10))
        tr_box.columnconfigure(1, weight=1)
        tr_box.columnconfigure(3, weight=1)

        ttk.Label(tr_box, text="Engine:", style="Card.TLabel").grid(
            row=0, column=0, sticky="w", padx=(0, 8), pady=4
        )
        ttk.Combobox(
            tr_box,
            textvariable=self.var_whisper_engine,
            values=("faster-whisper", "openai-whisper"),
            state="readonly",
            width=18,
        ).grid(row=0, column=1, sticky="w", pady=4)

        ttk.Label(tr_box, text="Modelo:", style="Card.TLabel").grid(
            row=0, column=2, sticky="w", padx=(14, 8), pady=4
        )
        ttk.Combobox(
            tr_box,
            textvariable=self.var_whisper_model,
            values=("tiny", "base", "small", "medium", "large-v3", "turbo"),
            width=16,
        ).grid(row=0, column=3, sticky="w", pady=4)

        ttk.Label(tr_box, text="Idioma (vazio = auto):", style="Card.TLabel").grid(
            row=1, column=0, sticky="w", padx=(0, 8), pady=4
        )
        ttk.Entry(tr_box, textvariable=self.var_language, width=12).grid(row=1, column=1, sticky="w", pady=4)

        ttk.Checkbutton(
            tr_box,
            text="Usar cache de transcrição",
            variable=self.var_use_cache,
        ).grid(row=1, column=2, columnspan=2, sticky="w", padx=(14, 0), pady=4)

        ttk.Checkbutton(
            tr_box,
            text="Usar servidor whisper.cpp (API)",
            variable=self.var_use_whisper_api,
            command=self._on_whisper_api_toggle,
        ).grid(row=2, column=0, columnspan=2, sticky="w", pady=4)

        ttk.Label(tr_box, text="URL da API:", style="Card.TLabel").grid(
            row=2, column=2, sticky="w", padx=(14, 8), pady=4
        )
        self.ent_whisper_api_url = ttk.Entry(tr_box, textvariable=self.var_whisper_api_url)
        self.ent_whisper_api_url.grid(row=2, column=3, sticky="ew", pady=4)

        ttk.Label(tr_box, text="Pasta de cache:", style="Card.TLabel").grid(
            row=3, column=0, sticky="w", padx=(0, 8), pady=4
        )
        ttk.Entry(tr_box, textvariable=self.var_cache_dir).grid(
            row=3, column=1, columnspan=3, sticky="ew", pady=4
        )

        # --- Video & Subtitles box ---
        vid_box = ttk.LabelFrame(inner, text="Vídeo e legendas", padding=10)
        vid_box.grid(row=2, column=0, sticky="ew", pady=(0, 10))
        vid_box.columnconfigure(1, weight=1)
        vid_box.columnconfigure(3, weight=1)

        ttk.Label(vid_box, text="Enquadramento:", style="Card.TLabel").grid(
            row=0, column=0, sticky="w", padx=(0, 8), pady=4
        )
        ttk.Combobox(
            vid_box, textvariable=self.var_crop, values=("auto", "smart", "center"), state="readonly", width=12
        ).grid(row=0, column=1, sticky="w", pady=4)

        ttk.Label(vid_box, text="Resolução (LxA):", style="Card.TLabel").grid(
            row=0, column=2, sticky="w", padx=(14, 8), pady=4
        )
        ttk.Combobox(
            vid_box,
            textvariable=self.var_resolution,
            values=("1080x1920", "720x1280", "540x960"),
            width=14,
        ).grid(row=0, column=3, sticky="w", pady=4)

        ttk.Label(vid_box, text="Fonte (vazio = Anton):", style="Card.TLabel").grid(
            row=1, column=0, sticky="w", padx=(0, 8), pady=4
        )
        font_wrap = ttk.Frame(vid_box, style="Card.TFrame")
        font_wrap.grid(row=1, column=1, columnspan=3, sticky="ew", pady=4)
        font_wrap.columnconfigure(0, weight=1)
        ttk.Entry(font_wrap, textvariable=self.var_sub_font).grid(row=0, column=0, sticky="ew")
        ttk.Button(font_wrap, text="Procurar…", command=self._browse_font).grid(row=0, column=1, padx=(6, 0))

        ttk.Label(vid_box, text="Palavras por legenda:", style="Card.TLabel").grid(
            row=2, column=0, sticky="w", padx=(0, 8), pady=4
        )
        ttk.Spinbox(vid_box, from_=1, to=12, width=6, textvariable=self.var_sub_words).grid(
            row=2, column=1, sticky="w", pady=4
        )

        ttk.Label(vid_box, text="Tamanho (fração):", style="Card.TLabel").grid(
            row=2, column=2, sticky="w", padx=(14, 8), pady=4
        )
        ttk.Entry(vid_box, textvariable=self.var_sub_size, width=8).grid(row=2, column=3, sticky="w", pady=4)

        ttk.Label(vid_box, text="Posição vertical (0–1):", style="Card.TLabel").grid(
            row=3, column=0, sticky="w", padx=(0, 8), pady=4
        )
        ttk.Entry(vid_box, textvariable=self.var_sub_pos, width=8).grid(row=3, column=1, sticky="w", pady=4)

        ttk.Checkbutton(
            vid_box,
            text="Texto em maiúsculas",
            variable=self.var_sub_uppercase,
        ).grid(row=3, column=2, columnspan=2, sticky="w", padx=(14, 0), pady=4)

        colors = ttk.Frame(vid_box, style="Card.TFrame")
        colors.grid(row=4, column=0, columnspan=4, sticky="w", pady=(6, 2))
        self._build_color_picker(colors, "Cor do texto:", self.var_sub_color, 0)
        self._build_color_picker(colors, "Destaque:", self.var_sub_highlight, 1)
        self._build_color_picker(colors, "Contorno:", self.var_sub_stroke_color, 2)

        sub_fx = ttk.Frame(vid_box, style="Card.TFrame")
        sub_fx.grid(row=5, column=0, columnspan=4, sticky="w", pady=(6, 2))
        ttk.Checkbutton(
            sub_fx,
            text="Animar palavra ativa (pop/escala)",
            variable=self.var_sub_animate,
        ).pack(side="left", padx=(0, 14))
        ttk.Label(sub_fx, text="Escala (1–1,5):", style="Card.TLabel").pack(side="left", padx=(0, 4))
        ttk.Entry(sub_fx, textvariable=self.var_sub_pop_scale, width=6).pack(side="left", padx=(0, 10))
        ttk.Label(sub_fx, text="Duração (ms):", style="Card.TLabel").pack(side="left", padx=(0, 4))
        ttk.Entry(sub_fx, textvariable=self.var_sub_pop_ms, width=6).pack(side="left", padx=(0, 14))
        ttk.Checkbutton(
            sub_fx,
            text="Sombra suave",
            variable=self.var_sub_shadow,
        ).pack(side="left", padx=(0, 14))
        ttk.Checkbutton(
            sub_fx,
            text="Caixa de destaque (pill) na palavra ativa",
            variable=self.var_sub_pill,
        ).pack(side="left")

        # --- Editing polish box ---
        polish_box = ttk.LabelFrame(inner, text="Acabamento da edição", padding=10)
        polish_box.grid(row=3, column=0, sticky="ew", pady=(0, 10))
        polish_box.columnconfigure(1, weight=1)
        polish_box.columnconfigure(3, weight=1)
        polish_box.columnconfigure(5, weight=1)

        toggles = ttk.Frame(polish_box, style="Card.TFrame")
        toggles.grid(row=0, column=0, columnspan=6, sticky="w", pady=(0, 6))
        ttk.Checkbutton(
            toggles,
            text="Ajustar bordas às palavras (snap automático)",
            variable=self.var_snap_words,
        ).pack(side="left", padx=(0, 14))
        ttk.Checkbutton(
            toggles,
            text="Zoom dinâmico sutil (1.0 → 1.06)",
            variable=self.var_dynamic_zoom,
        ).pack(side="left", padx=(0, 14))
        ttk.Checkbutton(
            toggles,
            text="Barra de progresso no rodapé",
            variable=self.var_progress_bar,
        ).pack(side="left")

        ttk.Label(polish_box, text="Respiro início (s):", style="Card.TLabel").grid(
            row=1, column=0, sticky="w", padx=(0, 6), pady=4
        )
        ttk.Entry(polish_box, textvariable=self.var_pad_start, width=7).grid(
            row=1, column=1, sticky="w", pady=4
        )
        ttk.Label(polish_box, text="Respiro fim (s):", style="Card.TLabel").grid(
            row=1, column=2, sticky="w", padx=(12, 6), pady=4
        )
        ttk.Entry(polish_box, textvariable=self.var_pad_end, width=7).grid(
            row=1, column=3, sticky="w", pady=4
        )
        ttk.Label(polish_box, text="Fade-in áudio (s):", style="Card.TLabel").grid(
            row=2, column=0, sticky="w", padx=(0, 6), pady=4
        )
        ttk.Entry(polish_box, textvariable=self.var_audio_fade_in, width=7).grid(
            row=2, column=1, sticky="w", pady=4
        )
        ttk.Label(polish_box, text="Fade-out áudio (s):", style="Card.TLabel").grid(
            row=2, column=2, sticky="w", padx=(12, 6), pady=4
        )
        ttk.Entry(polish_box, textvariable=self.var_audio_fade_out, width=7).grid(
            row=2, column=3, sticky="w", pady=4
        )
        ttk.Label(polish_box, text="Fade-out vídeo (s):", style="Card.TLabel").grid(
            row=2, column=4, sticky="w", padx=(12, 6), pady=4
        )
        ttk.Entry(polish_box, textvariable=self.var_video_fade_out, width=7).grid(
            row=2, column=5, sticky="w", pady=4
        )
        ttk.Label(polish_box, text="Motor de render:", style="Card.TLabel").grid(
            row=3, column=0, sticky="w", padx=(0, 6), pady=4
        )
        ttk.Combobox(
            polish_box,
            textvariable=self.var_render_engine,
            values=("ffmpeg", "moviepy"),
            state="readonly",
            width=11,
        ).grid(row=3, column=1, sticky="w", pady=4)
        ttk.Label(polish_box, text="Encoder H.264:", style="Card.TLabel").grid(
            row=3, column=2, sticky="w", padx=(12, 6), pady=4
        )
        ttk.Combobox(
            polish_box,
            textvariable=self.var_video_encoder,
            values=("auto", "h264_nvenc", "h264_qsv", "h264_amf", "libx264"),
            state="readonly",
            width=13,
        ).grid(row=3, column=3, sticky="w", pady=4)

        # Reload button
        btn_row = ttk.Frame(inner, style="Card.TFrame")
        btn_row.grid(row=4, column=0, sticky="ew", pady=(2, 6))
        ttk.Button(
            btn_row,
            text="Recarregar valores do .env",
            command=lambda: self._load_settings_into_vars(Settings.from_env()),
        ).pack(side="left")

    def _build_color_picker(self, parent: ttk.Frame, label: str, var: tk.StringVar, col: int) -> None:
        base = col * 3
        ttk.Label(parent, text=label, style="Card.TLabel").grid(
            row=0, column=base, sticky="w", padx=(0 if col == 0 else 16, 6)
        )
        ttk.Entry(parent, textvariable=var, width=10).grid(row=0, column=base + 1)
        ttk.Button(parent, text="Cor…", width=5, command=lambda v=var: self._pick_color(v)).grid(
            row=0, column=base + 2, padx=(4, 0)
        )

    def _build_transcript_tab(self) -> None:
        f = self.tab_transcript
        f.columnconfigure(0, weight=1)
        f.rowconfigure(0, weight=1)

        self.txt_transcript = scrolledtext.ScrolledText(
            f,
            wrap="word",
            font=("Consolas", 9),
            state="disabled",
            relief="solid",
            bd=1,
        )
        self.txt_transcript.grid(row=0, column=0, sticky="nsew")

        bar = ttk.Frame(f, style="Card.TFrame", padding=(0, 8, 0, 0))
        bar.grid(row=1, column=0, sticky="ew")
        ttk.Label(
            bar,
            text="Use os tempos [início-fim] caso queira ajustar ou adicionar trechos manualmente.",
            style="CardMuted.TLabel",
        ).pack(side="left")
        ttk.Button(bar, text="Abrir arquivo .txt", command=self._open_transcript_file).pack(side="right")

    def _build_footer(self) -> None:
        footer = ttk.Frame(self.root, padding=(16, 4, 16, 12))
        footer.grid(row=2, column=0, sticky="ew")
        footer.columnconfigure(0, weight=1)

        # Progress bar row
        prog_row = ttk.Frame(footer)
        prog_row.grid(row=0, column=0, sticky="ew", pady=(0, 4))
        prog_row.columnconfigure(0, weight=1)
        ttk.Label(prog_row, textvariable=self.var_status, font=("Segoe UI", 9, "bold")).grid(
            row=0, column=0, sticky="w"
        )
        ttk.Label(prog_row, textvariable=self.var_detail, style="Muted.TLabel").grid(
            row=0, column=1, sticky="e", padx=(10, 12)
        )
        ttk.Label(prog_row, textvariable=self.var_pct, font=("Segoe UI", 9, "bold"), width=7, anchor="e").grid(
            row=0, column=2, sticky="e"
        )

        self.progress_bar = ttk.Progressbar(footer, orient="horizontal", mode="determinate", maximum=100.0)
        self.progress_bar.grid(row=1, column=0, sticky="ew", pady=(0, 8))

        # Log area
        log_head = ttk.Frame(footer)
        log_head.grid(row=2, column=0, sticky="ew")
        ttk.Label(log_head, text="Log", style="Muted.TLabel").pack(side="left")
        ttk.Button(log_head, text="Limpar log", command=self._clear_log).pack(side="right")

        self.txt_log = scrolledtext.ScrolledText(
            footer,
            height=7,
            wrap="word",
            font=("Consolas", 9),
            bg=LOG_BG,
            fg=LOG_FG,
            insertbackground=LOG_FG,
            relief="flat",
            state="disabled",
        )
        self.txt_log.grid(row=3, column=0, sticky="ew", pady=(4, 0))

    # ------------------------------------------------------------------
    # Settings conversion & UI callbacks
    # ------------------------------------------------------------------

    def _load_settings_into_vars(self, s: Settings) -> None:
        self.var_backend.set(s.backend)
        self.var_gemini_model.set(s.gemini_model)
        self.var_gemini_key.set(s.gemini_api_key or "")
        self.var_openai_url.set(s.openai_base_url)
        self.var_openai_model.set(s.openai_model)
        self.var_openai_key.set(s.openai_api_key)
        self.var_chunk_chars.set(str(s.chunk_chars) if s.chunk_chars else "")
        self.var_temperature.set(f"{s.temperature:g}")

        self.var_whisper_engine.set(s.whisper_engine)
        self.var_whisper_model.set(s.whisper_model)
        self.var_language.set(s.language or "")
        self.var_use_whisper_api.set(s.use_whisper_api)
        self.var_whisper_api_url.set(s.whisper_api_url)
        self.var_use_cache.set(s.use_cache)
        self.var_cache_dir.set(str(s.cache_dir))

        self.var_count.set(str(s.count or 1))
        self.var_min_s.set(f"{s.min_seconds:g}")
        self.var_max_s.set(f"{s.max_seconds:g}")
        self.var_crop.set(s.crop)
        self.var_resolution.set(f"{s.width}x{s.height}")

        self.var_sub_font.set(s.subtitles.font or "")
        self.var_sub_words.set(str(s.subtitles.max_words))
        self.var_sub_size.set(f"{s.subtitles.size:g}")
        self.var_sub_pos.set(f"{s.subtitles.position:g}")
        self.var_sub_color.set(s.subtitles.color)
        self.var_sub_highlight.set(s.subtitles.highlight)
        self.var_sub_stroke_color.set(s.subtitles.stroke_color)
        self.var_sub_uppercase.set(s.subtitles.uppercase)
        self.var_sub_animate.set(s.subtitles.animate)
        self.var_sub_pop_scale.set(f"{s.subtitles.pop_scale:g}")
        self.var_sub_pop_ms.set(str(s.subtitles.pop_ms))
        self.var_sub_shadow.set(s.subtitles.shadow)
        self.var_sub_pill.set(s.subtitles.pill)

        self.var_snap_words.set(s.snap_words)
        self.var_pad_start.set(f"{s.pad_start:g}")
        self.var_pad_end.set(f"{s.pad_end:g}")
        self.var_audio_fade_in.set(f"{s.audio_fade_in:g}")
        self.var_audio_fade_out.set(f"{s.audio_fade_out:g}")
        self.var_video_fade_out.set(f"{s.video_fade_out:g}")
        self.var_dynamic_zoom.set(s.dynamic_zoom)
        self.var_progress_bar.set(s.progress_bar)
        self.var_render_engine.set(s.render_engine)
        self.var_video_encoder.set(s.video_encoder)

        self._on_backend_change()
        self._on_whisper_api_toggle()

    def _build_settings(self) -> Settings:
        try:
            count = max(1, int(self.var_count.get().strip()))
        except ValueError as exc:
            raise ValueError("Nº de Shorts deve ser um número inteiro.") from exc
        try:
            min_s = float(self.var_min_s.get().strip().replace(",", "."))
            max_s = float(self.var_max_s.get().strip().replace(",", "."))
        except ValueError as exc:
            raise ValueError("Duração mínima e máxima devem ser números em segundos.") from exc
        if min_s <= 0 or max_s <= 0 or min_s > max_s:
            raise ValueError("Verifique as durações: mínima deve ser > 0 e menor ou igual à máxima.")

        res_raw = self.var_resolution.get().strip().lower()
        try:
            w, h = (int(v) for v in res_raw.split("x"))
            if w <= 0 or h <= 0:
                raise ValueError
        except ValueError as exc:
            raise ValueError(f"Resolução deve ser LxA (ex.: 1080x1920), não {res_raw!r}.") from exc
        w, h = w - w % 2, h - h % 2

        chunk_raw = self.var_chunk_chars.get().strip()
        chunk_chars = int(chunk_raw) if chunk_raw else None
        temp = float(self.var_temperature.get().strip().replace(",", "."))
        sub_words = max(1, int(self.var_sub_words.get().strip()))
        sub_size = float(self.var_sub_size.get().strip().replace(",", "."))
        sub_pos = float(self.var_sub_pos.get().strip().replace(",", "."))
        cache_raw = self.var_cache_dir.get().strip()

        try:
            pad_start = max(0.0, float(self.var_pad_start.get().strip().replace(",", ".")))
            pad_end = max(0.0, float(self.var_pad_end.get().strip().replace(",", ".")))
            audio_fade_in = max(0.0, float(self.var_audio_fade_in.get().strip().replace(",", ".")))
            audio_fade_out = max(0.0, float(self.var_audio_fade_out.get().strip().replace(",", ".")))
            video_fade_out = max(0.0, float(self.var_video_fade_out.get().strip().replace(",", ".")))
        except ValueError as exc:
            raise ValueError("Os tempos de respiro e fade devem ser números em segundos (>= 0).") from exc

        try:
            sub_pop_scale = float(self.var_sub_pop_scale.get().strip().replace(",", "."))
            sub_pop_ms = int(self.var_sub_pop_ms.get().strip())
        except ValueError as exc:
            raise ValueError("A escala e a duração (ms) da animação devem ser números.") from exc

        style = SubtitleStyle(
            font=self.var_sub_font.get().strip() or None,
            size=sub_size,
            color=self.var_sub_color.get().strip() or "white",
            highlight=self.var_sub_highlight.get().strip() or "#FFD400",
            stroke_color=self.var_sub_stroke_color.get().strip() or "black",
            position=sub_pos,
            max_words=sub_words,
            uppercase=self.var_sub_uppercase.get(),
            animate=self.var_sub_animate.get(),
            pop_scale=sub_pop_scale,
            pop_ms=sub_pop_ms,
            shadow=self.var_sub_shadow.get(),
            pill=self.var_sub_pill.get(),
        )
        return Settings(
            backend=self.var_backend.get().strip().lower(),
            gemini_api_key=self.var_gemini_key.get().strip() or None,
            gemini_model=self.var_gemini_model.get().strip() or "gemini-2.5-flash",
            openai_base_url=self.var_openai_url.get().strip() or "http://localhost:11434/v1",
            openai_model=self.var_openai_model.get().strip() or "qwen3:30b",
            openai_api_key=self.var_openai_key.get().strip() or "none",
            chunk_chars=chunk_chars,
            temperature=temp,
            use_whisper_api=self.var_use_whisper_api.get(),
            whisper_api_url=self.var_whisper_api_url.get().strip() or "http://localhost:9191/inference",
            whisper_engine=self.var_whisper_engine.get().strip().lower(),
            whisper_model=self.var_whisper_model.get().strip() or "base",
            language=self.var_language.get().strip() or None,
            cache_dir=Path(cache_raw).expanduser() if cache_raw else Path.home() / ".cache" / "miscoshorts",
            use_cache=self.var_use_cache.get(),
            count=count,
            min_seconds=min_s,
            max_seconds=max_s,
            width=w,
            height=h,
            crop=self.var_crop.get().strip().lower() or "auto",
            subtitles=style,
            snap_words=self.var_snap_words.get(),
            pad_start=pad_start,
            pad_end=pad_end,
            audio_fade_in=audio_fade_in,
            audio_fade_out=audio_fade_out,
            video_fade_out=video_fade_out,
            dynamic_zoom=self.var_dynamic_zoom.get(),
            progress_bar=self.var_progress_bar.get(),
            render_engine=self.var_render_engine.get().strip().lower() or "ffmpeg",
            video_encoder=self.var_video_encoder.get().strip().lower() or "auto",
        )

    def _on_mode_change(self) -> None:
        is_manual = self.var_mode.get() == "manual"
        for child in self.auto_frame.winfo_children():
            child.configure(state="disabled" if is_manual else "normal")
        for child in self.manual_frame.winfo_children():
            child.configure(state="normal" if is_manual else "disabled")

    def _on_backend_change(self) -> None:
        is_gemini = self.var_backend.get() == "gemini"
        self.ent_gemini_model.configure(state="normal" if is_gemini else "disabled")
        self.ent_gemini_key.configure(state="normal" if is_gemini else "disabled")
        self.ent_openai_model.configure(state="disabled" if is_gemini else "normal")
        self.ent_openai_url.configure(state="disabled" if is_gemini else "normal")
        self.ent_openai_key.configure(state="disabled" if is_gemini else "normal")

    def _on_whisper_api_toggle(self) -> None:
        self.ent_whisper_api_url.configure(state="normal" if self.var_use_whisper_api.get() else "disabled")

    def _toggle_api_key(self) -> None:
        self._show_key = not self._show_key
        self.ent_gemini_key.configure(show="" if self._show_key else "•")

    def _browse_source(self) -> None:
        path = filedialog.askopenfilename(
            title="Escolher vídeo",
            filetypes=[
                ("Vídeos", "*.mp4 *.mkv *.mov *.avi *.webm *.m4v"),
                ("Todos os arquivos", "*.*"),
            ],
        )
        if path:
            self.var_source.set(path)

    def _browse_output(self) -> None:
        path = filedialog.asksaveasfilename(
            title="Salvar Short como",
            defaultextension=".mp4",
            initialfile=Path(self.var_output.get() or "short_con_subs.mp4").name,
            filetypes=[("Vídeo MP4", "*.mp4"), ("Todos os arquivos", "*.*")],
        )
        if path:
            self.var_output.set(path)

    def _browse_font(self) -> None:
        path = filedialog.askopenfilename(
            title="Escolher fonte",
            filetypes=[("Fontes", "*.ttf *.otf *.ttc"), ("Todos os arquivos", "*.*")],
        )
        if path:
            self.var_sub_font.set(path)

    def _pick_color(self, var: tk.StringVar) -> None:
        _, hex_color = colorchooser.askcolor(initialcolor=var.get() or "#FFFFFF", title="Escolher cor")
        if hex_color:
            var.set(hex_color.upper())

    def _open_transcript_file(self) -> None:
        if self._transcript_file and self._transcript_file.exists():
            _open_path(self._transcript_file)
        else:
            messagebox.showinfo("Transcrição", "Nenhum arquivo de transcrição gerado ainda.")

    # ------------------------------------------------------------------
    # Logging & progress queue
    # ------------------------------------------------------------------

    def _append_log(self, msg: str) -> None:
        self.txt_log.configure(state="normal")
        self.txt_log.insert("end", msg.rstrip() + "\n")
        self.txt_log.see("end")
        self.txt_log.configure(state="disabled")

    def _clear_log(self) -> None:
        self.txt_log.configure(state="normal")
        self.txt_log.delete("1.0", "end")
        self.txt_log.configure(state="disabled")

    def _set_busy(self, busy: bool) -> None:
        self._busy = busy
        state = "disabled" if busy else "normal"
        self.btn_analyze.configure(state=state)
        self.btn_render_main.configure(state=state)
        self.btn_render_proposals.configure(state=state)

    def _set_progress(self, pct: float | None, detail: str = "", mode: str = "determinate") -> None:
        if mode != self._progress_mode:
            self._progress_mode = mode
            self.progress_bar.configure(mode=mode)
            if mode == "indeterminate":
                self.progress_bar.start(12)
            else:
                self.progress_bar.stop()
        if mode == "indeterminate":
            self.var_pct.set("…")
            self.var_detail.set(detail)
        else:
            value = 0.0 if pct is None else max(0.0, min(100.0, pct))
            self.progress_bar["value"] = value
            self.var_pct.set(f"{value:5.1f}%")
            self.var_detail.set(detail)

    def _poll_queue(self) -> None:
        try:
            while True:
                kind, payload = self._queue.get_nowait()
                if kind == "log":
                    self._append_log(str(payload))
                elif kind == "status":
                    self.var_status.set(str(payload))
                elif kind == "progress":
                    pct, detail, mode = payload
                    self._set_progress(pct, detail, mode)
                elif kind == "analyzed":
                    self._on_analyzed(payload)
                elif kind == "rendered":
                    self._on_rendered(payload)
                elif kind == "error":
                    self._set_progress(0.0, "", "determinate")
                    self.var_status.set("Erro")
                    self._append_log(f"ERRO: {payload}")
                    messagebox.showerror("Erro", str(payload))
                elif kind == "done":
                    self._set_busy(False)
        except queue.Empty:
            pass
        self.root.after(80, self._poll_queue)

    def _emit_log(self, *args, **_kwargs) -> None:
        text = " ".join(str(a) for a in args)
        self._queue.put(("log", text))

    def _emit_status(self, text: str) -> None:
        self._queue.put(("status", text))

    def _emit_progress(self, pct: float | None, detail: str = "", mode: str = "determinate") -> None:
        self._queue.put(("progress", (pct, detail, mode)))

    # ------------------------------------------------------------------
    # Proposals table & editing
    # ------------------------------------------------------------------

    def _refresh_tree(self) -> None:
        self.tree.delete(*self.tree.get_children())
        for i, item in enumerate(self._proposals):
            c = item.clip
            score = f"{c.score:g}" if c.score else "-"
            self.tree.insert(
                "",
                "end",
                iid=str(i),
                values=(
                    "[x]" if item.selected else "[ ]",
                    i + 1,
                    score,
                    format_time(c.start),
                    format_time(c.end),
                    f"{c.duration:.1f}s",
                    c.title or "(Sem título)",
                ),
            )
        if self._selected_idx is not None and 0 <= self._selected_idx < len(self._proposals):
            self.tree.selection_set(str(self._selected_idx))

    def _load_editor(self, idx: int | None) -> None:
        self._selected_idx = idx
        if idx is None or not (0 <= idx < len(self._proposals)):
            self.var_edit_title.set("")
            self.var_edit_start.set("")
            self.var_edit_end.set("")
            self.var_edit_score.set("")
            self.var_edit_hashtags.set("")
            self.txt_edit_reason.delete("1.0", "end")
            self.txt_edit_desc.delete("1.0", "end")
            return
        c = self._proposals[idx].clip
        self.var_edit_title.set(c.title)
        self.var_edit_start.set(format_time(c.start))
        self.var_edit_end.set(format_time(c.end))
        self.var_edit_score.set(f"{c.score:g}" if c.score else "")
        self.var_edit_hashtags.set(" ".join(c.hashtags))
        self.txt_edit_reason.delete("1.0", "end")
        self.txt_edit_reason.insert("1.0", c.reason)
        self.txt_edit_desc.delete("1.0", "end")
        self.txt_edit_desc.insert("1.0", c.description)

    def _on_tree_select(self, _event=None) -> None:
        sel = self.tree.selection()
        self._load_editor(int(sel[0]) if sel else None)

    def _on_tree_click(self, event) -> None:
        col = self.tree.identify_column(event.x)
        row = self.tree.identify_row(event.y)
        if col == "#1" and row:
            idx = int(row)
            self._proposals[idx].selected = not self._proposals[idx].selected
            self._refresh_tree()
            self.tree.selection_set(row)

    def _set_all_selected(self, value: bool) -> None:
        for item in self._proposals:
            item.selected = value
        self._refresh_tree()

    def _add_manual_proposal(self) -> None:
        start = 0.0
        end = min(30.0, self._duration) if self._duration else 30.0
        if self.var_manual_start.get().strip() and self.var_manual_end.get().strip():
            try:
                start = parse_time(self.var_manual_start.get())
                end = parse_time(self.var_manual_end.get())
            except ValueError:
                pass
        self._proposals.append(_ProposalItem(Clip(start=start, end=end, title="Trecho manual"), True))
        self._selected_idx = len(self._proposals) - 1
        self._refresh_tree()
        self._load_editor(self._selected_idx)

    def _remove_selected_proposal(self) -> None:
        if self._selected_idx is None or not (0 <= self._selected_idx < len(self._proposals)):
            return
        del self._proposals[self._selected_idx]
        self._selected_idx = None
        self._refresh_tree()
        self._load_editor(None)

    def _apply_proposal_edit(self) -> None:
        if self._selected_idx is None or not (0 <= self._selected_idx < len(self._proposals)):
            return
        try:
            start = parse_time(self.var_edit_start.get())
            end = parse_time(self.var_edit_end.get())
            score_raw = self.var_edit_score.get().strip().replace(",", ".")
            score = float(score_raw) if score_raw else 0.0
        except ValueError as exc:
            messagebox.showwarning("Valor inválido", str(exc))
            return

        clip = Clip(
            start=start,
            end=end,
            title=self.var_edit_title.get().strip(),
            score=score,
            reason=self.txt_edit_reason.get("1.0", "end").strip(),
            description=self.txt_edit_desc.get("1.0", "end").strip(),
            hashtags=[
                t if t.startswith("#") else f"#{t}" for t in self.var_edit_hashtags.get().strip().split()
            ],
        )
        problems = validate_clip(clip, self._duration, 0, float("inf"))
        if problems:
            messagebox.showwarning("Trecho inválido", "\n".join(problems))
            return
        self._proposals[self._selected_idx].clip = clip
        self._refresh_tree()
        self._load_editor(self._selected_idx)

    # ------------------------------------------------------------------
    # Pipeline actions (background threads)
    # ------------------------------------------------------------------

    def _cleanup_source(self) -> None:
        if self._source is not None and self._source.temp_dir is not None:
            shutil.rmtree(self._source.temp_dir, ignore_errors=True)
        self._source = None
        self._source_input = ""

    def _start_analyze(self) -> None:
        if self._busy:
            return
        source_str = self.var_source.get().strip()
        output_str = self.var_output.get().strip()
        if not source_str:
            messagebox.showwarning("Atenção", "Informe uma URL do YouTube ou escolha um vídeo local.")
            return
        if not output_str:
            messagebox.showwarning("Atenção", "Informe o caminho do arquivo de saída (.mp4).")
            return
        try:
            settings = self._build_settings()
        except ValueError as exc:
            messagebox.showwarning("Configuração inválida", str(exc))
            return

        manual_range: tuple[str, str] | None = None
        if self.var_mode.get() == "manual":
            s_raw = self.var_manual_start.get().strip()
            e_raw = self.var_manual_end.get().strip()
            if not s_raw or not e_raw:
                messagebox.showwarning("Atenção", "No modo manual, preencha os tempos de início e fim.")
                return
            try:
                parse_time(s_raw)
                parse_time(e_raw)
            except ValueError as exc:
                messagebox.showwarning("Tempo inválido", str(exc))
                return
            manual_range = (s_raw, e_raw)

        rs_raw = self.var_range_start.get().strip()
        re_raw = self.var_range_end.get().strip()
        try:
            range_start = parse_time(rs_raw) if rs_raw else None
            range_end = parse_time(re_raw) if re_raw else None
        except ValueError as exc:
            messagebox.showwarning("Período inválido", str(exc))
            return
        if range_start is not None and range_end is not None and range_end <= range_start:
            messagebox.showwarning("Período inválido", "O fim do período deve ser maior que o início.")
            return

        self._cleanup_source()
        self._set_busy(True)
        self._emit_status("Iniciando...")
        self._emit_progress(0.0, "", "determinate")

        thread = threading.Thread(
            target=self._worker_analyze,
            args=(source_str, Path(output_str), settings, manual_range, range_start, range_end),
            daemon=True,
        )
        thread.start()

    def _worker_analyze(
        self,
        source_str: str,
        output: Path,
        settings: Settings,
        manual_range: tuple[str, str] | None,
        range_start: float | None = None,
        range_end: float | None = None,
    ) -> None:
        source = None
        video = None
        try:
            from engine.ai.llm import find_clips, format_transcript
            from engine.media.download import get_source
            from engine.media.transcribe import engine_label, transcribe

            self._emit_status("Obtendo vídeo...")
            self._emit_progress(0.0, "", "determinate")
            source = get_source(
                source_str,
                log=self._emit_log,
                progress=lambda pct, detail: self._emit_progress(pct, detail, "determinate"),
                cache_dir=settings.cache_dir,
                cache_ttl_days=settings.cache_ttl_days,
                use_cache=settings.use_cache,
            )

            self._emit_status("Lendo duração do vídeo...")
            from engine.render.ffmpeg_render import ffmpeg_available, probe_video

            if settings.render_engine == "ffmpeg" and ffmpeg_available():
                duration = probe_video(source.path).duration
            else:
                from moviepy import VideoFileClip

                video = VideoFileClip(str(source.path))
                duration = float(video.duration)
                video.close()
                video = None

            if range_start is not None and range_start >= duration:
                raise ValueError(
                    f"Início do período ({format_time(range_start)}) ultrapassa a duração ({format_time(duration)})."
                )
            if range_end is not None and range_end > duration:
                range_end = duration
            if range_start is not None or range_end is not None:
                self._emit_log(
                    f"Processando apenas o período selecionado: "
                    f"{format_time(range_start or 0.0)} → {format_time(range_end if range_end is not None else duration)}"
                )

            self._emit_status(f"Transcrevendo com {engine_label(settings)}...")
            if settings.whisper_engine == "faster-whisper" and not settings.use_whisper_api:
                self._emit_progress(0.0, "Preparando áudio / modelo...", "determinate")
            else:
                self._emit_progress(None, "Aguarde a transcrição...", "indeterminate")

            transcript = transcribe(
                source.path,
                source.id,
                settings,
                log=self._emit_log,
                progress=lambda pct, detail: self._emit_progress(pct, detail, "determinate"),
                start=range_start,
                end=range_end,
            )

            transcript_file = output.parent / "transcripcion_completa.txt"
            transcript_file.parent.mkdir(parents=True, exist_ok=True)
            transcript_file.write_text(
                f"URL: {source_str}\n{transcript['text']}\n",
                encoding="utf-8",
            )
            self._emit_log(f"Transcrição salva em: {transcript_file}")

            if manual_range is not None:
                clip = Clip(parse_time(manual_range[0]), parse_time(manual_range[1]), title="Trecho manual")
                problems = validate_clip(clip, duration, 0, float("inf"))
                if problems:
                    raise ValueError("; ".join(problems))
                proposals = [clip]
                self._emit_log(
                    f"Trecho manual validado: {format_time(clip.start)} → {format_time(clip.end)}"
                )
            else:
                self._emit_status(f"Consultando IA ({settings.llm_model})...")
                self._emit_progress(None, "Analisando transcrição...", "indeterminate")
                proposals = find_clips(
                    transcript["segments"],
                    settings,
                    duration=duration,
                    log=self._emit_log,
                )
                if proposals:
                    self._emit_log(f"{len(proposals)} proposta(s) encontrada(s).")
                else:
                    self._emit_log("A IA não propôs nenhum trecho válido. Adicione manualmente.")

            self._queue.put(
                (
                    "analyzed",
                    {
                        "source": source,
                        "source_input": source_str,
                        "transcript": transcript,
                        "transcript_file": transcript_file,
                        "formatted": format_transcript(transcript["segments"]),
                        "duration": duration,
                        "proposals": proposals,
                    },
                )
            )
            source = None  # ownership transferred to UI
        except Exception as exc:
            if video is not None:
                video.close()
            if source is not None and source.temp_dir is not None:
                shutil.rmtree(source.temp_dir, ignore_errors=True)
            self._queue.put(("error", str(exc)))
        finally:
            self._queue.put(("done", None))

    def _on_analyzed(self, payload: dict) -> None:
        self._source = payload["source"]
        self._source_input = payload["source_input"]
        self._transcript = payload["transcript"]
        self._transcript_file = payload["transcript_file"]
        self._duration = payload["duration"]
        self._proposals = [_ProposalItem(c, True) for c in payload["proposals"]]
        self._selected_idx = 0 if self._proposals else None

        self.txt_transcript.configure(state="normal")
        self.txt_transcript.delete("1.0", "end")
        self.txt_transcript.insert("1.0", payload["formatted"])
        self.txt_transcript.configure(state="disabled")

        self._refresh_tree()
        self._load_editor(self._selected_idx)
        self._set_progress(100.0, f"Vídeo: {format_time(self._duration)}", "determinate")
        self.var_status.set("Análise concluída — revise os trechos e clique em Renderizar")
        self.notebook.select(self.tab_proposals)

    def _start_render(self) -> None:
        if self._busy:
            return
        if self._source is None or self._transcript is None:
            messagebox.showinfo("Aviso", "Execute primeiro o passo '1. Transcrever e analisar'.")
            return
        if self.var_source.get().strip() != self._source_input:
            messagebox.showwarning(
                "Fonte alterada",
                "Você alterou a fonte de vídeo. Clique em '1. Transcrever e analisar' novamente.",
            )
            return

        selected = [item.clip for item in self._proposals if item.selected]
        if not selected:
            messagebox.showwarning("Nenhum trecho", "Marque pelo menos um trecho na aba 'Propostas'.")
            return

        output_str = self.var_output.get().strip()
        if not output_str:
            messagebox.showwarning("Atenção", "Informe o arquivo de saída (.mp4).")
            return
        try:
            settings = self._build_settings()
        except ValueError as exc:
            messagebox.showwarning("Configuração inválida", str(exc))
            return

        self._set_busy(True)
        self._emit_status("Preparando renderização...")
        self._emit_progress(0.0, "", "determinate")

        thread = threading.Thread(
            target=self._worker_render,
            args=(self._source, self._transcript["segments"], selected, Path(output_str), settings),
            daemon=True,
        )
        thread.start()

    def _worker_render(
        self,
        source,
        segments: list[dict],
        clips: list[Clip],
        output: Path,
        settings: Settings,
    ) -> None:
        video = None
        try:
            from engine.render.ffmpeg_render import ffmpeg_available, render_clip_ffmpeg

            use_ffmpeg = settings.render_engine == "ffmpeg" and ffmpeg_available()
            if not use_ffmpeg:
                from moviepy import VideoFileClip

                from engine.render.moviepy_render import render_clip

                video = VideoFileClip(str(source.path))

            paths = output_paths(output, len(clips))
            rendered: list[Path] = []
            total = len(clips)

            for i, (clip, path) in enumerate(zip(clips, paths, strict=True), 1):
                self._emit_status(f"Renderizando Short {i}/{total}...")
                self._emit_progress(0.0, f"{format_time(clip.start)} → {format_time(clip.end)}", "determinate")
                self._emit_log(
                    f"\nRenderizando Short {i}/{total}: {format_time(clip.start)} → {format_time(clip.end)} em {path}"
                )
                if use_ffmpeg:
                    render_clip_ffmpeg(
                        source.path,
                        clip,
                        segments,
                        path,
                        settings,
                        log=self._emit_log,
                        progress=lambda pct, detail, idx=i: self._emit_progress(
                            pct, f"[{idx}/{total}] {detail}", "determinate"
                        ),
                    )
                else:
                    logger = _make_moviepy_logger(
                        lambda pct, detail, idx=i: self._emit_progress(
                            pct, f"[{idx}/{total}] {detail}", "determinate"
                        )
                    )
                    render_clip(
                        video,
                        clip,
                        segments,
                        path,
                        settings,
                        log=self._emit_log,
                        logger=logger,
                    )
                write_metadata(path.with_suffix(".json"), clip, source)
                rendered.append(path)
                self._emit_log(f"Vídeo pronto: {path}")
                if clip.title:
                    self._emit_log(f"   Título: {clip.title}")

            self._queue.put(("rendered", rendered))
        except Exception as exc:
            self._queue.put(("error", str(exc)))
        finally:
            if video is not None:
                video.close()
            self._queue.put(("done", None))

    def _on_rendered(self, paths: list[Path]) -> None:
        self._set_progress(100.0, f"{len(paths)} vídeo(s) salvo(s)", "determinate")
        self.var_status.set("Renderização concluída!")
        joined = "\n".join(str(p) for p in paths)
        if messagebox.askyesno(
            "Concluído",
            f"Renderização finalizada!\n\n{joined}\n\nDeseja abrir a pasta de saída?",
        ):
            _open_path(paths[0])

    # ------------------------------------------------------------------
    # Shutdown
    # ------------------------------------------------------------------

    def _on_close(self) -> None:
        if self._busy:
            if not messagebox.askyesno(
                "Tarefa em andamento",
                "Ainda existe uma tarefa rodando. Deseja realmente sair?",
            ):
                return
        self._cleanup_source()
        self.root.destroy()


def main() -> int:
    _enable_dpi_awareness()
    root = tk.Tk()
    MiscoshortsApp(root)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
