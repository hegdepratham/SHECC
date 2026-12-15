#!/usr/bin/env python3
"""
chess_ui.py - Chess.com-styled Standalone Desktop App for chess_clone
Features:
  - Clean Home Page to launch Play vs Bot, 2 Players, Analysis, or Board Editor
  - Live Evaluation Bar active in ALL modes (without spoiling best move during matches)
  - Auto-syncs games played in the tool into the local clone DB (duplicate-free)
  - One-click Chess.com Sync on Home Page (no double verification)
  - Board Rotate + Lock Board Side, all-64 cell labels (a1..h8), last-move + right-drag arrows
  - Interactive (i) info tooltips explaining every feature
"""

import json
import queue
import shutil
import subprocess
import sys
import threading
import tkinter as tk
from datetime import datetime, timezone
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk

import chess
import chess.engine
import chess.pgn
from PIL import Image, ImageTk

if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
    BUNDLE_DIR = Path(sys._MEIPASS)
    USER_DIR = Path(sys.executable).resolve().parent
else:
    BUNDLE_DIR = Path(__file__).resolve().parent.parent
    USER_DIR = BUNDLE_DIR
    if str(BUNDLE_DIR / "tools") not in sys.path:
        sys.path.insert(0, str(BUNDLE_DIR / "tools"))

from chess_db import ChessProfileDB  # noqa: E402
from memory_explain import HistoricalMemoryIndex, explain_move_decision, format_explanation_text  # noqa: E402
from move_selector import PersonalityMoveSelector, SelectorConfig, get_engine_candidate_scores  # noqa: E402
from profile_history import (  # noqa: E402
    apply_imported_bundle,
    compare_profiles,
    export_profile_bundle,
    format_profile_diff,
    list_profile_history,
    load_snapshot_profile,
    parse_and_validate_bundle,
    record_profile_snapshot,
)
from profile_lifecycle import (  # noqa: E402
    ConsentRequiredError,
    ProfileManager,
    detect_profile_drift,
    promote_candidate_profile,
    rollback_profile,
    shadow_evaluate_candidate,
)


def _resolve_data_file(rel: str) -> Path:
    user_p = USER_DIR / rel
    if user_p.exists():
        return user_p
    return BUNDLE_DIR / rel


ENGINE_EXE = BUNDLE_DIR / "chess_clone.exe"
PIECES_DIR = BUNDLE_DIR / "assets" / "pieces"

USER_DATA_DIR = USER_DIR / "data"
USER_DB_PATH = USER_DATA_DIR / "db_state.json.gz"
USER_STYLE_JSON = USER_DATA_DIR / "style_profile.json"
USER_BOOK_TSV = USER_DATA_DIR / "opening_book.tsv"
USER_PGN_PATH = USER_DATA_DIR / "my_games.pgn"
PLAYED_PGN = USER_DATA_DIR / "played_games.pgn"
USER_HISTORY_DIR = USER_DATA_DIR / "profile_history"

DEFAULT_POLICY_WEIGHTS_17 = [
    2.24, 2.46, 2.20, 2.11, 1.24, 1.82, 0.74, 0.51, -0.12, 1.00, -0.63,
    -1.98, 0.59, 0.76, 0.72, 0.58, -0.30,
]

BOARD_THEMES = {
    "Midnight": {
        "light": "#dce4ef",
        "dark": "#4d6480",
        "last_light": "#fde68a",
        "last_dark": "#84a59d",
        "sel_light": "#fde68a",
        "sel_dark": "#94b49f",
        "dot_light": "#b6c4d6",
        "dot_dark": "#394d66",
        "lbl_on_light": "#4d6480",
        "lbl_on_dark": "#dce4ef",
        "best_arrow": "#38bdf8",
        "last_arrow": "#f59e0b",
        "user_arrow": "#fb7185",
    },
    "Obsidian Steel": {
        "light": "#cfd8e3",
        "dark": "#334155",
        "last_light": "#fef08a",
        "last_dark": "#64748b",
        "sel_light": "#fef08a",
        "sel_dark": "#64748b",
        "dot_light": "#aeb9c7",
        "dot_dark": "#243040",
        "lbl_on_light": "#334155",
        "lbl_on_dark": "#cfd8e3",
        "best_arrow": "#38bdf8",
        "last_arrow": "#f59e0b",
        "user_arrow": "#f97316",
    },
    "Walnut Studio": {
        "light": "#f0d9b5",
        "dark": "#9c6b49",
        "last_light": "#f7ec75",
        "last_dark": "#c9a649",
        "sel_light": "#f7ec75",
        "sel_dark": "#c9a649",
        "dot_light": "#d6be9a",
        "dot_dark": "#7d5336",
        "lbl_on_light": "#85583a",
        "lbl_on_dark": "#f0d9b5",
        "best_arrow": "#38bdf8",
        "last_arrow": "#d97706",
        "user_arrow": "#3b82f6",
    },
    "Emerald Classic": {
        "light": "#eaeed5",
        "dark": "#567d62",
        "last_light": "#f5f682",
        "last_dark": "#9eb85b",
        "sel_light": "#f5f682",
        "sel_dark": "#9eb85b",
        "dot_light": "#cbd3b2",
        "dot_dark": "#42634c",
        "lbl_on_light": "#567d62",
        "lbl_on_dark": "#eaeed5",
        "best_arrow": "#38bdf8",
        "last_arrow": "#f59e0b",
        "user_arrow": "#f97316",
    },
}

HILITE_CHECK = "#ef4444"
PIECE_VALUES = {chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3, chess.ROOK: 5, chess.QUEEN: 9}
UNI_CAP_W = {chess.QUEEN: "♕", chess.ROOK: "♖", chess.BISHOP: "♗", chess.KNIGHT: "♘", chess.PAWN: "♙"}
UNI_CAP_B = {chess.QUEEN: "♛", chess.ROOK: "♜", chess.BISHOP: "♝", chess.KNIGHT: "♞", chess.PAWN: "♟"}

BG_MAIN = "#0d1117"
BG_PANEL = "#141b24"
BG_CARD = "#1b2432"
BG_INPUT = "#0a0e14"
BORDER_SUBTLE = "#293548"
FG_TEXT = "#f1f5f9"
FG_MUTED = "#94a3b8"
ACCENT = "#3b82f6"
ACCENT_HOVER = "#60a5fa"
ACCENT_BLUE = "#38bdf8"
ACCENT_AMBER = "#f59e0b"
ACCENT_GOOD = "#10b981"

PIECE_FILES = {
    "P": "wP.png", "N": "wN.png", "B": "wB.png", "R": "wR.png", "Q": "wQ.png", "K": "wK.png",
    "p": "bP.png", "n": "bN.png", "b": "bB.png", "r": "bR.png", "q": "bQ.png", "k": "bK.png",
}


class Tooltip:
    """Floating dark tooltip shown on hover/click."""

    def __init__(self, widget: tk.Widget, text: str) -> None:
        self.widget = widget
        self.text = text
        self.tip_win: tk.Toplevel | None = None
        widget.bind("<Enter>", self.show, add="+")
        widget.bind("<Leave>", self.hide, add="+")
        widget.bind("<Button-1>", self.toggle, add="+")

    def show(self, _event: tk.Event | None = None) -> None:
        if self.tip_win is not None:
            return
        x = self.widget.winfo_rootx() + 18
        y = self.widget.winfo_rooty() + 22
        tw = tk.Toplevel(self.widget)
        tw.wm_overrideredirect(True)
        tw.wm_attributes("-topmost", True)
        tw.configure(bg=ACCENT)
        inner = tk.Label(
            tw, text=self.text, justify=tk.LEFT, wraplength=260,
            bg="#0f172a", fg="#f1f5f9", font=("Segoe UI", 8),
            padx=8, pady=5
        )
        inner.pack(padx=1, pady=1)
        tw.update_idletasks()
        sw = tw.winfo_screenwidth()
        if x + tw.winfo_reqwidth() > sw - 12:
            x = max(12, sw - tw.winfo_reqwidth() - 12)
        tw.wm_geometry(f"+{x}+{y}")
        self.tip_win = tw

    def hide(self, _event: tk.Event | None = None) -> None:
        if self.tip_win is not None:
            try:
                self.tip_win.destroy()
            except Exception:
                pass
            self.tip_win = None

    def toggle(self, _event: tk.Event | None = None) -> None:
        if self.tip_win is None:
            self.show()
        else:
            self.hide()


def make_info_badge(parent: tk.Widget, tip_text: str, bg: str = BG_CARD) -> tk.Label:
    lbl = tk.Label(
        parent, text="ⓘ", bg=bg, fg="#64748b",
        font=("Segoe UI", 9, "bold"), cursor="question_arrow", padx=3
    )
    lbl.bind("<Enter>", lambda e: lbl.config(fg=ACCENT_BLUE), add="+")
    lbl.bind("<Leave>", lambda e: lbl.config(fg="#64748b"), add="+")
    Tooltip(lbl, tip_text)
    return lbl


class PieceAssetManager:
    def __init__(self, pieces_dir: Path) -> None:
        self.base_images: dict[str, Image.Image] = {}
        self.tk_cache: dict[tuple[str, int], ImageTk.PhotoImage] = {}
        for sym, fname in PIECE_FILES.items():
            p = pieces_dir / fname
            if p.exists():
                self.base_images[sym] = Image.open(p).convert("RGBA")

    def get(self, symbol: str, size_px: int) -> ImageTk.PhotoImage | None:
        size_px = max(16, int(size_px))
        key = (symbol, size_px)
        if key in self.tk_cache:
            return self.tk_cache[key]
        base = self.base_images.get(symbol)
        if base is None:
            return None
        resized = base.resize((size_px, size_px), Image.Resampling.LANCZOS)
        photo = ImageTk.PhotoImage(resized)
        if len(self.tk_cache) > 140:
            self.tk_cache.clear()
        self.tk_cache[key] = photo
        return photo


class ChessCloneApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("Shecc — Home, Play, 2P Board, Analysis & Editor")
        self.root.configure(bg=BG_MAIN)
        self.root.minsize(1020, 720)
        icon_p = BUNDLE_DIR / "assets" / "shecc_icon.png"
        if icon_p.exists():
            try:
                self._win_icon = ImageTk.PhotoImage(Image.open(icon_p).resize((64, 64), Image.Resampling.LANCZOS))
                self.root.iconphoto(True, self._win_icon)
            except Exception:
                pass

        self.assets = PieceAssetManager(PIECES_DIR)
        self.db_lock = threading.Lock()
        self.active_profile_id = "ptm"
        self.profile_manager = ProfileManager(USER_DATA_DIR)
        self.db = self._load_or_init_db()

        self.profile_name = self.db.player_name
        self.profile_temp = 0.0
        self.profile_rating = 0
        self.games_count = self.db.games_analyzed
        self.local_games_count = self.db.local_games_analyzed
        self.book_positions = len(self.db.book_counts)
        self.aggression = 1.0
        self.include_local_in_profile_var = tk.BooleanVar(value=False)
        self._refresh_profile_metadata()

        # Game / History state
        self.initial_board = chess.Board()
        self.moves: list[chess.Move] = []
        self.view_index = 0
        self.board = chess.Board()
        self.current_game_saved = False

        # Modes & UI vars
        self.active_screen = "home"  # "home" or "game"
        self.active_hub_tab = "bots"
        self.mode_var = tk.StringVar(value="bot")  # "bot", "2p", "analysis"
        self.theme_var = tk.StringVar(value="Midnight")
        self.human_color_var = tk.StringVar(value="white")
        self.bot_style_var = tk.BooleanVar(value=True)
        self.bot_play_mode_var = tk.StringVar(value="clone")  # "clone", "stronger_self", "engine"
        self.clone_strength_var = tk.IntVar(value=100)
        self.imitate_mistakes_var = tk.BooleanVar(value=True)
        self.lock_board_var = tk.BooleanVar(value=True)
        self.auto_flip_2p_var = tk.BooleanVar(value=False)
        self.live_eval_var = tk.BooleanVar(value=True)
        self.show_all_coords_var = tk.BooleanVar(value=True)
        self.show_arrows_var = tk.BooleanVar(value=True)
        self.editor_active_var = tk.BooleanVar(value=False)

        self.flipped = False
        self.selected_sq: int | None = None
        self.legal_targets: set[int] = set()
        self.drag_from_sq: int | None = None
        self.drag_active = False

        self.rdrag_from_sq: int | None = None
        self.user_arrows: list[tuple[int, int]] = []
        self.user_circles: set[int] = set()

        # Editor state
        self.editor_piece_var = tk.StringVar(value="P")
        self.editor_turn_var = tk.StringVar(value="w")
        self.castle_wk = tk.BooleanVar(value=True)
        self.castle_wq = tk.BooleanVar(value=True)
        self.castle_bk = tk.BooleanVar(value=True)
        self.castle_bq = tk.BooleanVar(value=True)

        # Engine & Sync worker state
        self.engine: chess.engine.SimpleEngine | None = None
        self.engine_lock = threading.Lock()
        self.ui_queue: queue.Queue = queue.Queue()
        self.request_id = 0
        self.bot_thinking = False
        self.sync_running = False
        self.best_move_arrow: tuple[int, int] | None = None
        self.eval_cp = 0
        self.eval_text = "0.0"
        self.memory_index: HistoricalMemoryIndex | None = None
        self.memory_lock = threading.Lock()
        self.last_explanation_text: str = ""

        self._configure_ttk_styles()
        self._build_home_screen()
        self._build_game_screen()
        self._start_engine()
        self._start_memory_index_loader()
        self.show_home()
        self.root.after(40, self._poll_ui_queue)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

    # ---------------- Database & Profile Helpers ----------------
    def _profile_paths(self) -> dict[str, Path]:
        if getattr(self, "active_profile_id", "ptm") == "ptm":
            return {
                "dir": USER_DATA_DIR,
                "db": USER_DB_PATH,
                "style": USER_STYLE_JSON,
                "book": USER_BOOK_TSV,
                "pgn": USER_PGN_PATH,
                "played_pgn": PLAYED_PGN,
                "history": USER_HISTORY_DIR,
                "backups": USER_DATA_DIR / "backups",
            }
        return self.profile_manager.get_paths(self.active_profile_id)

    def _switch_active_profile(self, profile_id: str) -> None:
        self.profile_manager.require_consent(profile_id)
        self.active_profile_id = profile_id
        self.db = self._load_or_init_db()
        self._reload_engine_profile()
        self._start_memory_index_loader()

    def _load_or_init_db(self) -> ChessProfileDB:
        pths = self._profile_paths()
        if pths["db"].exists():
            try:
                return ChessProfileDB.load(pths["db"])
            except Exception:
                pass
        if getattr(self, "active_profile_id", "ptm") == "ptm":
            bundled_db = BUNDLE_DIR / "data" / "db_state.json.gz"
            if bundled_db.exists():
                try:
                    USER_DATA_DIR.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(bundled_db, pths["db"])
                    return ChessProfileDB.load(pths["db"])
                except Exception:
                    pass
            db = ChessProfileDB("ptm")
            pgn_src = _resolve_data_file("data/my_games.pgn")
            if pgn_src.exists():
                db.ingest_pgn_text(pgn_src.read_text(encoding="utf-8", errors="replace"))
            return db
        manifest = self.profile_manager.get_manifest(self.active_profile_id)
        db = ChessProfileDB(player_name=manifest.get("display_name", self.active_profile_id))
        t_list = list(manifest.get("targets", []))
        db.targets = t_list
        db.sync_accounts = list(t_list)
        db.player_weights = {t.lower(): 3 for t in t_list}
        return db

    def _refresh_profile_metadata(self) -> None:
        include_local = getattr(self, "include_local_in_profile_var", None)
        inc = bool(include_local.get()) if include_local is not None else False
        self.book_positions = len(self.db.book_counts) + (len(self.db.local_book_counts) if inc else 0)
        self.local_games_count = self.db.local_games_analyzed
        style_p = self._active_style_path()
        if style_p.exists():
            try:
                data = json.loads(style_p.read_text(encoding="utf-8"))
                self.profile_name = data.get("player_name", self.db.player_name)
                self.profile_temp = float(data.get("temperature", 0.0))
                self.profile_rating = int(round(float(data.get("avg_rating", 0))))
                self.games_count = int(data.get("games_analyzed", self.db.games_analyzed))
                self.aggression = float(data.get("aggression", 1.0))
                return
            except Exception:
                pass
        style = self.db.build_style_dict(include_local=inc)
        self.profile_name = style["player_name"]
        self.profile_temp = float(style["temperature"])
        self.profile_rating = int(round(float(style["avg_rating"])))
        self.games_count = int(style["games_analyzed"])
        self.aggression = float(style["aggression"])

    def _active_book_path(self) -> Path:
        pths = self._profile_paths()
        if pths["book"].exists() or getattr(self, "active_profile_id", "ptm") != "ptm":
            return pths["book"]
        return _resolve_data_file("data/opening_book.tsv")

    def _active_style_path(self) -> Path:
        pths = self._profile_paths()
        if pths["style"].exists() or getattr(self, "active_profile_id", "ptm") != "ptm":
            return pths["style"]
        return _resolve_data_file("data/style_profile.json")

    def _reload_engine_profile(self) -> None:
        self._refresh_profile_metadata()
        self._update_home_stats()
        if self.engine:
            try:
                with self.engine_lock:
                    cfg = {}
                    bp = self._active_book_path()
                    sp = self._active_style_path()
                    if bp.exists():
                        cfg["BookPath"] = str(bp)
                    if sp.exists():
                        cfg["StylePath"] = str(sp)
                    if cfg:
                        self.engine.configure(cfg)
            except Exception:
                pass
            self._apply_engine_style_options()
        self._update_player_bars()

    # ---------------- Styles & Screens ----------------
    def _configure_ttk_styles(self) -> None:
        style = ttk.Style()
        style.theme_use("clam")
        style.configure("TFrame", background=BG_MAIN)
        style.configure("TButton", background="#243042", foreground=FG_TEXT, borderwidth=0, font=("Segoe UI", 9, "bold"), padding=8)
        style.map("TButton", background=[("active", "#334155")], foreground=[("disabled", "#64748b")])
        style.configure("Green.TButton", background=ACCENT, foreground="#ffffff", borderwidth=0, font=("Segoe UI", 10, "bold"), padding=9)
        style.map("Green.TButton", background=[("active", ACCENT_HOVER)])
        style.configure("Nav.TButton", background=BG_PANEL, foreground=FG_MUTED, borderwidth=0, font=("Segoe UI", 10, "bold"), padding=(14, 11), anchor="w")
        style.map("Nav.TButton", background=[("active", "#1e293b")], foreground=[("active", FG_TEXT)])
        style.configure("NavActive.TButton", background="#1e3a5f", foreground="#ffffff", borderwidth=0, font=("Segoe UI", 10, "bold"), padding=(14, 11), anchor="w")
        style.map("NavActive.TButton", background=[("active", "#254a78")])
        style.configure("TRadiobutton", background=BG_CARD, foreground=FG_TEXT, font=("Segoe UI", 9))
        style.map("TRadiobutton", background=[("active", BG_CARD)])
        style.configure("TCheckbutton", background=BG_CARD, foreground=FG_TEXT, font=("Segoe UI", 9))
        style.map("TCheckbutton", background=[("active", BG_CARD)])

    def _build_home_screen(self) -> None:
        self.home_frame = tk.Frame(self.root, bg=BG_MAIN)

        shell = tk.Frame(self.home_frame, bg=BG_MAIN)
        shell.pack(fill=tk.BOTH, expand=True)

        # Left Navigation Rail (Studio Shell)
        nav_rail = tk.Frame(shell, bg=BG_PANEL, width=228, highlightthickness=1, highlightbackground=BORDER_SUBTLE)
        nav_rail.pack(side=tk.LEFT, fill=tk.Y)
        nav_rail.pack_propagate(False)

        brand = tk.Frame(nav_rail, bg=BG_PANEL, padx=16, pady=18)
        brand.pack(fill=tk.X)
        icon_p = BUNDLE_DIR / "assets" / "shecc_icon.png"
        hero_icon = None
        if icon_p.exists():
            try:
                hero_icon = ImageTk.PhotoImage(Image.open(icon_p).resize((42, 42), Image.Resampling.LANCZOS))
            except Exception:
                hero_icon = None
        if hero_icon is None:
            hero_icon = self.assets.get("N", 38)
        if hero_icon is not None:
            self._hero_icon = hero_icon
            tk.Label(brand, image=hero_icon, bg=BG_PANEL).pack(side=tk.LEFT, padx=(0, 10))
        b_col = tk.Frame(brand, bg=BG_PANEL)
        b_col.pack(side=tk.LEFT, fill=tk.X, expand=True)
        tk.Label(b_col, text="Shecc", bg=BG_PANEL, fg=ACCENT_BLUE, font=("Segoe UI", 18, "bold"), anchor="w").pack(anchor="w")
        tk.Label(b_col, text="Digital Chess Twin", bg=BG_PANEL, fg=FG_MUTED, font=("Segoe UI", 8, "bold"), anchor="w").pack(anchor="w")

        self.nav_profile_badge = tk.Label(
            nav_rail, text="", bg=BG_CARD, fg=FG_TEXT, font=("Segoe UI", 8, "bold"),
            anchor="w", padx=12, pady=8, highlightthickness=1, highlightbackground=BORDER_SUBTLE
        )
        self.nav_profile_badge.pack(fill=tk.X, padx=12, pady=(0, 14))

        self.nav_buttons: dict[str, ttk.Button] = {}
        for tab_id, label in [
            ("bots", "  Play vs Bots"),
            ("versus", "  Versus & Board"),
            ("profile", "  Profiles & Lifecycle"),
            ("stats", "  Player DNA & Stats"),
            ("settings", "  Settings & Sync"),
        ]:
            btn = ttk.Button(nav_rail, text=label, style="Nav.TButton", command=lambda t=tab_id: self._select_hub_tab(t))
            btn.pack(fill=tk.X, padx=10, pady=3)
            self.nav_buttons[tab_id] = btn

        tk.Label(
            nav_rail, text="Schema v2 • Seeded & Traceable",
            bg=BG_PANEL, fg="#64748b", font=("Segoe UI", 8), anchor="w", padx=14, pady=12
        ).pack(side=tk.BOTTOM, fill=tk.X)

        # Right Workspace Column (Top Stats Strip + Active Tab Content + Bottom Status Strip)
        workspace = tk.Frame(shell, bg=BG_MAIN)
        workspace.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=22, pady=16)

        self.home_stats_lbl = tk.Label(
            workspace, text="", bg=BG_PANEL, fg=FG_TEXT,
            font=("Segoe UI", 10, "bold"), anchor="w", padx=14, pady=10,
            highlightthickness=1, highlightbackground=BORDER_SUBTLE
        )
        self.home_stats_lbl.pack(fill=tk.X, pady=(0, 12))

        footer = tk.Frame(workspace, bg=BG_PANEL, padx=14, pady=8, highlightthickness=1, highlightbackground=BORDER_SUBTLE)
        footer.pack(side=tk.BOTTOM, fill=tk.X, pady=(12, 0))
        self.home_status_lbl = tk.Label(
            footer, text="Ready • Historical games stay isolated from local SHECC matches.",
            bg=BG_PANEL, fg=ACCENT_BLUE, font=("Segoe UI", 9, "bold"), anchor="w"
        )
        self.home_status_lbl.pack(side=tk.LEFT, fill=tk.X, expand=True)
        ttk.Button(footer, text="Sync Chess.com", style="Green.TButton", command=self._sync_chesscom_clicked).pack(side=tk.RIGHT)

        self.hub_body = tk.Frame(workspace, bg=BG_MAIN)
        self.hub_body.pack(fill=tk.BOTH, expand=True)

        self.hub_tabs: dict[str, tk.Frame] = {}
        self._build_tab_bots()
        self._build_tab_versus()
        self._build_tab_profile()
        self._build_tab_stats()
        self._build_tab_settings()

        self._select_hub_tab("bots")
        self._update_home_stats()

    def _select_hub_tab(self, tab_id: str) -> None:
        self.active_hub_tab = tab_id
        for tid, frame in self.hub_tabs.items():
            if tid == tab_id:
                frame.pack(fill=tk.BOTH, expand=True)
            else:
                frame.pack_forget()
        for tid, btn in self.nav_buttons.items():
            btn.configure(style="NavActive.TButton" if tid == tab_id else "Nav.TButton")
        if tab_id == "stats":
            self._refresh_stats_tab()
        elif tab_id == "profile":
            self._refresh_profile_tab()

    def _make_section_card(self, parent: tk.Widget, title: str, subtitle: str) -> tk.Frame:
        card = tk.Frame(
            parent, bg=BG_CARD, padx=18, pady=14,
            highlightthickness=1, highlightbackground=BORDER_SUBTLE
        )
        hdr = tk.Frame(card, bg=BG_CARD)
        hdr.pack(fill=tk.X)
        tk.Label(hdr, text=title, bg=BG_CARD, fg=FG_TEXT, font=("Segoe UI", 13, "bold")).pack(side=tk.LEFT)
        make_info_badge(hdr, subtitle).pack(side=tk.RIGHT)
        tk.Label(
            card, text=subtitle, bg=BG_CARD, fg=FG_MUTED, font=("Segoe UI", 9),
            anchor="w", justify=tk.LEFT, wraplength=640
        ).pack(fill=tk.X, pady=(4, 10))
        return card

    def _build_tab_bots(self) -> None:
        tab = tk.Frame(self.hub_body, bg=BG_MAIN)
        self.hub_tabs["bots"] = tab

        c1 = self._make_section_card(
            tab,
            "Play Against SHECC Digital Twin",
            "Select your personality engine mode, color, imitation balance, and blunder tolerance before starting."
        )
        c1.pack(fill=tk.BOTH, expand=True)

        r_side = tk.Frame(c1, bg=BG_CARD)
        r_side.pack(fill=tk.X, pady=6)
        tk.Label(r_side, text="Play As:", bg=BG_CARD, fg=FG_MUTED, font=("Segoe UI", 10, "bold"), width=16, anchor="w").pack(side=tk.LEFT)
        ttk.Radiobutton(r_side, text="White", variable=self.human_color_var, value="white").pack(side=tk.LEFT, padx=8)
        ttk.Radiobutton(r_side, text="Black", variable=self.human_color_var, value="black").pack(side=tk.LEFT, padx=8)
        make_info_badge(r_side, "Choose whether you start on White or Black.").pack(side=tk.RIGHT)

        r_opt1 = tk.Frame(c1, bg=BG_CARD)
        r_opt1.pack(fill=tk.X, pady=6)
        tk.Label(r_opt1, text="Bot Persona:", bg=BG_CARD, fg=FG_MUTED, font=("Segoe UI", 10, "bold"), width=16, anchor="w").pack(side=tk.LEFT)
        ttk.Radiobutton(r_opt1, text="Clone (True Style)", variable=self.bot_play_mode_var, value="clone", command=self._on_bot_mode_selected).pack(side=tk.LEFT, padx=6)
        ttk.Radiobutton(r_opt1, text="Stronger Self (Coach)", variable=self.bot_play_mode_var, value="stronger_self", command=self._on_bot_mode_selected).pack(side=tk.LEFT, padx=6)
        ttk.Radiobutton(r_opt1, text="Pure Engine", variable=self.bot_play_mode_var, value="engine", command=self._on_bot_mode_selected).pack(side=tk.LEFT, padx=6)
        make_info_badge(r_opt1, "Clone reproduces your real choices; Stronger Self keeps your style while cutting blunders; Engine plays purely objectively.").pack(side=tk.RIGHT)

        r_opt_str = tk.Frame(c1, bg=BG_CARD)
        r_opt_str.pack(fill=tk.X, pady=6)
        tk.Label(r_opt_str, text="Clone Strength:", bg=BG_CARD, fg=FG_MUTED, font=("Segoe UI", 10, "bold"), width=16, anchor="w").pack(side=tk.LEFT)
        tk.Scale(
            r_opt_str, from_=0, to=100, orient=tk.HORIZONTAL, variable=self.clone_strength_var,
            bg=BG_CARD, fg=FG_TEXT, troughcolor=BG_INPUT, highlightthickness=0, length=200, showvalue=True
        ).pack(side=tk.LEFT, padx=6)
        make_info_badge(r_opt_str, "0 = objective chess strength, 100 = full personal imitation weight.").pack(side=tk.RIGHT)

        r_opt_err = tk.Frame(c1, bg=BG_CARD)
        r_opt_err.pack(fill=tk.X, pady=6)
        ttk.Checkbutton(r_opt_err, text="Imitate Mistakes (include characteristic risks/errors)", variable=self.imitate_mistakes_var, command=self._apply_engine_style_options).pack(side=tk.LEFT)
        make_info_badge(r_opt_err, "Uncheck to suppress avoidable blunders (>=150 cp) while preserving openings and style.").pack(side=tk.RIGHT)

        r_opt2 = tk.Frame(c1, bg=BG_CARD)
        r_opt2.pack(fill=tk.X, pady=6)
        ttk.Checkbutton(r_opt2, text="Lock Board Orientation to My Side", variable=self.lock_board_var).pack(side=tk.LEFT)
        make_info_badge(r_opt2, "Locks the board so your side stays at the bottom throughout the game.").pack(side=tk.RIGHT)

        ttk.Button(c1, text="Start Bot Match →", style="Green.TButton", command=lambda: self.launch_mode("bot")).pack(side=tk.BOTTOM, fill=tk.X, pady=(12, 0))

    def _build_tab_versus(self) -> None:
        tab = tk.Frame(self.hub_body, bg=BG_MAIN)
        self.hub_tabs["versus"] = tab
        tab.columnconfigure(0, weight=1, uniform="vcol")
        tab.columnconfigure(1, weight=1, uniform="vcol")
        tab.rowconfigure(0, weight=1)
        tab.rowconfigure(1, weight=1)

        c_2p = self._make_home_card(tab, 0, 0, "2 Players (Pass & Play)", "Local over-the-board match with full Chess.com rules & live eval bar.")
        ttk.Checkbutton(c_2p, text="Lock Board Orientation", variable=self.lock_board_var).pack(anchor="w", pady=3)
        ttk.Checkbutton(c_2p, text="Auto-Flip Each Turn (when unlocked)", variable=self.auto_flip_2p_var).pack(anchor="w", pady=3)
        ttk.Button(c_2p, text="Start 2-Player Match", style="Green.TButton", command=lambda: self.launch_mode("2p")).pack(side=tk.BOTTOM, fill=tk.X, pady=(8, 0))

        c_an = self._make_home_card(tab, 0, 1, "Analysis & Why / Memory", "Inspect moves with live multi-PV engine eval, best arrow & historical position retrieval.")
        ttk.Checkbutton(c_an, text="Show All Cell Labels (a1–h8)", variable=self.show_all_coords_var).pack(anchor="w", pady=3)
        ttk.Checkbutton(c_an, text="Show Move & Custom Arrows", variable=self.show_arrows_var).pack(anchor="w", pady=3)
        ttk.Button(c_an, text="Open Analysis Board", style="Green.TButton", command=lambda: self.launch_mode("analysis")).pack(side=tk.BOTTOM, fill=tk.X, pady=(8, 0))

        c_ed = self._make_home_card(tab, 1, 0, "Board Editor (Set Pieces)", "Place/remove pieces freely, set turn & castling rights, then test vs Bot or Analysis.")
        tk.Label(c_ed, text="Supports custom endgames, puzzles, and FEN import/export.", bg=BG_CARD, fg=FG_MUTED, font=("Segoe UI", 9), anchor="w").pack(anchor="w", pady=4)
        ttk.Button(c_ed, text="Open Board Editor", style="Green.TButton", command=lambda: self.launch_mode("editor")).pack(side=tk.BOTTOM, fill=tk.X, pady=(8, 0))

        c_tip = self._make_home_card(tab, 1, 1, "Board Controls Guide", "Quick mouse shortcuts on any board view.")
        for tip in [
            "• Left-click or drag piece to move",
            "• Right-drag between squares to draw custom arrows",
            "• Right-click a single square to highlight circle",
            "• Click 'Why / Memory' inside Analysis/Game for historical matches",
        ]:
            tk.Label(c_tip, text=tip, bg=BG_CARD, fg=FG_MUTED, font=("Segoe UI", 9), anchor="w").pack(anchor="w", pady=2)

    def _build_tab_profile(self) -> None:
        tab = tk.Frame(self.hub_body, bg=BG_MAIN)
        self.hub_tabs["profile"] = tab

        card = self._make_section_card(
            tab,
            "Isolated Profiles, Consent & Safe Evolution",
            "Switch isolated player profiles, enforce explicit consent, check drift & shadow gates before promotion, or roll back."
        )
        card.pack(fill=tk.BOTH, expand=True)

        pbar = tk.Frame(card, bg=BG_PANEL, padx=10, pady=8, highlightthickness=1, highlightbackground=BORDER_SUBTLE)
        pbar.pack(fill=tk.X, pady=(0, 8))
        tk.Label(pbar, text="Active Profile:", bg=BG_PANEL, fg=FG_MUTED, font=("Segoe UI", 9, "bold")).pack(side=tk.LEFT)
        self.tab_prof_var = tk.StringVar(value=self.active_profile_id)
        self.tab_prof_combo = ttk.Combobox(pbar, textvariable=self.tab_prof_var, state="readonly", width=22)
        self.tab_prof_combo.pack(side=tk.LEFT, padx=8)
        ttk.Button(pbar, text="Switch", style="Green.TButton", command=self._tab_switch_profile).pack(side=tk.LEFT, padx=4)
        ttk.Button(pbar, text="Open Full Lifecycle Window", command=self._open_profile_tools_dialog).pack(side=tk.RIGHT)

        self.tab_profile_log = tk.Text(
            card, bg=BG_INPUT, fg=FG_TEXT, font=("Consolas", 9),
            wrap=tk.WORD, padx=10, pady=8, relief=tk.FLAT, state=tk.DISABLED
        )
        self.tab_profile_log.pack(fill=tk.BOTH, expand=True, pady=6)

    def _refresh_profile_tab(self) -> None:
        if not hasattr(self, "tab_prof_combo"):
            return
        profs = self.profile_manager.list_profiles()
        self.tab_prof_combo["values"] = [p["profile_id"] for p in profs]
        self.tab_prof_var.set(self.active_profile_id)

        pths = self._profile_paths()
        hist = list_profile_history(pths["history"])
        cur = self._active_style_dict()
        lines = [
            f"Active Profile ID : {self.active_profile_id}",
            f"Display Name      : {cur.get('player_name', self.profile_name)}",
            f"Schema Version    : v{cur.get('schema_version', 1)}",
            f"Historical Games  : {self.db.games_analyzed:,}",
            f"Local SHECC Games : {self.db.local_games_analyzed:,}",
            f"Snapshots Logged  : {len(hist)}",
            "",
            "Registered Profiles:",
        ]
        for p in profs:
            lines.append(f"  • {p['profile_id']} ({p.get('display_name')}) | consent={p.get('consent_granted')} | targets={', '.join(p.get('targets', []))}")
        if hist:
            lines.append("")
            lines.append("Recent Change History:")
            for h in hist[:5]:
                lines.append(f"  - {h['timestamp_utc']} | {h['reason']} | games={h['games_analyzed']}")

        self.tab_profile_log.config(state=tk.NORMAL)
        self.tab_profile_log.delete("1.0", tk.END)
        self.tab_profile_log.insert("1.0", "\n".join(lines))
        self.tab_profile_log.config(state=tk.DISABLED)

    def _tab_switch_profile(self) -> None:
        pid = self.tab_prof_var.get().strip()
        if not pid:
            return
        try:
            self._switch_active_profile(pid)
            self._refresh_profile_tab()
        except Exception as e:
            messagebox.showerror("Switch Profile Error", str(e), parent=self.root)

    def _build_tab_stats(self) -> None:
        tab = tk.Frame(self.hub_body, bg=BG_MAIN)
        self.hub_tabs["stats"] = tab

        card = self._make_section_card(
            tab,
            "Player DNA, Confidence & Held-Out Benchmark",
            "All style metrics show underlying sample counts and confidence tiers. Imitation and strength remain strictly separated."
        )
        card.pack(fill=tk.BOTH, expand=True)
        self.tab_stats_text = tk.Text(
            card, bg=BG_INPUT, fg=FG_TEXT, font=("Consolas", 9),
            wrap=tk.WORD, padx=12, pady=10, relief=tk.FLAT, state=tk.DISABLED
        )
        self.tab_stats_text.pack(fill=tk.BOTH, expand=True)

    def _refresh_stats_tab(self) -> None:
        if not hasattr(self, "tab_stats_text"):
            return
        style = self._active_style_dict()
        tc = style.get("traits_confidence", {})
        clk = style.get("clock_summary", {})
        lines = [
            f"PLAYER DNA — {style.get('player_name', 'ptm')} (v{style.get('schema_version', 1)})",
            f"  Historical Games : {self.db.games_analyzed:,}   |   Local Matches: {self.db.local_games_analyzed:,}",
            f"  Est. Rating      : ~{style.get('avg_rating')}   |   Temp: {style.get('temperature')}   |   Depth Cap: {style.get('search_depth_cap')}",
            "",
            "Trait Confidence Breakdown:",
        ]
        for tname in ("aggression", "trade_bias", "castling_bonus", "minor_piece_bias", "rating_estimate", "low_time_capture_rate"):
            tinfo = tc.get(tname)
            if isinstance(tinfo, dict):
                lines.append(f"  {tname:<24}: {str(tinfo.get('value')):<8} | samples={tinfo.get('sample_count', 0):<6} | conf={tinfo.get('confidence_level')}")
        if clk:
            lines.append("")
            lines.append(f"Clock Data Summary: normal={clk.get('normal_moves', 0):,}, low_time(<30s)={clk.get('low_time_moves', 0):,}, scramble(<10s)={clk.get('scramble_moves', 0):,}")

        rep_p = _resolve_data_file("reports/phase4_context.json")
        if rep_p.exists():
            try:
                rep = json.loads(rep_p.read_text(encoding="utf-8"))
                lines.append("")
                lines.append(f"Latest Held-Out Benchmark ({rep_p.name}, {rep['dataset']['total_unique_games']:,} games):")
                for sp_name, sp_data in rep.get("splits", {}).items():
                    ib = sp_data.get("imitation_baselines", {})
                    fp_ov = ib.get("feature_policy", {}).get("overall", {})
                    ctx_ov = ib.get("context_policy", {}).get("overall", {})
                    lines.append(
                        f"  [{sp_name:<6}] base top1={fp_ov.get('top1_accuracy')} (logloss={fp_ov.get('log_loss')})  ->  "
                        f"context top1={ctx_ov.get('top1_accuracy')} (logloss={ctx_ov.get('log_loss')})"
                    )
            except Exception:
                pass

        self.tab_stats_text.config(state=tk.NORMAL)
        self.tab_stats_text.delete("1.0", tk.END)
        self.tab_stats_text.insert("1.0", "\n".join(lines))
        self.tab_stats_text.config(state=tk.DISABLED)

    def _build_tab_settings(self) -> None:
        tab = tk.Frame(self.hub_body, bg=BG_MAIN)
        self.hub_tabs["settings"] = tab

        c_ui = self._make_section_card(tab, "Board Appearance & Overlays", "Customize board palette, labels, arrows, and live evaluation.")
        c_ui.pack(fill=tk.X, pady=(0, 10))
        r_th = tk.Frame(c_ui, bg=BG_CARD)
        r_th.pack(fill=tk.X, pady=4)
        tk.Label(r_th, text="Board Theme:", bg=BG_CARD, fg=FG_MUTED, font=("Segoe UI", 10, "bold"), width=16, anchor="w").pack(side=tk.LEFT)
        ttk.OptionMenu(r_th, self.theme_var, self.theme_var.get(), *BOARD_THEMES.keys(), command=lambda _: self._redraw_board()).pack(side=tk.LEFT, padx=6)
        ttk.Checkbutton(c_ui, text="Show All Cell Labels (a1–h8)", variable=self.show_all_coords_var).pack(anchor="w", pady=3)
        ttk.Checkbutton(c_ui, text="Show Move & Custom Arrows", variable=self.show_arrows_var).pack(anchor="w", pady=3)
        ttk.Checkbutton(c_ui, text="Enable Live Engine Evaluation Bar", variable=self.live_eval_var).pack(anchor="w", pady=3)

        c_sync = self._make_section_card(tab, "Chess.com Sync & Data Isolation", "Sync online archives without duplicates while keeping SHECC local matches separate by default.")
        c_sync.pack(fill=tk.BOTH, expand=True)
        self.home_accounts_lbl = tk.Label(c_sync, text="", bg=BG_CARD, fg=FG_MUTED, font=("Segoe UI", 9), anchor="w")
        self.home_accounts_lbl.pack(fill=tk.X, pady=(0, 6))
        ttk.Checkbutton(
            c_sync, text="Include Local SHECC Games in Clone Profile",
            variable=self.include_local_in_profile_var, command=self._on_toggle_include_local
        ).pack(anchor="w", pady=4)
        s_btns = tk.Frame(c_sync, bg=BG_CARD)
        s_btns.pack(fill=tk.X, pady=(8, 0))
        ttk.Button(s_btns, text="Sync Chess.com Now", style="Green.TButton", command=self._sync_chesscom_clicked).pack(side=tk.LEFT, padx=(0, 8))
        ttk.Button(s_btns, text="Edit Synced Accounts", command=self._edit_sync_accounts).pack(side=tk.LEFT)

    def _make_home_card(self, parent: tk.Widget, row: int, col: int, title: str, desc: str) -> tk.Frame:
        pad_x = (0, 7) if col == 0 else (7, 0)
        pad_y = (0, 7) if row == 0 else (7, 0)
        card = tk.Frame(
            parent, bg=BG_CARD, padx=16, pady=14,
            highlightthickness=1, highlightbackground=BORDER_SUBTLE
        )
        card.grid(row=row, column=col, sticky="nsew", padx=pad_x, pady=pad_y)

        hdr = tk.Frame(card, bg=BG_CARD)
        hdr.pack(fill=tk.X)
        tk.Label(hdr, text=title, bg=BG_CARD, fg=FG_TEXT, font=("Segoe UI", 12, "bold")).pack(side=tk.LEFT)
        make_info_badge(hdr, desc).pack(side=tk.RIGHT)

        tk.Label(
            card, text=desc, bg=BG_CARD, fg=FG_MUTED, font=("Segoe UI", 9),
            anchor="w", justify=tk.LEFT, wraplength=340
        ).pack(fill=tk.X, pady=(4, 8))
        return card

    def _update_home_stats(self) -> None:
        if hasattr(self, "nav_profile_badge"):
            self.nav_profile_badge.config(text=f"Profile: {self.profile_name} ({self.games_count:,}g)")
        if hasattr(self, "home_stats_lbl"):
            self.home_stats_lbl.config(
                text=(
                    f"Twin: {self.profile_name}   •   Est. Rating: ~{self.profile_rating}   •   "
                    f"Historical DB: {self.db.games_analyzed:,}   •   Local SHECC: {self.db.local_games_analyzed:,}   •   "
                    f"Book: {self.book_positions:,} pos   •   Aggression: {self.aggression:.2f}x"
                )
            )
        if hasattr(self, "home_accounts_lbl"):
            self.home_accounts_lbl.config(text=f"Tracked Chess.com accounts: {', '.join(self.db.sync_accounts)}")
        if hasattr(self, "header_label"):
            self.header_label.config(text=f"{self.profile_name} ({self.games_count}g)")
        if getattr(self, "active_hub_tab", "") == "profile":
            self._refresh_profile_tab()
        elif getattr(self, "active_hub_tab", "") == "stats":
            self._refresh_stats_tab()

    def _build_game_screen(self) -> None:
        self.game_frame = tk.Frame(self.root, bg=BG_MAIN)

        # Top Navigation Bar
        topbar = tk.Frame(self.game_frame, bg=BG_PANEL, padx=14, pady=8)
        topbar.pack(fill=tk.X)
        ttk.Button(topbar, text="← Home", command=self.show_home).pack(side=tk.LEFT)
        self.mode_title_lbl = tk.Label(
            topbar, text="Play vs Clone Bot", bg=BG_PANEL, fg=FG_TEXT, font=("Segoe UI", 12, "bold")
        )
        self.mode_title_lbl.pack(side=tk.LEFT, padx=14)

        self.header_label = tk.Label(
            topbar, text=f"{self.profile_name} ({self.games_count}g)",
            bg=BG_PANEL, fg=ACCENT, font=("Segoe UI", 10, "bold")
        )
        self.header_label.pack(side=tk.LEFT, padx=6)

        ttk.OptionMenu(
            topbar, self.theme_var, self.theme_var.get(), *BOARD_THEMES.keys(),
            command=lambda _: self._redraw_board()
        ).pack(side=tk.RIGHT)
        tk.Label(topbar, text="Theme:", bg=BG_PANEL, fg=FG_MUTED, font=("Segoe UI", 9)).pack(side=tk.RIGHT, padx=(0, 6))

        # Main Body
        main = tk.Frame(self.game_frame, bg=BG_MAIN)
        main.pack(fill=tk.BOTH, expand=True, padx=14, pady=10)

        # Left: Live Eval Bar
        eval_col = tk.Frame(main, bg=BG_MAIN, width=38)
        eval_col.pack(side=tk.LEFT, fill=tk.Y, padx=(0, 12), pady=36)
        self.eval_label = tk.Label(eval_col, text="0.0", bg=BG_MAIN, fg=FG_TEXT, font=("Segoe UI", 9, "bold"), width=5)
        self.eval_label.pack(side=tk.TOP, pady=(0, 4))
        self.eval_canvas = tk.Canvas(eval_col, width=24, bg="#1e293b", highlightthickness=1, highlightbackground=BORDER_SUBTLE)
        self.eval_canvas.pack(side=tk.TOP, fill=tk.Y, expand=True)

        # Center: Player Bars + Chessboard
        board_col = tk.Frame(main, bg=BG_MAIN)
        board_col.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        self.top_bar = tk.Frame(board_col, bg=BG_PANEL, padx=10, pady=6)
        self.top_bar.pack(fill=tk.X, pady=(0, 6))
        self.top_dot = tk.Label(self.top_bar, text="●", bg=BG_PANEL, fg="#475569", font=("Segoe UI", 10))
        self.top_dot.pack(side=tk.LEFT, padx=(0, 6))
        self.top_name_lbl = tk.Label(self.top_bar, text="Opponent", bg=BG_PANEL, fg=FG_TEXT, font=("Segoe UI", 10, "bold"))
        self.top_name_lbl.pack(side=tk.LEFT)
        self.top_cap_lbl = tk.Label(self.top_bar, text="", bg=BG_PANEL, fg="#cbd5e1", font=("Segoe UI Symbol", 11))
        self.top_cap_lbl.pack(side=tk.RIGHT)

        self.canvas = tk.Canvas(board_col, width=580, height=580, bg=BG_MAIN, highlightthickness=0)
        self.canvas.pack(fill=tk.BOTH, expand=True)
        self.canvas.bind("<Configure>", lambda e: self._redraw_board())
        self.canvas.bind("<ButtonPress-1>", self._on_mouse_down)
        self.canvas.bind("<B1-Motion>", self._on_mouse_drag)
        self.canvas.bind("<ButtonRelease-1>", self._on_mouse_up)
        self.canvas.bind("<ButtonPress-3>", self._on_right_down)
        self.canvas.bind("<ButtonRelease-3>", self._on_right_up)

        self.bottom_bar = tk.Frame(board_col, bg=BG_PANEL, padx=10, pady=6)
        self.bottom_bar.pack(fill=tk.X, pady=(6, 0))
        self.bottom_dot = tk.Label(self.bottom_bar, text="●", bg=BG_PANEL, fg=ACCENT, font=("Segoe UI", 10))
        self.bottom_dot.pack(side=tk.LEFT, padx=(0, 6))
        self.bottom_name_lbl = tk.Label(self.bottom_bar, text="You", bg=BG_PANEL, fg=FG_TEXT, font=("Segoe UI", 10, "bold"))
        self.bottom_name_lbl.pack(side=tk.LEFT)
        self.bottom_cap_lbl = tk.Label(self.bottom_bar, text="", bg=BG_PANEL, fg="#cbd5e1", font=("Segoe UI Symbol", 11))
        self.bottom_cap_lbl.pack(side=tk.RIGHT)

        # Right Sidebar (Spacious, clean cards — zero clipping)
        panel = tk.Frame(main, bg=BG_PANEL, width=360)
        panel.pack(side=tk.RIGHT, fill=tk.Y, padx=(14, 0))
        panel.pack_propagate(False)

        # Card 1: Board & Mode Settings
        self.settings_card = tk.Frame(panel, bg=BG_CARD, padx=12, pady=10)
        self.settings_card.pack(fill=tk.X, padx=10, pady=(10, 8))

        r_lock = tk.Frame(self.settings_card, bg=BG_CARD)
        r_lock.pack(fill=tk.X, pady=2)
        ttk.Checkbutton(r_lock, text="Lock Board Side", variable=self.lock_board_var, command=self._on_lock_toggle).pack(side=tk.LEFT)
        make_info_badge(r_lock, "Locks board rotation to your selected side so it cannot rotate.").pack(side=tk.LEFT, padx=(2, 12))
        ttk.Checkbutton(r_lock, text="Cell Labels", variable=self.show_all_coords_var, command=self._redraw_board).pack(side=tk.LEFT)
        make_info_badge(r_lock, "Marks every square (e4, e5, c6...) on the board.").pack(side=tk.RIGHT)

        r_vis = tk.Frame(self.settings_card, bg=BG_CARD)
        r_vis.pack(fill=tk.X, pady=2)
        ttk.Checkbutton(r_vis, text="Arrows", variable=self.show_arrows_var, command=self._redraw_board).pack(side=tk.LEFT)
        make_info_badge(r_vis, "Shows last-move arrow & best-move arrow. Right-drag to draw custom orange arrows.").pack(side=tk.LEFT, padx=(2, 12))
        ttk.Checkbutton(r_vis, text="Live Eval Bar", variable=self.live_eval_var, command=self._trigger_live_eval).pack(side=tk.LEFT)
        make_info_badge(r_vis, "Updates the evaluation bar live after every move in all modes.").pack(side=tk.RIGHT)

        # Context sub-row
        self.bot_opts = tk.Frame(self.settings_card, bg=BG_CARD)
        r_bm = tk.Frame(self.bot_opts, bg=BG_CARD)
        r_bm.pack(fill=tk.X)
        ttk.Radiobutton(r_bm, text="Clone", variable=self.bot_play_mode_var, value="clone", command=self._on_bot_mode_selected).pack(side=tk.LEFT, padx=(0, 4))
        ttk.Radiobutton(r_bm, text="Stronger Self", variable=self.bot_play_mode_var, value="stronger_self", command=self._on_bot_mode_selected).pack(side=tk.LEFT, padx=4)
        ttk.Radiobutton(r_bm, text="Engine", variable=self.bot_play_mode_var, value="engine", command=self._on_bot_mode_selected).pack(side=tk.LEFT, padx=4)
        make_info_badge(r_bm, "Switch live between Clone, Stronger Self, and pure Engine.").pack(side=tk.RIGHT)
        r_bm_err = tk.Frame(self.bot_opts, bg=BG_CARD)
        r_bm_err.pack(fill=tk.X, pady=(2, 0))
        ttk.Checkbutton(r_bm_err, text="Imitate Mistakes", variable=self.imitate_mistakes_var, command=self._apply_engine_style_options).pack(side=tk.LEFT)
        make_info_badge(r_bm_err, "Uncheck to suppress avoidable blunders (>=150 cp) while keeping your style.").pack(side=tk.RIGHT)

        self.two_p_opts = tk.Frame(self.settings_card, bg=BG_CARD)
        self.auto_flip_chk = ttk.Checkbutton(self.two_p_opts, text="Auto-Flip Each Turn", variable=self.auto_flip_2p_var)
        self.auto_flip_chk.pack(side=tk.LEFT)
        make_info_badge(self.two_p_opts, "Rotates board automatically on each turn when Lock Board is OFF.").pack(side=tk.LEFT, padx=2)

        self.analysis_opts = tk.Frame(self.settings_card, bg=BG_CARD)
        ttk.Button(self.analysis_opts, text="Open / Close Board Editor", style="Green.TButton", command=self._toggle_editor).pack(side=tk.LEFT, fill=tk.X, expand=True)
        make_info_badge(self.analysis_opts, "Place or remove pieces freely on any square.").pack(side=tk.RIGHT, padx=(6, 0))

        # Card 2: Editor Drawer (shown only when editing)
        self.editor_frame = tk.Frame(panel, bg=BG_CARD, padx=10, pady=8)
        ed_hdr = tk.Frame(self.editor_frame, bg=BG_CARD)
        ed_hdr.pack(fill=tk.X, pady=(0, 4))
        tk.Label(ed_hdr, text="Board Editor", bg=BG_CARD, fg=ACCENT, font=("Segoe UI", 9, "bold")).pack(side=tk.LEFT)
        make_info_badge(ed_hdr, "Left-click to place/toggle piece, right-click to erase.").pack(side=tk.RIGHT)

        palette_grid = tk.Frame(self.editor_frame, bg=BG_CARD)
        palette_grid.pack(fill=tk.X)
        self._palette_icons: list[ImageTk.PhotoImage] = []
        for r_idx, row_codes in enumerate([["K", "Q", "R", "B", "N", "P"], ["k", "q", "r", "b", "n", "p"]]):
            for c_idx, code in enumerate(row_codes):
                ico = self.assets.get(code, 28)
                if ico is not None:
                    self._palette_icons.append(ico)
                    rb = tk.Radiobutton(
                        palette_grid, image=ico, variable=self.editor_piece_var, value=code,
                        indicatoron=False, width=34, height=34,
                        bg="#243042", selectcolor=ACCENT, relief=tk.FLAT, bd=1
                    )
                else:
                    rb = tk.Radiobutton(
                        palette_grid, text=code, variable=self.editor_piece_var, value=code,
                        indicatoron=False, width=3, bg="#243042", fg=FG_TEXT, selectcolor=ACCENT
                    )
                rb.grid(row=r_idx, column=c_idx, padx=2, pady=2)

        tk.Radiobutton(
            palette_grid, text="Erase", variable=self.editor_piece_var, value="ERASE",
            indicatoron=False, width=6, font=("Segoe UI", 9, "bold"),
            bg="#663838", fg="#ffffff", selectcolor="#b54848", relief=tk.FLAT
        ).grid(row=0, column=6, rowspan=2, padx=(6, 0), sticky="ns")

        turn_row = tk.Frame(self.editor_frame, bg=BG_CARD)
        turn_row.pack(fill=tk.X, pady=(6, 2))
        tk.Label(turn_row, text="Turn:", bg=BG_CARD, fg=FG_MUTED, font=("Segoe UI", 9)).pack(side=tk.LEFT)
        ttk.Radiobutton(turn_row, text="W", variable=self.editor_turn_var, value="w").pack(side=tk.LEFT, padx=3)
        ttk.Radiobutton(turn_row, text="B", variable=self.editor_turn_var, value="b").pack(side=tk.LEFT, padx=3)
        tk.Label(turn_row, text="Castle:", bg=BG_CARD, fg=FG_MUTED, font=("Segoe UI", 9)).pack(side=tk.LEFT, padx=(6, 2))
        for lbl, var in [("K", self.castle_wk), ("Q", self.castle_wq), ("k", self.castle_bk), ("q", self.castle_bq)]:
            ttk.Checkbutton(turn_row, text=lbl, variable=var).pack(side=tk.LEFT, padx=1)

        ed_btns = tk.Frame(self.editor_frame, bg=BG_CARD)
        ed_btns.pack(fill=tk.X, pady=(6, 0))
        ttk.Button(ed_btns, text="Start", command=self._editor_start_pos).pack(side=tk.LEFT, expand=True, fill=tk.X, padx=(0, 2))
        ttk.Button(ed_btns, text="Clear", command=self._editor_clear_board).pack(side=tk.LEFT, expand=True, fill=tk.X, padx=2)
        ttk.Button(ed_btns, text="Analyze", style="Green.TButton", command=lambda: self._finish_editor("analysis")).pack(side=tk.LEFT, expand=True, fill=tk.X, padx=2)
        ttk.Button(ed_btns, text="Bot", command=lambda: self._finish_editor("bot")).pack(side=tk.LEFT, expand=True, fill=tk.X, padx=2)
        ttk.Button(ed_btns, text="2P", command=lambda: self._finish_editor("2p")).pack(side=tk.LEFT, expand=True, fill=tk.X, padx=(2, 0))

        # Card 3: Engine Eval Summary + Explainability Trigger
        eval_card = tk.Frame(panel, bg=BG_CARD, padx=12, pady=8)
        eval_card.pack(fill=tk.X, padx=10, pady=(0, 8))
        eval_row = tk.Frame(eval_card, bg=BG_CARD)
        eval_row.pack(fill=tk.X)
        self.engine_info_label = tk.Label(
            eval_row, text="Eval: 0.0", bg=BG_CARD, fg=FG_TEXT,
            font=("Consolas", 9), anchor="w", justify=tk.LEFT, wraplength=220
        )
        self.engine_info_label.pack(side=tk.LEFT, fill=tk.X, expand=True)
        self.explain_btn = ttk.Button(eval_row, text="Why / Memory", command=self._explain_current_position)
        self.explain_btn.pack(side=tk.RIGHT, padx=(6, 0))

        # Card 4: Move List
        hist_card = tk.Frame(panel, bg=BG_CARD, padx=12, pady=8)
        hist_card.pack(fill=tk.BOTH, expand=True, padx=10, pady=(0, 8))
        tk.Label(hist_card, text="Move List", bg=BG_CARD, fg=FG_MUTED, font=("Segoe UI", 9, "bold")).pack(anchor="w")

        self.moves_text = tk.Text(
            hist_card, bg=BG_INPUT, fg=FG_TEXT, font=("Consolas", 10),
            wrap=tk.NONE, state=tk.DISABLED, relief=tk.FLAT, height=8, padx=6, pady=4
        )
        self.moves_text.pack(fill=tk.BOTH, expand=True, pady=(4, 6))

        nav_row = tk.Frame(hist_card, bg=BG_CARD)
        nav_row.pack(fill=tk.X)
        for lbl, fn in [("|<", self._nav_start), ("<", self._nav_prev), (">", self._nav_next), (">|", self._nav_end)]:
            ttk.Button(nav_row, text=lbl, command=fn, width=4).pack(side=tk.LEFT, expand=True, fill=tk.X, padx=2)

        # Clean 2x2 Action Grid
        act = tk.Frame(panel, bg=BG_PANEL, padx=10, pady=4)
        act.pack(fill=tk.X)
        r1 = tk.Frame(act, bg=BG_PANEL)
        r1.pack(fill=tk.X, pady=2)
        ttk.Button(r1, text="New Game", style="Green.TButton", command=self._new_game).pack(side=tk.LEFT, expand=True, fill=tk.X, padx=(0, 4))
        self.rotate_btn = ttk.Button(r1, text="Rotate", command=self._flip_board)
        self.rotate_btn.pack(side=tk.LEFT, expand=True, fill=tk.X, padx=(4, 0))

        r2 = tk.Frame(act, bg=BG_PANEL)
        r2.pack(fill=tk.X, pady=2)
        ttk.Button(r2, text="Copy FEN", command=self._copy_fen).pack(side=tk.LEFT, expand=True, fill=tk.X, padx=(0, 4))
        ttk.Button(r2, text="Load FEN", command=self._load_fen_dialog).pack(side=tk.LEFT, expand=True, fill=tk.X, padx=(4, 0))

        # Status Bar
        self.status_label = tk.Label(
            panel, text="White to move", bg=BG_INPUT, fg=ACCENT_BLUE,
            font=("Segoe UI", 9, "bold"), anchor="w", padx=12, pady=8
        )
        self.status_label.pack(fill=tk.X, side=tk.BOTTOM)

    # ---------------- Screen Navigation ----------------
    def show_home(self) -> None:
        self._auto_record_game_if_ready()
        self.request_id += 1
        self.game_frame.pack_forget()
        self.home_frame.pack(fill=tk.BOTH, expand=True)
        self.active_screen = "home"
        self._update_home_stats()

    def launch_mode(self, mode_choice: str) -> None:
        open_editor = (mode_choice == "editor")
        actual_mode = "analysis" if open_editor else mode_choice

        self.home_frame.pack_forget()
        self.game_frame.pack(fill=tk.BOTH, expand=True)
        self.active_screen = "game"

        self.initial_board = chess.Board()
        self.moves.clear()
        self.view_index = 0
        self.current_game_saved = False
        self.selected_sq = None
        self.legal_targets.clear()
        self.user_arrows.clear()
        self.user_circles.clear()
        self.best_move_arrow = None
        self.eval_cp = 0
        self.eval_text = "0.0"

        self.mode_var.set(actual_mode)
        self._sync_board_to_view()
        self._on_mode_change()
        if open_editor and not self.editor_active_var.get():
            self._toggle_editor()

    # ---------------- Chess.com Rules Helper ----------------
    def _chesscom_game_over(self, b: chess.Board) -> tuple[bool, str, str]:
        if b.is_checkmate():
            winner = "Black" if b.turn == chess.WHITE else "White"
            return True, f"Checkmate! {winner} wins.", "#ff5c5c"
        if b.is_stalemate():
            return True, "Draw by Stalemate.", "#f5d76e"
        if b.is_insufficient_material():
            return True, "Draw by Insufficient Material.", "#f5d76e"
        if b.is_repetition(3):
            return True, "Draw by Threefold Repetition.", "#f5d76e"
        if b.is_fifty_moves():
            return True, "Draw by 50-Move Rule.", "#f5d76e"
        return False, "", ""

    def _is_play_locked(self) -> bool:
        if self.mode_var.get() == "analysis" or self.editor_active_var.get():
            return False
        over, _, _ = self._chesscom_game_over(self.board)
        return over

    # ---------------- Engine Lifecycle ----------------
    def _start_engine(self) -> None:
        if not ENGINE_EXE.exists():
            self.engine_info_label.config(text=f"Engine not found: {ENGINE_EXE.name}")
            return
        try:
            popen_kwargs: dict = {"cwd": str(BUNDLE_DIR)}
            if sys.platform == "win32":
                popen_kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
            self.engine = chess.engine.SimpleEngine.popen_uci(str(ENGINE_EXE), **popen_kwargs)
            cfg = {}
            bp = self._active_book_path()
            sp = self._active_style_path()
            if bp.exists():
                cfg["BookPath"] = str(bp)
            if sp.exists():
                cfg["StylePath"] = str(sp)
            if cfg:
                self.engine.configure(cfg)
            self._apply_engine_style_options()
        except Exception as e:
            self.engine_info_label.config(text=f"Engine error: {e}")
            self.engine = None

    def _on_bot_mode_selected(self) -> None:
        pm = self.bot_play_mode_var.get()
        if pm == "stronger_self":
            self.imitate_mistakes_var.set(False)
        elif pm == "clone":
            self.imitate_mistakes_var.set(True)
        self._apply_engine_style_options()

    def _effective_bot_params(self) -> tuple[str, int, bool]:
        pm = self.bot_play_mode_var.get()
        if not self.bot_style_var.get():
            pm = "engine"
        elif pm == "clone" and not self.imitate_mistakes_var.get():
            pm = "stronger_self"
        use_book = (pm != "engine") and (self.mode_var.get() == "bot")
        strength = max(0, min(100, int(self.clone_strength_var.get())))
        return pm, strength, use_book

    def _apply_engine_style_options(self) -> None:
        if not self.engine:
            return
        pm, strength, use_book = self._effective_bot_params()
        temp_val = int(round(self.profile_temp)) if use_book else 0
        if pm == "stronger_self" or (use_book and not self.imitate_mistakes_var.get()):
            temp_val = min(temp_val, 25)
        try:
            with self.engine_lock:
                self.engine.configure({
                    "PlayMode": pm,
                    "CloneStrength": strength,
                    "UseBook": use_book,
                    "Deterministic": False,
                    "Temperature": temp_val,
                })
        except Exception:
            pass

    def _on_close(self) -> None:
        self._auto_record_game_if_ready()
        self.request_id += 1
        if self.engine:
            try:
                self.engine.quit()
            except Exception:
                pass
        self.root.destroy()

    # ---------------- Coordinate & Drawing ----------------
    def _board_metrics(self) -> tuple[float, float, float]:
        w = max(240, self.canvas.winfo_width())
        h = max(240, self.canvas.winfo_height())
        board_px = min(w, h) - 8
        sq_size = board_px / 8.0
        ox = (w - board_px) / 2.0
        oy = (h - board_px) / 2.0
        return ox, oy, sq_size

    def _sq_to_xy(self, sq: int, ox: float, oy: float, sq_size: float) -> tuple[float, float]:
        f = chess.square_file(sq)
        r = chess.square_rank(sq)
        col = (7 - f) if self.flipped else f
        row = r if self.flipped else (7 - r)
        return ox + col * sq_size, oy + row * sq_size

    def _xy_to_sq(self, x: float, y: float) -> int | None:
        ox, oy, sq_size = self._board_metrics()
        col = int((x - ox) // sq_size)
        row = int((y - oy) // sq_size)
        if not (0 <= col <= 7 and 0 <= row <= 7):
            return None
        f = (7 - col) if self.flipped else col
        r = row if self.flipped else (7 - row)
        return chess.square(f, r)

    def _draw_piece_on_canvas(self, cx: float, cy: float, sq_size: float, piece: chess.Piece, tag: str) -> None:
        px = int(sq_size * 0.88)
        photo = self.assets.get(piece.symbol(), px)
        if photo is not None:
            self.canvas.create_image(cx, cy, image=photo, tags=tag)
        else:
            col = "#ffffff" if piece.color == chess.WHITE else "#222222"
            self.canvas.create_text(
                cx, cy, text=piece.symbol(), fill=col,
                font=("Segoe UI", max(12, int(sq_size * 0.45)), "bold"), tags=tag
            )

    def _captured_summary(self) -> tuple[str, str]:
        start_counts = {chess.QUEEN: 1, chess.ROOK: 2, chess.BISHOP: 2, chess.KNIGHT: 2, chess.PAWN: 8}
        w_lost, b_lost = [], []
        w_mat, b_mat = 0, 0
        for pt in (chess.QUEEN, chess.ROOK, chess.BISHOP, chess.KNIGHT, chess.PAWN):
            wc = len(self.board.pieces(pt, chess.WHITE))
            bc = len(self.board.pieces(pt, chess.BLACK))
            w_mat += wc * PIECE_VALUES[pt]
            b_mat += bc * PIECE_VALUES[pt]
            for _ in range(max(0, start_counts[pt] - bc)):
                b_lost.append(UNI_CAP_B[pt])
            for _ in range(max(0, start_counts[pt] - wc)):
                w_lost.append(UNI_CAP_W[pt])
        diff = w_mat - b_mat
        w_str = "".join(b_lost) + (f" +{diff}" if diff > 0 else "")
        b_str = "".join(w_lost) + (f" +{-diff}" if diff < 0 else "")
        return w_str, b_str

    def _update_player_bars(self) -> None:
        mode = self.mode_var.get()
        r_tag = f" ({self.profile_rating})" if self.profile_rating > 0 else ""
        w_cap, b_cap = self._captured_summary()

        if mode == "bot":
            bot_label = f"{self.profile_name}{r_tag}"
            you_label = "You"
            top_is_white = self.flipped
            if top_is_white:
                top_name = you_label if self.human_color_var.get() == "white" else bot_label
                bot_name = bot_label if self.human_color_var.get() == "white" else you_label
            else:
                top_name = bot_label if self.human_color_var.get() == "white" else you_label
                bot_name = you_label if self.human_color_var.get() == "white" else bot_label
        elif mode == "2p":
            top_is_white = self.flipped
            top_name = "Player (White)" if top_is_white else "Player (Black)"
            bot_name = "Player (Black)" if top_is_white else "Player (White)"
        else:
            top_is_white = self.flipped
            top_name = "Analysis — White" if top_is_white else "Analysis — Black"
            bot_name = "Analysis — Black" if top_is_white else "Analysis — White"

        self.top_name_lbl.config(text=top_name)
        self.bottom_name_lbl.config(text=bot_name)
        self.top_cap_lbl.config(text=w_cap if top_is_white else b_cap)
        self.bottom_cap_lbl.config(text=b_cap if top_is_white else w_cap)

        turn_white = (self.board.turn == chess.WHITE)
        top_active = (turn_white == top_is_white)
        self.top_dot.config(fg=ACCENT_BLUE if top_active else "#475569")
        self.bottom_dot.config(fg=ACCENT_BLUE if not top_active else "#475569")

    def _draw_arrow(self, f_sq: int, t_sq: int, ox: float, oy: float, sq_size: float, color: str, width_ratio: float) -> None:
        fx, fy = self._sq_to_xy(f_sq, ox, oy, sq_size)
        tx, ty = self._sq_to_xy(t_sq, ox, oy, sq_size)
        cx0, cy0 = fx + sq_size / 2, fy + sq_size / 2
        cx1, cy1 = tx + sq_size / 2, ty + sq_size / 2
        dx, dy = cx1 - cx0, cy1 - cy0
        dist = (dx * dx + dy * dy) ** 0.5
        if dist > 1e-3:
            shrink = sq_size * 0.14
            cx1 -= (dx / dist) * shrink
            cy1 -= (dy / dist) * shrink
        self.canvas.create_line(
            cx0, cy0, cx1, cy1,
            fill=color, width=max(4, sq_size * width_ratio),
            capstyle=tk.ROUND, arrow=tk.LAST,
            arrowshape=(sq_size * 0.28, sq_size * 0.34, sq_size * 0.13)
        )

    def _redraw_board(self) -> None:
        self.canvas.delete("all")
        ox, oy, sq_size = self._board_metrics()
        theme = BOARD_THEMES.get(self.theme_var.get(), BOARD_THEMES["Midnight"])

        last_move = self.moves[self.view_index - 1] if (0 < self.view_index <= len(self.moves)) else None
        in_check_sq = self.board.king(self.board.turn) if (not self.editor_active_var.get() and self.board.is_check()) else None

        self.canvas.create_rectangle(
            ox - 2, oy - 2, ox + sq_size * 8 + 2, oy + sq_size * 8 + 2,
            fill=BORDER_SUBTLE, outline=""
        )

        for sq in chess.SQUARES:
            x0, y0 = self._sq_to_xy(sq, ox, oy, sq_size)
            x1, y1 = x0 + sq_size, y0 + sq_size
            is_light = (chess.square_file(sq) + chess.square_rank(sq)) % 2 == 1
            bg = theme["light"] if is_light else theme["dark"]

            if last_move and (sq == last_move.from_square or sq == last_move.to_square):
                bg = theme["last_light"] if is_light else theme["last_dark"]
            if self.selected_sq == sq:
                bg = theme["sel_light"] if is_light else theme["sel_dark"]
            if in_check_sq == sq:
                bg = HILITE_CHECK

            self.canvas.create_rectangle(x0, y0, x1, y1, fill=bg, outline="")

            if sq in self.user_circles:
                pad = sq_size * 0.05
                self.canvas.create_oval(
                    x0 + pad, y0 + pad, x1 - pad, y1 - pad,
                    outline="#eb6150", width=max(3.0, sq_size * 0.07)
                )

            f = chess.square_file(sq)
            r = chess.square_rank(sq)
            col = (7 - f) if self.flipped else f
            row = r if self.flipped else (7 - r)
            lbl_color = theme["lbl_on_light"] if is_light else theme["lbl_on_dark"]

            if self.show_all_coords_var.get():
                self.canvas.create_text(
                    x0 + 3, y0 + 2, text=chess.square_name(sq), anchor="nw",
                    fill=lbl_color, font=("Segoe UI", max(7, int(sq_size * 0.145)), "bold")
                )
            else:
                font_sz = max(8, int(sq_size * 0.16))
                if row == 7:
                    self.canvas.create_text(
                        x1 - 4, y1 - 3, text=chess.FILE_NAMES[f], anchor="se",
                        fill=lbl_color, font=("Segoe UI", font_sz, "bold")
                    )
                if col == 0:
                    self.canvas.create_text(
                        x0 + 4, y0 + 3, text=chess.RANK_NAMES[r], anchor="nw",
                        fill=lbl_color, font=("Segoe UI", font_sz, "bold")
                    )

            piece = self.board.piece_at(sq)
            if piece and not (self.drag_active and self.drag_from_sq == sq):
                self._draw_piece_on_canvas(x0 + sq_size / 2, y0 + sq_size / 2, sq_size, piece, "piece")

            if sq in self.legal_targets:
                cx, cy = x0 + sq_size / 2, y0 + sq_size / 2
                dot_col = theme["dot_light"] if is_light else theme["dot_dark"]
                is_cap = self.board.piece_at(sq) is not None or (
                    self.selected_sq is not None
                    and self.board.piece_type_at(self.selected_sq) == chess.PAWN
                    and sq == self.board.ep_square
                )
                if is_cap:
                    pad = sq_size * 0.06
                    self.canvas.create_oval(
                        x0 + pad, y0 + pad, x1 - pad, y1 - pad,
                        outline=dot_col, width=max(3.5, sq_size * 0.085)
                    )
                else:
                    r_dot = sq_size * 0.165
                    self.canvas.create_oval(
                        cx - r_dot, cy - r_dot, cx + r_dot, cy + r_dot,
                        fill=dot_col, outline=""
                    )

        if self.show_arrows_var.get() and not self.editor_active_var.get():
            if last_move is not None:
                self._draw_arrow(last_move.from_square, last_move.to_square, ox, oy, sq_size, theme["last_arrow"], 0.085)
            if self.mode_var.get() == "analysis" and self.best_move_arrow is not None:
                self._draw_arrow(self.best_move_arrow[0], self.best_move_arrow[1], ox, oy, sq_size, theme["best_arrow"], 0.12)
            for af, at in self.user_arrows:
                self._draw_arrow(af, at, ox, oy, sq_size, theme["user_arrow"], 0.125)

        self._update_player_bars()
        self._redraw_eval_bar()

    def _redraw_eval_bar(self) -> None:
        self.eval_canvas.delete("all")
        w = max(10, self.eval_canvas.winfo_width())
        h = max(100, self.eval_canvas.winfo_height())
        clamped = max(-1000, min(1000, self.eval_cp))
        white_frac = 0.5 + (clamped / 2200.0)
        white_h = h * white_frac
        self.eval_canvas.create_rectangle(0, 0, w, h - white_h, fill="#1e293b", outline="")
        self.eval_canvas.create_rectangle(0, h - white_h, w, h, fill="#f1f5f9", outline="")
        self.eval_label.config(text=self.eval_text)

    # ---------------- Mouse Interaction ----------------
    def _on_mouse_down(self, event: tk.Event) -> None:
        sq = self._xy_to_sq(event.x, event.y)
        if sq is None:
            return

        if self.editor_active_var.get():
            self._editor_apply_square(sq)
            return

        had_ann = bool(self.user_arrows or self.user_circles)
        if had_ann and sq not in self.legal_targets:
            self.user_arrows.clear()
            self.user_circles.clear()

        if self._is_play_locked() or self._is_bot_turn():
            if had_ann:
                self._redraw_board()
            return

        if self.selected_sq is not None and sq in self.legal_targets:
            self._try_human_move(self.selected_sq, sq)
            return

        piece = self.board.piece_at(sq)
        if piece and piece.color == self.board.turn:
            self.selected_sq = sq
            self.legal_targets = {m.to_square for m in self.board.legal_moves if m.from_square == sq}
            self.drag_from_sq = sq
            self.drag_active = False
            self._redraw_board()
        else:
            self.selected_sq = None
            self.legal_targets.clear()
            self._redraw_board()

    def _on_mouse_drag(self, event: tk.Event) -> None:
        if self.editor_active_var.get() or self.drag_from_sq is None or self._is_play_locked() or self._is_bot_turn():
            return
        self.drag_active = True
        self._redraw_board()
        piece = self.board.piece_at(self.drag_from_sq)
        if piece:
            _, _, sq_size = self._board_metrics()
            self._draw_piece_on_canvas(event.x, event.y, sq_size * 1.08, piece, "drag_piece")

    def _on_mouse_up(self, event: tk.Event) -> None:
        if self.editor_active_var.get() or self.drag_from_sq is None:
            return
        was_drag = self.drag_active
        from_sq = self.drag_from_sq
        self.drag_from_sq = None
        self.drag_active = False

        if was_drag and not self._is_play_locked():
            to_sq = self._xy_to_sq(event.x, event.y)
            if to_sq is not None and to_sq in self.legal_targets:
                self._try_human_move(from_sq, to_sq)
                return
            self._redraw_board()

    def _on_right_down(self, event: tk.Event) -> None:
        sq = self._xy_to_sq(event.x, event.y)
        if self.editor_active_var.get():
            if sq is not None:
                self.board.remove_piece_at(sq)
                self._redraw_board()
            return
        self.rdrag_from_sq = sq

    def _on_right_up(self, event: tk.Event) -> None:
        if self.editor_active_var.get() or self.rdrag_from_sq is None:
            return
        from_sq = self.rdrag_from_sq
        self.rdrag_from_sq = None
        to_sq = self._xy_to_sq(event.x, event.y)
        if to_sq is None:
            return
        if to_sq == from_sq:
            if to_sq in self.user_circles:
                self.user_circles.remove(to_sq)
            else:
                self.user_circles.add(to_sq)
        else:
            pair = (from_sq, to_sq)
            if pair in self.user_arrows:
                self.user_arrows.remove(pair)
            else:
                self.user_arrows.append(pair)
        self._redraw_board()

    # ---------------- Move Execution & History ----------------
    def _is_bot_turn(self) -> bool:
        if self.mode_var.get() != "bot" or self.editor_active_var.get():
            return False
        over, _, _ = self._chesscom_game_over(self.board)
        if over:
            return False
        human_col = chess.WHITE if self.human_color_var.get() == "white" else chess.BLACK
        return self.board.turn != human_col

    def _ask_promotion(self, color: chess.Color) -> int:
        dlg = tk.Toplevel(self.root)
        dlg.title("Promote Pawn")
        dlg.configure(bg=BG_PANEL)
        dlg.transient(self.root)
        dlg.grab_set()
        choice = tk.IntVar(value=chess.QUEEN)

        tk.Label(dlg, text="Choose Promotion:", bg=BG_PANEL, fg=FG_TEXT, font=("Segoe UI", 10, "bold")).pack(pady=8, padx=14)
        row = tk.Frame(dlg, bg=BG_PANEL)
        row.pack(padx=12, pady=(0, 12))
        syms = [("Q", chess.QUEEN), ("R", chess.ROOK), ("B", chess.BISHOP), ("N", chess.KNIGHT)] if color == chess.WHITE \
            else [("q", chess.QUEEN), ("r", chess.ROOK), ("b", chess.BISHOP), ("n", chess.KNIGHT)]
        self._promo_icons: list[ImageTk.PhotoImage] = []
        for sym, pt in syms:
            ico = self.assets.get(sym, 48)
            if ico is not None:
                self._promo_icons.append(ico)
                btn = tk.Button(row, image=ico, bg="#243042", activebackground=ACCENT, relief=tk.FLAT, command=lambda p=pt: (choice.set(p), dlg.destroy()))
            else:
                btn = tk.Button(row, text=sym, font=("Segoe UI", 16, "bold"), width=3, bg="#243042", fg=FG_TEXT, command=lambda p=pt: (choice.set(p), dlg.destroy()))
            btn.pack(side=tk.LEFT, padx=4)
        self.root.wait_window(dlg)
        return choice.get()

    def _try_human_move(self, from_sq: int, to_sq: int) -> None:
        candidates = [m for m in self.board.legal_moves if m.from_square == from_sq and m.to_square == to_sq]
        if not candidates:
            return
        move = candidates[0]
        if len(candidates) > 1:
            promo = self._ask_promotion(self.board.turn)
            move = next((m for m in candidates if m.promotion == promo), candidates[0])
        self._commit_move(move)

    def _commit_move(self, move: chess.Move) -> None:
        if self.view_index < len(self.moves):
            self.moves = self.moves[: self.view_index]
        self.moves.append(move)
        self.view_index = len(self.moves)
        self.selected_sq = None
        self.legal_targets.clear()
        self.user_arrows.clear()
        self.user_circles.clear()
        self.best_move_arrow = None
        self.current_game_saved = False

        self._sync_board_to_view()

        over, _, _ = self._chesscom_game_over(self.board)
        if over and self.mode_var.get() in ("bot", "2p"):
            self._auto_record_game_if_ready(force_even_short=True)

        if self.mode_var.get() == "2p" and not self.lock_board_var.get() and self.auto_flip_2p_var.get() and not over:
            self.flipped = (self.board.turn == chess.BLACK)
            self._redraw_board()

        self._after_position_changed()

    def _sync_board_to_view(self) -> None:
        b = self.initial_board.copy(stack=False)
        for m in self.moves[: self.view_index]:
            b.push(m)
        self.board = b
        self._update_move_list()
        self._update_status()
        self._redraw_board()

    def _update_move_list(self) -> None:
        b = self.initial_board.copy(stack=False)
        rows: list[str] = []
        idx = 0
        while idx < len(self.moves):
            move_num = b.fullmove_number
            if b.turn == chess.WHITE:
                w_san = b.san(self.moves[idx])
                b.push(self.moves[idx])
                idx += 1
                b_san = ""
                if idx < len(self.moves):
                    b_san = b.san(self.moves[idx])
                    b.push(self.moves[idx])
                    idx += 1
                rows.append(f"{move_num:>3}. {w_san:<8} {b_san}")
            else:
                b_san = b.san(self.moves[idx])
                b.push(self.moves[idx])
                idx += 1
                rows.append(f"{move_num:>3}. {'...':<8} {b_san}")

        self.moves_text.config(state=tk.NORMAL)
        self.moves_text.delete("1.0", tk.END)
        self.moves_text.insert("1.0", "\n".join(rows))
        self.moves_text.see(tk.END)
        self.moves_text.config(state=tk.DISABLED)

    def _update_status(self) -> None:
        if self.editor_active_var.get():
            self.status_label.config(text="Editor Mode: Place/remove pieces, then click Analyze, Bot, or 2P", fg=ACCENT_BLUE)
            return

        over, msg, col = self._chesscom_game_over(self.board)
        if over:
            self.status_label.config(text=msg, fg=col)
            return

        turn_str = "White" if self.board.turn == chess.WHITE else "Black"
        chk = " (CHECK!)" if self.board.is_check() else ""
        if self._is_bot_turn():
            self.status_label.config(text=f"{turn_str} (Clone Bot) is thinking...{chk}", fg=ACCENT_BLUE)
        else:
            self.status_label.config(text=f"{turn_str} to move{chk}", fg=ACCENT)

    def _after_position_changed(self) -> None:
        self.request_id += 1
        if self._is_bot_turn():
            self._trigger_bot_move()
        else:
            self._trigger_live_eval()

    def _poll_ui_queue(self) -> None:
        while True:
            try:
                fn = self.ui_queue.get_nowait()
            except queue.Empty:
                break
            try:
                fn()
            except Exception:
                pass
        if self.root.winfo_exists():
            self.root.after(40, self._poll_ui_queue)

    # ---------------- Auto-Sync Local Games & Chess.com ----------------
    def _build_current_pgn_game(self) -> chess.pgn.Game:
        game = chess.pgn.Game()
        now = datetime.now(timezone.utc)
        game.headers["Event"] = "SHECC Local Game"
        game.headers["Site"] = "SHECC"
        game.headers["Date"] = now.strftime("%Y.%m.%d")
        game.headers["UTCDate"] = now.strftime("%Y.%m.%d")
        game.headers["UTCTime"] = now.strftime("%H:%M:%S")
        if self.initial_board.fen() != chess.STARTING_FEN:
            game.setup(self.initial_board)

        b = self.initial_board.copy(stack=False)
        node = game
        for m in self.moves:
            node = node.add_variation(m)
            b.push(m)

        if b.is_checkmate():
            game.headers["Result"] = "0-1" if b.turn == chess.WHITE else "1-0"
        elif self._chesscom_game_over(b)[0]:
            game.headers["Result"] = "1/2-1/2"
        else:
            game.headers["Result"] = "*"

        if self.mode_var.get() == "bot":
            h_col = self.human_color_var.get()
            game.headers["White"] = "You" if h_col == "white" else self.profile_name
            game.headers["Black"] = self.profile_name if h_col == "white" else "You"
        else:
            game.headers["White"] = "Player 1"
            game.headers["Black"] = "Player 2"
        return game

    def _on_toggle_include_local(self) -> None:
        inc = bool(self.include_local_in_profile_var.get())
        pths = self._profile_paths()
        with self.db_lock:
            self.db.save(pths["db"])
            entries, style = self.db.export_files(pths["book"], pths["style"], include_local=inc)
            record_profile_snapshot(style, pths["history"], reason="toggle_include_local", book_entries=entries)
        self._reload_engine_profile()
        if hasattr(self, "home_status_lbl"):
            state_txt = "included in" if inc else "separated from"
            self.home_status_lbl.config(text=f"Local SHECC matches are now {state_txt} active profile.", fg=ACCENT_BLUE)

    def _auto_record_game_if_ready(self, force_even_short: bool = False) -> None:
        if self.current_game_saved or not self.moves:
            return
        if not force_even_short and len(self.moves) < 4:
            return
        self.current_game_saved = True

        game = self._build_current_pgn_game()
        pgn_str = str(game)
        pths = self._profile_paths()

        pths["played_pgn"].parent.mkdir(parents=True, exist_ok=True)
        with pths["played_pgn"].open("a", encoding="utf-8") as f:
            f.write(pgn_str + "\n\n")

        # Keep raw historical PGNs immutable; record local games in SHECC's separate local bucket
        if self.mode_var.get() != "bot" or self.initial_board.fen() != chess.STARTING_FEN:
            return

        h_col = chess.WHITE if self.human_color_var.get() == "white" else chess.BLACK
        inc_local = bool(self.include_local_in_profile_var.get())
        with self.db_lock:
            added = self.db.ingest_game(game, force_colors=[h_col], source="shecc_local")
            if added:
                self.db.save(pths["db"])
                if inc_local:
                    self.db.export_files(pths["book"], pths["style"], include_local=True)
        if added:
            self._reload_engine_profile()
            if hasattr(self, "home_status_lbl"):
                self.home_status_lbl.config(
                    text=f"Saved local match to played_games.pgn (Local: {self.db.local_games_analyzed:,}, Historical: {self.db.games_analyzed:,})",
                    fg=ACCENT
                )

    def _sync_chesscom_clicked(self) -> None:
        if self.sync_running:
            return
        self.sync_running = True
        if hasattr(self, "home_status_lbl"):
            self.home_status_lbl.config(text="Syncing new games from Chess.com...", fg=ACCENT_BLUE)

        inc_local = bool(self.include_local_in_profile_var.get())
        pths = self._profile_paths()

        def worker() -> None:
            try:
                if getattr(self, "active_profile_id", "ptm") != "ptm":
                    self.profile_manager.require_consent(self.active_profile_id)
                with self.db_lock:
                    added, total = self.db.sync_chesscom(append_pgn_path=pths["pgn"], delay=0.05)
                    if added > 0:
                        self.db.save(pths["db"])
                        entries, style = self.db.export_files(pths["book"], pths["style"], include_local=inc_local)
                        record_profile_snapshot(style, pths["history"], reason="chesscom_sync", book_entries=entries)
                    elif not pths["db"].exists():
                        self.db.save(pths["db"])
                err = None
            except Exception as e:
                added, total, err = 0, self.games_count, str(e)
            self.ui_queue.put(lambda: self._on_sync_done(added, total, err))

        threading.Thread(target=worker, daemon=True).start()

    def _on_sync_done(self, added: int, total: int, err: str | None) -> None:
        self.sync_running = False
        if err:
            msg, col = f"Chess.com sync failed: {err[:60]}", "#ff5c5c"
        elif added > 0:
            self._reload_engine_profile()
            msg, col = f"Synced +{added} new Chess.com games! ({total:,} unique games total)", ACCENT
        else:
            msg, col = f"Chess.com up to date ({total:,} unique games, 0 duplicates added)", ACCENT

        if hasattr(self, "home_status_lbl"):
            self.home_status_lbl.config(text=msg, fg=col)
        if self.active_screen == "game":
            self.status_label.config(text=msg, fg=col)

    def _edit_sync_accounts(self) -> None:
        current = ", ".join(self.db.sync_accounts)
        entered = simpledialog.askstring(
            "Chess.com Accounts",
            "Comma-separated Chess.com usernames to sync & learn from:",
            initialvalue=current,
            parent=self.root,
        )
        if not entered:
            return
        accs = [a.strip() for a in entered.split(",") if a.strip()]
        if not accs:
            return
        with self.db_lock:
            self.db.sync_accounts = accs
            for a in accs:
                if a.lower() not in {t.lower() for t in self.db.targets}:
                    self.db.targets.append(a)
            self.db.save(USER_DB_PATH)
        self._update_home_stats()
        if hasattr(self, "home_status_lbl"):
            self.home_status_lbl.config(text=f"Saved {len(accs)} accounts. Click Sync Chess.com to fetch.", fg=ACCENT_BLUE)

    # ---------------- Engine Async Calls (Live Eval in ALL Modes!) ----------------
    def _apply_eval_info(self, analyzed_board: chess.Board, info: dict | None, show_best_arrow: bool) -> None:
        if info is None:
            return
        score = info.get("score")
        pv = info.get("pv", [])
        depth = info.get("depth", 0)
        nodes = info.get("nodes", 0)

        if score is not None:
            ws = score.white()
            if ws.is_mate():
                m = ws.mate()
                self.eval_cp = 1000 if (m and m > 0) else -1000
                self.eval_text = f"M{abs(m)}" if m else "M"
            else:
                cp = ws.score() or 0
                self.eval_cp = cp
                self.eval_text = f"{cp / 100.0:+.1f}"

        best_san = "-"
        if show_best_arrow and pv:
            best_mv = pv[0]
            if best_mv in analyzed_board.legal_moves:
                best_san = analyzed_board.san(best_mv)
                self.best_move_arrow = (best_mv.from_square, best_mv.to_square)
            else:
                self.best_move_arrow = None
        else:
            self.best_move_arrow = None

        if self.mode_var.get() == "analysis":
            self.engine_info_label.config(text=f"Eval: {self.eval_text}  |  Depth: {depth}  |  Nodes: {nodes:,}\nBest Move: {best_san}")
        else:
            self.engine_info_label.config(text=f"Live Eval: {self.eval_text}  (Depth {depth})")
        self._redraw_board()

    def _trigger_bot_move(self) -> None:
        if not self.engine or self.editor_active_var.get():
            return
        req = self.request_id
        board_copy = self.board.copy(stack=True)
        want_eval = self.live_eval_var.get()
        pm, strength, use_book = self._effective_bot_params()
        self.bot_thinking = True

        def worker() -> None:
            mv = None
            human_eval_info = None
            try:
                with self.engine_lock:
                    if want_eval:
                        self.engine.configure({
                            "PlayMode": "engine",
                            "UseBook": False,
                            "Deterministic": True,
                            "Temperature": 0,
                        })
                        human_eval_info = self.engine.analyse(board_copy, chess.engine.Limit(depth=5))
                    self.engine.configure({
                        "PlayMode": pm,
                        "CloneStrength": strength,
                        "UseBook": use_book,
                        "Deterministic": False,
                        "Temperature": int(round(self.profile_temp)) if use_book else 0,
                    })
                    res = self.engine.play(board_copy, chess.engine.Limit(time=0.8))
                    mv = res.move
            except Exception:
                mv = None
            self.ui_queue.put(lambda: self._on_bot_move_ready(req, board_copy, human_eval_info, mv))

        threading.Thread(target=worker, daemon=True).start()

    def _on_bot_move_ready(self, req: int, pre_board: chess.Board, human_eval_info: dict | None, mv: chess.Move | None) -> None:
        self.bot_thinking = False
        if req != self.request_id:
            return
        if human_eval_info is not None and self.live_eval_var.get():
            self._apply_eval_info(pre_board, human_eval_info, show_best_arrow=False)
        if mv is None or mv not in self.board.legal_moves:
            return
        self._commit_move(mv)

    def _trigger_live_eval(self) -> None:
        if not self.live_eval_var.get() or self.editor_active_var.get() or self.active_screen != "game":
            self.best_move_arrow = None
            self._redraw_board()
            return
        if not self.engine:
            return

        # Terminal checkmate / stalemate quick score display
        if self.board.is_checkmate():
            self.eval_cp = -1000 if self.board.turn == chess.WHITE else 1000
            self.eval_text = "M0"
            self.best_move_arrow = None
            self.engine_info_label.config(text="Checkmate")
            self._redraw_board()
            return
        if self.board.is_stalemate():
            self.eval_cp = 0
            self.eval_text = "0.0"
            self.best_move_arrow = None
            self.engine_info_label.config(text="Draw (Stalemate)")
            self._redraw_board()
            return

        req = self.request_id
        board_copy = self.board.copy(stack=True)
        is_analysis = (self.mode_var.get() == "analysis")
        pm, strength, use_book = self._effective_bot_params()
        depth = 7 if is_analysis else 6

        def worker() -> None:
            info = None
            try:
                with self.engine_lock:
                    self.engine.configure({"PlayMode": "engine", "UseBook": False, "Deterministic": True, "Temperature": 0})
                    info = self.engine.analyse(board_copy, chess.engine.Limit(depth=depth))
                    self.engine.configure({
                        "PlayMode": pm,
                        "CloneStrength": strength,
                        "UseBook": use_book,
                        "Deterministic": False,
                        "Temperature": int(round(self.profile_temp)) if use_book else 0,
                    })
            except Exception:
                info = None
            self.ui_queue.put(lambda: self._on_live_eval_ready(req, board_copy, info, is_analysis))

        threading.Thread(target=worker, daemon=True).start()

    def _on_live_eval_ready(self, req: int, analyzed_board: chess.Board, info: dict | None, is_analysis: bool) -> None:
        if req != self.request_id or info is None:
            return
        self._apply_eval_info(analyzed_board, info, show_best_arrow=is_analysis)

    # ---------------- Mode, Lock, Orientation & Editor ----------------
    def _sync_lock_ui_state(self) -> None:
        locked = self.lock_board_var.get()
        if locked:
            self.rotate_btn.config(text="Locked", state=tk.DISABLED)
            self.auto_flip_chk.state(["disabled"])
            if self.mode_var.get() == "bot":
                self.flipped = (self.human_color_var.get() == "black")
        else:
            self.rotate_btn.config(text="Rotate", state=tk.NORMAL)
            self.auto_flip_chk.state(["!disabled"])

    def _on_lock_toggle(self) -> None:
        self._sync_lock_ui_state()
        self._redraw_board()

    def _on_mode_change(self) -> None:
        for f in (self.bot_opts, self.two_p_opts, self.analysis_opts):
            f.pack_forget()
        self.editor_frame.pack_forget()
        self.editor_active_var.set(False)
        self.best_move_arrow = None

        m = self.mode_var.get()
        if m == "bot":
            self.mode_title_lbl.config(text="Play vs Clone Bot")
            self.bot_opts.pack(fill=tk.X, pady=(4, 0))
            self.flipped = (self.human_color_var.get() == "black")
        elif m == "2p":
            self.mode_title_lbl.config(text="2 Players (Pass & Play)")
            self.two_p_opts.pack(fill=tk.X, pady=(4, 0))
        else:
            self.mode_title_lbl.config(text="Analysis & Board Editor")
            self.analysis_opts.pack(fill=tk.X, pady=(4, 0))

        self._sync_lock_ui_state()
        self._apply_engine_style_options()
        self._update_status()
        self._redraw_board()
        self._after_position_changed()

    def _toggle_editor(self) -> None:
        active = not self.editor_active_var.get()
        self.editor_active_var.set(active)
        self.selected_sq = None
        self.legal_targets.clear()
        self.best_move_arrow = None

        if active:
            self.request_id += 1
            self.editor_turn_var.set("w" if self.board.turn == chess.WHITE else "b")
            self.castle_wk.set(bool(self.board.castling_rights & chess.BB_H1))
            self.castle_wq.set(bool(self.board.castling_rights & chess.BB_A1))
            self.castle_bk.set(bool(self.board.castling_rights & chess.BB_H8))
            self.castle_bq.set(bool(self.board.castling_rights & chess.BB_A8))
            self.editor_frame.pack(fill=tk.X, padx=10, pady=(0, 8), after=self.settings_card)
        else:
            self.editor_frame.pack_forget()

        self._update_status()
        self._redraw_board()

    def _editor_apply_square(self, sq: int) -> None:
        val = self.editor_piece_var.get()
        if val == "ERASE":
            self.board.remove_piece_at(sq)
        else:
            p = chess.Piece.from_symbol(val)
            existing = self.board.piece_at(sq)
            if existing == p:
                self.board.remove_piece_at(sq)
            else:
                self.board.set_piece_at(sq, p)
        self._redraw_board()

    def _editor_start_pos(self) -> None:
        self.board = chess.Board()
        self.editor_turn_var.set("w")
        self.castle_wk.set(True)
        self.castle_wq.set(True)
        self.castle_bk.set(True)
        self.castle_bq.set(True)
        self._redraw_board()

    def _editor_clear_board(self) -> None:
        self.board.clear()
        self.castle_wk.set(False)
        self.castle_wq.set(False)
        self.castle_bk.set(False)
        self.castle_bq.set(False)
        self._redraw_board()

    def _finish_editor(self, target_mode: str) -> None:
        b = self.board.copy(stack=False)
        b.turn = chess.WHITE if self.editor_turn_var.get() == "w" else chess.BLACK

        cr = 0
        if self.castle_wk.get() and b.piece_at(chess.E1) == chess.Piece(chess.KING, chess.WHITE) and b.piece_at(chess.H1) == chess.Piece(chess.ROOK, chess.WHITE):
            cr |= chess.BB_H1
        if self.castle_wq.get() and b.piece_at(chess.E1) == chess.Piece(chess.KING, chess.WHITE) and b.piece_at(chess.A1) == chess.Piece(chess.ROOK, chess.WHITE):
            cr |= chess.BB_A1
        if self.castle_bk.get() and b.piece_at(chess.E8) == chess.Piece(chess.KING, chess.BLACK) and b.piece_at(chess.H8) == chess.Piece(chess.ROOK, chess.BLACK):
            cr |= chess.BB_H8
        if self.castle_bq.get() and b.piece_at(chess.E8) == chess.Piece(chess.KING, chess.BLACK) and b.piece_at(chess.A8) == chess.Piece(chess.ROOK, chess.BLACK):
            cr |= chess.BB_A8
        b.castling_rights = cr
        b.ep_square = None

        if len(b.pieces(chess.KING, chess.WHITE)) != 1 or len(b.pieces(chess.KING, chess.BLACK)) != 1:
            messagebox.showwarning("Invalid Position", "Position must have exactly 1 White King and 1 Black King.")
            return
        if b.was_into_check():
            messagebox.showwarning("Illegal Position", "The side NOT to move cannot already be in check.")
            return

        self.initial_board = b
        self.moves.clear()
        self.view_index = 0
        self.current_game_saved = False
        self.editor_active_var.set(False)
        self.editor_frame.pack_forget()
        self.mode_var.set(target_mode)
        self._sync_board_to_view()
        self._on_mode_change()

    # ---------------- Navigation & Utility Buttons ----------------
    def _nav_start(self) -> None:
        self.view_index = 0
        self._sync_board_to_view()
        self._trigger_live_eval()

    def _nav_prev(self) -> None:
        if self.view_index > 0:
            self.view_index -= 1
            self._sync_board_to_view()
            self._trigger_live_eval()

    def _nav_next(self) -> None:
        if self.view_index < len(self.moves):
            self.view_index += 1
            self._sync_board_to_view()
            self._trigger_live_eval()

    def _nav_end(self) -> None:
        self.view_index = len(self.moves)
        self._sync_board_to_view()
        self._trigger_live_eval()

    def _new_game(self) -> None:
        self._auto_record_game_if_ready()
        self.request_id += 1
        self.initial_board = chess.Board()
        self.moves.clear()
        self.view_index = 0
        self.current_game_saved = False
        self.selected_sq = None
        self.legal_targets.clear()
        self.user_arrows.clear()
        self.user_circles.clear()
        self.best_move_arrow = None
        self.eval_cp = 0
        self.eval_text = "0.0"
        if self.editor_active_var.get():
            self.editor_active_var.set(False)
            self.editor_frame.pack_forget()
        self._sync_board_to_view()
        self._after_position_changed()

    def _flip_board(self) -> None:
        if self.lock_board_var.get():
            self.status_label.config(text="Board is locked! Uncheck 'Lock Board Side' to rotate.", fg="#f5d76e")
            return
        self.flipped = not self.flipped
        self._redraw_board()

    def _copy_fen(self) -> None:
        fen = self.board.fen()
        self.root.clipboard_clear()
        self.root.clipboard_append(fen)
        self.status_label.config(text=f"Copied FEN: {fen[:36]}...", fg=ACCENT_BLUE)

    def _load_fen_dialog(self) -> None:
        fen = simpledialog.askstring("Load FEN", "Paste FEN string:", parent=self.root)
        if not fen:
            return
        try:
            b = chess.Board(fen.strip())
        except Exception as e:
            messagebox.showerror("Invalid FEN", str(e))
            return
        self.initial_board = b
        self.moves.clear()
        self.view_index = 0
        self.current_game_saved = False
        self.selected_sq = None
        self.legal_targets.clear()
        self.user_arrows.clear()
        self.user_circles.clear()
        self.best_move_arrow = None
        self._sync_board_to_view()
        self._after_position_changed()

    # ---------------- Phase 5 & 6: Explainability, Memory & Profile Lifecycle ----------------
    def _start_memory_index_loader(self) -> None:
        pths = self._profile_paths()
        pgn_src = pths["pgn"] if (pths["pgn"].exists() or self.active_profile_id != "ptm") else _resolve_data_file("data/my_games.pgn")
        targets = list(self.db.targets)

        def worker() -> None:
            try:
                idx = HistoricalMemoryIndex.from_pgn_path(pgn_src, targets=targets)
                with self.memory_lock:
                    self.memory_index = idx
            except Exception:
                pass

        threading.Thread(target=worker, daemon=True).start()

    def _active_style_dict(self) -> dict:
        inc = bool(self.include_local_in_profile_var.get())
        sp = self._active_style_path()
        if sp.exists():
            try:
                return json.loads(sp.read_text(encoding="utf-8"))
            except Exception:
                pass
        return self.db.build_style_dict(include_local=inc)

    def _show_text_modal(self, title: str, body: str, width: int = 86, height: int = 24) -> None:
        dlg = tk.Toplevel(self.root)
        dlg.title(title)
        dlg.configure(bg=BG_PANEL)
        dlg.transient(self.root)
        txt = tk.Text(
            dlg, bg=BG_INPUT, fg=FG_TEXT, font=("Consolas", 9),
            width=width, height=height, wrap=tk.WORD, padx=10, pady=8, relief=tk.FLAT
        )
        txt.pack(fill=tk.BOTH, expand=True, padx=12, pady=(12, 6))
        txt.insert("1.0", body)
        txt.config(state=tk.DISABLED)
        ttk.Button(dlg, text="Close", style="Green.TButton", command=dlg.destroy).pack(pady=(0, 10))

    def _explain_current_position(self) -> None:
        if not list(self.board.legal_moves):
            messagebox.showinfo("Explain Move", "No legal moves in this terminal position.", parent=self.root)
            return
        board_copy = self.board.copy(stack=False)
        ply = len(self.moves[: self.view_index])
        pm, strength, use_book = self._effective_bot_params()
        imitate_err = bool(self.imitate_mistakes_var.get()) and (pm != "stronger_self")
        style_dict = self._active_style_dict()
        weights = style_dict.get("policy_weights", DEFAULT_POLICY_WEIGHTS_17)

        if hasattr(self, "explain_btn"):
            self.explain_btn.config(state=tk.DISABLED)
        self.status_label.config(text="Building evidence-grounded explanation...", fg=ACCENT_BLUE)

        def worker() -> None:
            cp_by_uci: dict[str, float] = {}
            if self.engine:
                try:
                    with self.engine_lock:
                        cp_by_uci = get_engine_candidate_scores(board_copy, self.engine, depth=4, multipv=4)
                        self.engine.configure({
                            "PlayMode": pm,
                            "CloneStrength": strength,
                            "UseBook": use_book,
                            "Deterministic": False,
                            "Temperature": int(round(self.profile_temp)) if use_book else 0,
                        })
                except Exception:
                    cp_by_uci = {}

            with self.db_lock:
                book_ref = dict(self.db.book_counts)
            sel = PersonalityMoveSelector(weights, book_ref)
            cfg = SelectorConfig(
                mode=pm,
                clone_strength=strength,
                deterministic=True,
                imitate_mistakes=imitate_err,
            )
            res = sel.score_moves(board_copy, ply, cfg, cp_by_uci=cp_by_uci)
            with self.memory_lock:
                mem_idx = self.memory_index
            exp = explain_move_decision(
                board_copy,
                ply,
                res,
                style_profile=style_dict,
                memory_index=mem_idx,
                imitate_mistakes=imitate_err,
            )
            text = format_explanation_text(exp)
            self.ui_queue.put(lambda: self._on_explain_ready(text))

        threading.Thread(target=worker, daemon=True).start()

    def _on_explain_ready(self, text: str) -> None:
        if hasattr(self, "explain_btn"):
            self.explain_btn.config(state=tk.NORMAL)
        self.last_explanation_text = text
        self._update_status()
        if self.active_screen == "game":
            self._show_text_modal("Move Explainability & Historical Memory", text)

    def _open_profile_tools_dialog(self) -> None:
        dlg = tk.Toplevel(self.root)
        dlg.title("Profile Tools — Multi-Player, Drift, Shadow Eval & Rollback")
        dlg.configure(bg=BG_PANEL)
        dlg.transient(self.root)

        hdr = tk.Frame(dlg, bg=BG_PANEL)
        hdr.pack(fill=tk.X, padx=14, pady=(12, 4))
        tk.Label(
            hdr, text="SHECC Multi-Player Isolation, Evolution & Rollback",
            bg=BG_PANEL, fg=ACCENT, font=("Segoe UI", 11, "bold")
        ).pack(side=tk.LEFT)
        self.active_prof_lbl = tk.Label(
            hdr, text=f"Active: {self.active_profile_id}",
            bg=BG_PANEL, fg=ACCENT_BLUE, font=("Segoe UI", 9, "bold")
        )
        self.active_prof_lbl.pack(side=tk.RIGHT)

        prof_bar = tk.Frame(dlg, bg=BG_CARD, padx=10, pady=6)
        prof_bar.pack(fill=tk.X, padx=14, pady=4)
        tk.Label(prof_bar, text="Isolated Profile:", bg=BG_CARD, fg=FG_MUTED, font=("Segoe UI", 9)).pack(side=tk.LEFT)
        selected_pid = tk.StringVar(value=self.active_profile_id)
        prof_combo = ttk.Combobox(prof_bar, textvariable=selected_pid, state="readonly", width=22)
        prof_combo.pack(side=tk.LEFT, padx=6)

        def refresh_profile_list() -> None:
            profs = self.profile_manager.list_profiles()
            prof_combo["values"] = [p["profile_id"] for p in profs]
            selected_pid.set(self.active_profile_id)
            self.active_prof_lbl.config(text=f"Active: {self.active_profile_id}")

        out_box = tk.Text(
            dlg, bg=BG_INPUT, fg=FG_TEXT, font=("Consolas", 9),
            width=88, height=18, wrap=tk.WORD, padx=10, pady=8, relief=tk.FLAT
        )
        out_box.pack(fill=tk.BOTH, expand=True, padx=14, pady=6)

        def set_text(msg: str) -> None:
            out_box.config(state=tk.NORMAL)
            out_box.delete("1.0", tk.END)
            out_box.insert("1.0", msg)
            out_box.config(state=tk.DISABLED)

        def show_history_diff() -> None:
            pths = self._profile_paths()
            hist = list_profile_history(pths["history"])
            cur = self._active_style_dict()
            lines: list[str] = [
                f"Active Profile: {self.active_profile_id} ({cur.get('player_name', 'ptm')})",
                f"Recorded Snapshots ({len(hist)} entries in {pths['history'].name}):",
            ]
            for h in hist[:10]:
                lines.append(
                    f"  - {h['timestamp_utc']} | {h['reason']} | games={h['games_analyzed']} "
                    f"| agg={h.get('aggression')} | temp={h.get('temperature')}"
                )
            lines.append("")
            if hist:
                snap = load_snapshot_profile(pths["history"], hist[0]["snapshot_file"])
                if snap:
                    drift = detect_profile_drift(snap, cur)
                    lines.append(drift["summary"])
                    lines.append("")
                    lines.append(format_profile_diff(compare_profiles(snap, cur)))
            else:
                hist_only = self.db.build_style_dict(include_local=False)
                with_loc = self.db.build_style_dict(include_local=True)
                drift = detect_profile_drift(hist_only, with_loc)
                lines.append("Baseline vs Local-Included Drift Check: " + drift["summary"])
                lines.append("")
                lines.append(format_profile_diff(compare_profiles(hist_only, with_loc)))
            set_text("\n".join(lines))

        def do_switch_profile() -> None:
            pid = selected_pid.get().strip()
            if not pid:
                return
            try:
                self._switch_active_profile(pid)
                refresh_profile_list()
                show_history_diff()
            except Exception as e:
                messagebox.showerror("Switch Profile Error", str(e), parent=dlg)

        def do_create_profile() -> None:
            cdlg = tk.Toplevel(dlg)
            cdlg.title("New Consent-Based Isolated Profile")
            cdlg.configure(bg=BG_PANEL)
            cdlg.transient(dlg)
            cdlg.grab_set()
            pid_v = tk.StringVar()
            disp_v = tk.StringVar()
            targ_v = tk.StringVar()
            consent_v = tk.BooleanVar(value=False)

            for lbl, var in [
                ("Profile ID (slug, e.g. friend_alex):", pid_v),
                ("Display Name:", disp_v),
                ("Chess.com / PGN Usernames (comma-sep):", targ_v),
            ]:
                tk.Label(cdlg, text=lbl, bg=BG_PANEL, fg=FG_TEXT, font=("Segoe UI", 9)).pack(anchor="w", padx=12, pady=(8, 2))
                tk.Entry(cdlg, textvariable=var, bg=BG_INPUT, fg=FG_TEXT, insertbackground=FG_TEXT, width=42).pack(padx=12)

            ttk.Checkbutton(
                cdlg,
                text="I confirm explicit permission/consent from this player to model their games.",
                variable=consent_v,
            ).pack(anchor="w", padx=12, pady=10)

            def submit() -> None:
                try:
                    targets = [t.strip() for t in targ_v.get().split(",") if t.strip()]
                    self.profile_manager.create_profile(
                        profile_id=pid_v.get(),
                        display_name=disp_v.get() or pid_v.get(),
                        targets=targets,
                        consent_granted=bool(consent_v.get()),
                    )
                    cdlg.destroy()
                    self._switch_active_profile(pid_v.get().strip().lower())
                    refresh_profile_list()
                    show_history_diff()
                except Exception as e:
                    messagebox.showerror("Consent / Profile Error", str(e), parent=cdlg)

            ttk.Button(cdlg, text="Create Isolated Profile", style="Green.TButton", command=submit).pack(pady=(0, 12))

        def do_ingest_pgn_for_active() -> None:
            pgn_file = filedialog.askopenfilename(
                parent=dlg,
                title=f"Import PGN into '{self.active_profile_id}'",
                filetypes=[("PGN Files", "*.pgn")],
            )
            if not pgn_file:
                return
            try:
                text = Path(pgn_file).read_text(encoding="utf-8", errors="ignore")
                if self.active_profile_id == "ptm":
                    pths = self._profile_paths()
                    with self.db_lock:
                        rep = self.db.ingest_pgn_with_report(text, source="historical")
                        self.db.save(pths["db"])
                        entries, style = self.db.export_files(pths["book"], pths["style"], include_local=bool(self.include_local_in_profile_var.get()))
                        record_profile_snapshot(style, pths["history"], reason="manual_pgn_import", book_entries=entries)
                    self._reload_engine_profile()
                    set_text(f"Ingested {rep.newly_added} new games ({rep.duplicates_skipped} dupes skipped) into 'ptm'.")
                else:
                    res = self.profile_manager.ingest_pgn_for_profile(self.active_profile_id, text, source="historical")
                    self.db = self._load_or_init_db()
                    self._reload_engine_profile()
                    set_text(f"Ingested +{res['report'].newly_added} games into isolated '{self.active_profile_id}' ({res['games_analyzed']} total).")
            except Exception as e:
                messagebox.showerror("PGN Import Error", str(e), parent=dlg)

        def do_backup() -> None:
            try:
                pths = self._profile_paths()
                if not pths["style"].exists() or not pths["book"].exists():
                    with self.db_lock:
                        self.db.export_files(pths["book"], pths["style"], include_local=bool(self.include_local_in_profile_var.get()))
                b_path = self.profile_manager.backup_profile(self.active_profile_id)
                set_text(f"Created isolated backup bundle for '{self.active_profile_id}':\n  {b_path}")
            except Exception as e:
                messagebox.showerror("Backup Error", str(e), parent=dlg)

        def do_export() -> None:
            out_file = filedialog.asksaveasfilename(
                parent=dlg,
                title="Export SHECC Profile Bundle",
                defaultextension=".json",
                filetypes=[("JSON Profile Bundle", "*.json")],
                initialfile=f"{self.profile_name}_profile_bundle.json",
            )
            if not out_file:
                return
            try:
                pths = self._profile_paths()
                if not pths["style"].exists() or not pths["book"].exists():
                    with self.db_lock:
                        self.db.export_files(pths["book"], pths["style"], include_local=bool(self.include_local_in_profile_var.get()))
                res = export_profile_bundle(pths["style"], pths["book"], Path(out_file), history_dir=pths["history"])
                set_text(
                    f"Exported validated bundle:\n  Path: {res['bundle_path']}\n"
                    f"  Player: {res['player_name']}\n  Games: {res['games_analyzed']:,}\n"
                    f"  Book Entries: {res['book_entries']:,}"
                )
            except Exception as e:
                messagebox.showerror("Export Error", str(e), parent=dlg)

        def do_import_shadow_promote() -> None:
            in_file = filedialog.askopenfilename(
                parent=dlg,
                title="Import & Shadow-Evaluate Candidate Bundle",
                filetypes=[("JSON Profile Bundle", "*.json")],
            )
            if not in_file:
                return
            try:
                bundle = parse_and_validate_bundle(Path(in_file))
                cur = self._active_style_dict()
                pths = self._profile_paths()
                shadow = shadow_evaluate_candidate(cur, bundle["style_profile"], block_on_high_drift=True)
                diff_txt = format_profile_diff(compare_profiles(cur, bundle["style_profile"]))
                summary = (
                    f"Shadow Gate: {shadow['reason']}\n"
                    f"Checks: {shadow['checks']}\n"
                    f"{shadow['drift']['summary']}\n\n{diff_txt}"
                )
                set_text(summary)
                book_txt = "\n".join(["# fen4\tuci_move\tcount", *bundle["opening_book_rows"]]) + "\n"
                if shadow["approved"]:
                    if messagebox.askyesno("Promote Approved Candidate?", summary + "\n\nPromote candidate and save rollback snapshot?", parent=dlg):
                        promote_candidate_profile(bundle["style_profile"], book_txt, pths["style"], pths["book"], pths["history"], shadow_result=shadow)
                        self._reload_engine_profile()
                        show_history_diff()
                else:
                    if messagebox.askyesno("Shadow Gate Blocked Promotion", summary + "\n\nPromotion was blocked by shadow checks. Force promote anyway (not recommended)?", parent=dlg):
                        promote_candidate_profile(bundle["style_profile"], book_txt, pths["style"], pths["book"], pths["history"], shadow_result=shadow, force=True)
                        self._reload_engine_profile()
                        show_history_diff()
            except Exception as e:
                messagebox.showerror("Import Error", str(e), parent=dlg)

        def do_rollback() -> None:
            pths = self._profile_paths()
            try:
                if messagebox.askyesno("Rollback Profile", f"Roll back '{self.active_profile_id}' to the previous pre-update snapshot?", parent=dlg):
                    rb = rollback_profile(pths["style"], pths["history"])
                    self._reload_engine_profile()
                    set_text(f"Rolled back '{self.active_profile_id}' to snapshot:\n  {rb['rolled_back_to']} (games={rb['games_analyzed']:,})")
            except Exception as e:
                messagebox.showerror("Rollback Error", str(e), parent=dlg)

        def do_delete_profile() -> None:
            pid = selected_pid.get().strip()
            if pid == "ptm":
                messagebox.showinfo("Protected Profile", "Primary owner profile 'ptm' cannot be deleted.", parent=dlg)
                return
            confirm = simpledialog.askstring("Confirm Deletion", f"Type '{pid}' to permanently delete this isolated profile:", parent=dlg)
            if not confirm:
                return
            try:
                self.profile_manager.delete_profile(pid, confirm)
                if self.active_profile_id == pid:
                    self._switch_active_profile("ptm")
                refresh_profile_list()
                set_text(f"Deleted isolated profile '{pid}'.")
            except Exception as e:
                messagebox.showerror("Delete Error", str(e), parent=dlg)

        ttk.Button(prof_bar, text="Switch", style="Green.TButton", command=do_switch_profile).pack(side=tk.LEFT, padx=3)
        ttk.Button(prof_bar, text="New Player (Consent)", command=do_create_profile).pack(side=tk.LEFT, padx=3)
        ttk.Button(prof_bar, text="Import PGN", command=do_ingest_pgn_for_active).pack(side=tk.LEFT, padx=3)
        ttk.Button(prof_bar, text="Delete Profile", command=do_delete_profile).pack(side=tk.RIGHT, padx=3)

        btn_row = tk.Frame(dlg, bg=BG_PANEL)
        btn_row.pack(fill=tk.X, padx=14, pady=(0, 12))
        ttk.Button(btn_row, text="History & Drift", command=show_history_diff).pack(side=tk.LEFT, padx=(0, 4))
        ttk.Button(btn_row, text="Backup Now", command=do_backup).pack(side=tk.LEFT, padx=4)
        ttk.Button(btn_row, text="Export Bundle", command=do_export).pack(side=tk.LEFT, padx=4)
        ttk.Button(btn_row, text="Import + Shadow Gate", style="Green.TButton", command=do_import_shadow_promote).pack(side=tk.LEFT, padx=4)
        ttk.Button(btn_row, text="Rollback", command=do_rollback).pack(side=tk.LEFT, padx=4)
        ttk.Button(btn_row, text="Close", command=dlg.destroy).pack(side=tk.RIGHT)
        refresh_profile_list()
        show_history_diff()


def main() -> None:
    root = tk.Tk()
    ChessCloneApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
