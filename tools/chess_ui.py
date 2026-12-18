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
import random
import shutil
import subprocess
import sys
import threading
import time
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

from chess_db import ChessProfileDB, four_field_fen  # noqa: E402
from feedback_calibrator import (  # noqa: E402
    apply_auto_calibration,
    default_feedback_state,
    estimate_human_think_seconds,
    evaluate_completed_match,
    get_calibrated_selector_params,
    load_feedback_state,
    record_user_feedback,
    save_feedback_state,
)
from memory_explain import HistoricalMemoryIndex, explain_move_decision, format_explanation_text  # noqa: E402
from mistake_trainer import evaluate_puzzle_attempt, load_puzzles, save_puzzles  # noqa: E402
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
USER_FEEDBACK_JSON = USER_DATA_DIR / "feedback_state.json"
USER_PUZZLES_JSON = USER_DATA_DIR / "mistake_puzzles.json"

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

BG_MAIN = "#090d14"
BG_PANEL = "#0f1520"
BG_CARD = "#151e2c"
BG_ELEVATED = "#1b2638"
BG_INPUT = "#0a0f18"
BORDER_SUBTLE = "#223044"
FG_TEXT = "#f8fafc"
FG_MUTED = "#94a3b8"
ACCENT = "#3b82f6"
ACCENT_HOVER = "#60a5fa"
ACCENT_BLUE = "#38bdf8"
ACCENT_AMBER = "#f59e0b"
ACCENT_GOOD = "#10b981"
ACCENT_DANGER = "#f43f5e"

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
        self.root.title("Shecc — Play, Analysis & Digital Chess Twin")
        self.root.configure(bg=BG_MAIN)
        self.root.resizable(True, True)
        self.root.minsize(820, 520)
        sw = max(900, self.root.winfo_screenwidth())
        sh = max(600, self.root.winfo_screenheight())
        win_w = min(1240, sw - 70)
        win_h = min(800, sh - 80)
        pos_x = max(12, (sw - win_w) // 2)
        pos_y = max(12, (sh - win_h) // 2)
        self.root.geometry(f"{win_w}x{win_h}+{pos_x}+{pos_y}")
        self._is_fullscreen = False
        self.root.bind("<F11>", self._toggle_fullscreen)
        self.root.bind("<Map>", self._on_window_restore)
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
        self.recent_rating = 0
        self.friend_share_pct = 0.0
        self.games_count = self.db.games_analyzed
        self.local_games_count = self.db.local_games_analyzed
        self.book_positions = len(self.db.book_counts)
        self.aggression = 1.0
        self.include_local_in_profile_var = tk.BooleanVar(value=False)
        self.feedback_state = load_feedback_state(self._feedback_path())
        self.puzzles: list[dict] = self._load_or_init_puzzles()
        self.puzzle_idx = 0
        self.puzzle_solved_current = False
        self.bot_rng = random.Random()
        self._refresh_profile_metadata()

        # Game / History state
        self.initial_board = chess.Board()
        self.moves: list[chess.Move] = []
        self.view_index = 0
        self.board = chess.Board()
        self.current_game_saved = False
        self.current_game_calibrated = False

        # Modes & UI vars (1v1 removed; unified Play & Lab + Profile/Stats/Settings)
        self.active_screen = "home"  # "home" or "game"
        self.active_hub_tab = "play"  # "play" or "manage"
        self.mode_var = tk.StringVar(value="bot")  # "bot" or "analysis"
        self.theme_var = tk.StringVar(value="Midnight")
        self.human_color_var = tk.StringVar(value="white")
        self.bot_style_var = tk.BooleanVar(value=True)
        self.bot_play_mode_var = tk.StringVar(value="clone")  # "clone", "stronger_self", "engine"
        self.clone_strength_var = tk.IntVar(value=100)
        self.imitate_mistakes_var = tk.BooleanVar(value=True)
        self.human_pacing_var = tk.BooleanVar(value=True)
        self.lock_board_var = tk.BooleanVar(value=True)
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
    def _feedback_path(self) -> Path:
        if getattr(self, "active_profile_id", "ptm") == "ptm":
            return USER_FEEDBACK_JSON
        return self._profile_paths()["dir"] / "feedback_state.json"

    def _load_or_init_puzzles(self) -> list[dict]:
        pzs = load_puzzles(USER_PUZZLES_JSON)
        if pzs:
            return pzs
        bundled = BUNDLE_DIR / "data" / "mistake_puzzles.json"
        if bundled.exists():
            return load_puzzles(bundled)
        return []

    def _get_clone_fidelity_metrics(self) -> tuple[float, float] | None:
        rep_p = _resolve_data_file("reports/phase4_context.json")
        if not rep_p.exists():
            return None
        try:
            rep = json.loads(rep_p.read_text(encoding="utf-8"))
            sp = rep.get("splits", {}).get("chrono") or rep.get("splits", {}).get("random") or {}
            p3 = sp.get("phase3_modes", {}).get("modes", {}).get("clone_context", {}).get("imitation", {})
            if p3.get("top1_accuracy") is not None and p3.get("top3_accuracy") is not None:
                return round(float(p3["top1_accuracy"]) * 100.0, 1), round(float(p3["top3_accuracy"]) * 100.0, 1)
            ctx = sp.get("imitation_baselines", {}).get("context_policy", {}).get("overall", {})
            if ctx.get("top1_accuracy") is not None and ctx.get("top3_accuracy") is not None:
                return round(float(ctx["top1_accuracy"]) * 100.0, 1), round(float(ctx["top3_accuracy"]) * 100.0, 1)
        except Exception:
            pass
        return None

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
        self.feedback_state = load_feedback_state(self._feedback_path())
        self._reload_engine_profile()
        self._start_memory_index_loader()

    def _load_or_init_db(self) -> ChessProfileDB:
        pths = self._profile_paths()
        if pths["db"].exists():
            try:
                loaded = ChessProfileDB.load(pths["db"])
                if getattr(self, "active_profile_id", "ptm") == "ptm" and not loaded.lichess_accounts:
                    loaded.lichess_accounts = ["hptm9"]
                return loaded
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
        db.lichess_accounts = []
        db.player_weights = {t.lower(): 10 for t in t_list}
        return db

    def _refresh_profile_metadata(self) -> None:
        include_local = getattr(self, "include_local_in_profile_var", None)
        inc = bool(include_local.get()) if include_local is not None else False
        self.book_positions = len(self.db.book_counts) + (len(self.db.local_book_counts) if inc else 0)
        self.local_games_count = self.db.local_games_analyzed
        style_p = self._active_style_path()
        data = None
        if style_p.exists():
            try:
                data = json.loads(style_p.read_text(encoding="utf-8"))
            except Exception:
                data = None
        if not isinstance(data, dict):
            data = self.db.build_style_dict(include_local=inc)
        self.profile_name = data.get("player_name", self.db.player_name)
        self.profile_temp = float(data.get("temperature", 0.0))
        self.profile_rating = int(round(float(data.get("avg_rating", 0))))
        self.recent_rating = int(round(float(data.get("recent_rating", self.profile_rating))))
        self.friend_share_pct = float(data.get("friend_share_pct", 0.0))
        self.games_count = int(data.get("games_analyzed", self.db.games_analyzed))
        self.aggression = float(data.get("aggression", 1.0))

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

    # ---------------- Styles & 2-Tab Studio Hub ----------------
    def _configure_ttk_styles(self) -> None:
        style = ttk.Style()
        style.theme_use("clam")
        style.configure("TFrame", background=BG_MAIN)
        style.configure(
            "TButton", background="#202c3f", foreground=FG_TEXT,
            borderwidth=0, font=("Segoe UI", 9, "bold"), padding=(12, 8)
        )
        style.map("TButton", background=[("active", "#2c3d57")], foreground=[("disabled", "#64748b")])
        style.configure(
            "Green.TButton", background=ACCENT, foreground="#ffffff",
            borderwidth=0, font=("Segoe UI", 10, "bold"), padding=(14, 9)
        )
        style.map("Green.TButton", background=[("active", ACCENT_HOVER)])
        style.configure(
            "Cyan.TButton", background="#0284c7", foreground="#ffffff",
            borderwidth=0, font=("Segoe UI", 10, "bold"), padding=(14, 9)
        )
        style.map("Cyan.TButton", background=[("active", "#0ea5e9")])
        style.configure(
            "Amber.TButton", background="#b45309", foreground="#ffffff",
            borderwidth=0, font=("Segoe UI", 10, "bold"), padding=(14, 9)
        )
        style.map("Amber.TButton", background=[("active", "#d97706")])
        style.configure(
            "Rose.TButton", background="#be123c", foreground="#ffffff",
            borderwidth=0, font=("Segoe UI", 10, "bold"), padding=(14, 9)
        )
        style.map("Rose.TButton", background=[("active", "#e11d48")])
        style.configure(
            "Pill.TButton", background=BG_ELEVATED, foreground=FG_MUTED,
            borderwidth=0, font=("Segoe UI", 8, "bold"), padding=(8, 5)
        )
        style.map("Pill.TButton", background=[("active", "#27374f")], foreground=[("active", FG_TEXT)])
        style.configure(
            "PillActive.TButton", background="#1d4ed8", foreground="#ffffff",
            borderwidth=0, font=("Segoe UI", 8, "bold"), padding=(10, 5)
        )
        style.map("PillActive.TButton", background=[("active", "#2563eb")])
        style.configure(
            "Nav.TButton", background=BG_PANEL, foreground=FG_MUTED,
            borderwidth=0, font=("Segoe UI", 10, "bold"), padding=(16, 13), anchor="w"
        )
        style.map("Nav.TButton", background=[("active", "#182233")], foreground=[("active", FG_TEXT)])
        style.configure(
            "NavActive.TButton", background="#193356", foreground="#ffffff",
            borderwidth=0, font=("Segoe UI", 10, "bold"), padding=(16, 13), anchor="w"
        )
        style.map("NavActive.TButton", background=[("active", "#214370")])
        style.configure("TRadiobutton", background=BG_CARD, foreground=FG_TEXT, font=("Segoe UI", 9))
        style.map("TRadiobutton", background=[("active", BG_CARD)])
        style.configure("TCheckbutton", background=BG_CARD, foreground=FG_TEXT, font=("Segoe UI", 9))
        style.map("TCheckbutton", background=[("active", BG_CARD)])

    def _build_home_screen(self) -> None:
        self.home_frame = tk.Frame(self.root, bg=BG_MAIN)

        shell = tk.Frame(self.home_frame, bg=BG_MAIN)
        shell.pack(fill=tk.BOTH, expand=True)

        # Left Navigation Rail (Clean 2-Tab Studio Shell)
        nav_rail = tk.Frame(shell, bg=BG_PANEL, width=238, highlightthickness=1, highlightbackground=BORDER_SUBTLE)
        nav_rail.pack(side=tk.LEFT, fill=tk.Y)
        nav_rail.pack_propagate(False)

        brand = tk.Frame(nav_rail, bg=BG_PANEL, padx=18, pady=20)
        brand.pack(fill=tk.X)
        icon_p = BUNDLE_DIR / "assets" / "shecc_icon.png"
        hero_icon = None
        if icon_p.exists():
            try:
                hero_icon = ImageTk.PhotoImage(Image.open(icon_p).resize((44, 44), Image.Resampling.LANCZOS))
            except Exception:
                hero_icon = None
        if hero_icon is None:
            hero_icon = self.assets.get("N", 40)
        if hero_icon is not None:
            self._hero_icon = hero_icon
            tk.Label(brand, image=hero_icon, bg=BG_PANEL).pack(side=tk.LEFT, padx=(0, 12))
        b_col = tk.Frame(brand, bg=BG_PANEL)
        b_col.pack(side=tk.LEFT, fill=tk.X, expand=True)
        tk.Label(b_col, text="Shecc", bg=BG_PANEL, fg=FG_TEXT, font=("Segoe UI", 19, "bold"), anchor="w").pack(anchor="w")
        tk.Label(b_col, text="Digital Chess Twin", bg=BG_PANEL, fg=ACCENT_BLUE, font=("Segoe UI", 8, "bold"), anchor="w").pack(anchor="w")

        self.nav_profile_badge = tk.Label(
            nav_rail, text="", bg=BG_CARD, fg=FG_TEXT, font=("Segoe UI", 9, "bold"),
            anchor="w", padx=14, pady=10, highlightthickness=1, highlightbackground=BORDER_SUBTLE, justify=tk.LEFT
        )
        self.nav_profile_badge.pack(fill=tk.X, padx=14, pady=(0, 18))

        tk.Label(
            nav_rail, text="WORKSPACE", bg=BG_PANEL, fg="#64748b",
            font=("Segoe UI", 8, "bold"), anchor="w", padx=16
        ).pack(fill=tk.X, pady=(0, 6))

        self.nav_buttons: dict[str, ttk.Button] = {}
        for tab_id, label in [
            ("play", "▶   Play & Lab"),
            ("manage", "⚙   Profile, Stats & Settings"),
        ]:
            btn = ttk.Button(nav_rail, text=label, style="Nav.TButton", command=lambda t=tab_id: self._select_hub_tab(t))
            btn.pack(fill=tk.X, padx=12, pady=4)
            self.nav_buttons[tab_id] = btn

        tk.Label(
            nav_rail,
            text="Recency-Weighted • <=10% Friend Cap\nLichess + Chess.com • Closed-Loop",
            bg=BG_PANEL, fg="#64748b", font=("Segoe UI", 8), anchor="w", justify=tk.LEFT, padx=16, pady=14
        ).pack(side=tk.BOTTOM, fill=tk.X)

        # Right Workspace Column (Top KPI Strip + 2-Tab Body + Sync Footer)
        workspace = tk.Frame(shell, bg=BG_MAIN)
        workspace.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=24, pady=18)

        self.home_stats_lbl = tk.Label(
            workspace, text="", bg=BG_PANEL, fg=FG_TEXT,
            font=("Segoe UI", 10, "bold"), anchor="w", padx=16, pady=11,
            highlightthickness=1, highlightbackground=BORDER_SUBTLE
        )
        self.home_stats_lbl.pack(fill=tk.X, pady=(0, 14))

        footer = tk.Frame(workspace, bg=BG_PANEL, padx=16, pady=10, highlightthickness=1, highlightbackground=BORDER_SUBTLE)
        footer.pack(side=tk.BOTTOM, fill=tk.X, pady=(14, 0))
        self.home_status_lbl = tk.Label(
            footer, text="Ready • Recent-me decay & feedback calibration active.",
            bg=BG_PANEL, fg=ACCENT_BLUE, font=("Segoe UI", 9, "bold"), anchor="w"
        )
        self.home_status_lbl.pack(side=tk.LEFT, fill=tk.X, expand=True)
        ttk.Button(
            footer, text="Sync Chess.com + Lichess", style="Green.TButton",
            command=self._sync_chesscom_clicked
        ).pack(side=tk.RIGHT)

        self.hub_body = tk.Frame(workspace, bg=BG_MAIN)
        self.hub_body.pack(fill=tk.BOTH, expand=True)

        self.hub_tabs: dict[str, tk.Frame] = {}
        self._build_tab_play()
        self._build_tab_manage()

        self._select_hub_tab("play")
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
        if tab_id == "manage":
            self._refresh_manage_tab()

    def _make_section_card(
        self, parent: tk.Widget, title: str, subtitle: str, accent: str = ACCENT, pad_y: int = 14
    ) -> tk.Frame:
        outer = tk.Frame(parent, bg=BG_CARD, highlightthickness=1, highlightbackground=BORDER_SUBTLE)
        tk.Frame(outer, bg=accent, height=3).pack(fill=tk.X, side=tk.TOP)
        card = tk.Frame(outer, bg=BG_CARD, padx=18, pady=pad_y)
        card.pack(fill=tk.BOTH, expand=True)
        hdr = tk.Frame(card, bg=BG_CARD)
        hdr.pack(fill=tk.X)
        tk.Label(hdr, text=title, bg=BG_CARD, fg=FG_TEXT, font=("Segoe UI", 12, "bold")).pack(side=tk.LEFT)
        make_info_badge(hdr, subtitle).pack(side=tk.RIGHT)
        tk.Label(
            card, text=subtitle, bg=BG_CARD, fg=FG_MUTED, font=("Segoe UI", 9),
            anchor="w", justify=tk.LEFT, wraplength=740
        ).pack(fill=tk.X, pady=(3, 10))
        outer._inner = card  # type: ignore[attr-defined]
        return outer

    def _build_tab_play(self) -> None:
        tab = tk.Frame(self.hub_body, bg=BG_MAIN)
        self.hub_tabs["play"] = tab

        # Top Studio Split: Left Interactive Visual Preview Board + Right Play Config
        hero_outer = self._make_section_card(
            tab,
            "Play vs Shecc Twin",
            "Live calibrated recent-me bot with depth-6 consolidation guardrails and natural think pacing.",
            accent=ACCENT, pad_y=12
        )
        hero_outer.pack(fill=tk.X, pady=(0, 12))
        hero = hero_outer._inner  # type: ignore[attr-defined]

        split = tk.Frame(hero, bg=BG_CARD)
        split.pack(fill=tk.X)
        split.columnconfigure(0, weight=0)
        split.columnconfigure(1, weight=1)

        # Visual Preview Column (Interactive 8x8 Mini-Board + Theme Swatches)
        vis_col = tk.Frame(split, bg=BG_ELEVATED, padx=10, pady=10, highlightthickness=1, highlightbackground=BORDER_SUBTLE)
        vis_col.grid(row=0, column=0, sticky="nsw", padx=(0, 12))
        self.preview_board_canvas = tk.Canvas(vis_col, width=192, height=192, bg=BG_INPUT, highlightthickness=1, highlightbackground=BORDER_SUBTLE)
        self.preview_board_canvas.pack()
        self.preview_swatch_row = tk.Frame(vis_col, bg=BG_ELEVATED)
        self.preview_swatch_row.pack(fill=tk.X, pady=(8, 0))
        self._build_theme_swatch_strip(self.preview_swatch_row, bg=BG_ELEVATED)

        # Setup Controls Column
        ctrl_col = tk.Frame(split, bg=BG_ELEVATED, padx=14, pady=12, highlightthickness=1, highlightbackground=BORDER_SUBTLE)
        ctrl_col.grid(row=0, column=1, sticky="nsew")

        r_side = tk.Frame(ctrl_col, bg=BG_ELEVATED)
        r_side.pack(fill=tk.X, pady=(0, 8))
        tk.Label(r_side, text="Side:", bg=BG_ELEVATED, fg=FG_MUTED, font=("Segoe UI", 9, "bold"), width=11, anchor="w").pack(side=tk.LEFT)
        ttk.Radiobutton(
            r_side, text="♔ White", variable=self.human_color_var, value="white",
            command=self._draw_preview_board
        ).pack(side=tk.LEFT, padx=(0, 10))
        ttk.Radiobutton(
            r_side, text="♚ Black", variable=self.human_color_var, value="black",
            command=self._draw_preview_board
        ).pack(side=tk.LEFT)
        make_info_badge(r_side, "Preview board flips automatically to show your starting view.", bg=BG_ELEVATED).pack(side=tk.RIGHT)

        r_persona = tk.Frame(ctrl_col, bg=BG_ELEVATED)
        r_persona.pack(fill=tk.X, pady=(0, 8))
        tk.Label(r_persona, text="Persona:", bg=BG_ELEVATED, fg=FG_MUTED, font=("Segoe UI", 9, "bold"), width=11, anchor="w").pack(side=tk.LEFT)
        ttk.Radiobutton(r_persona, text="🎭 Clone", variable=self.bot_play_mode_var, value="clone", command=self._on_bot_mode_selected).pack(side=tk.LEFT, padx=(0, 8))
        ttk.Radiobutton(r_persona, text="🛡 Coach", variable=self.bot_play_mode_var, value="stronger_self", command=self._on_bot_mode_selected).pack(side=tk.LEFT, padx=(0, 8))
        ttk.Radiobutton(r_persona, text="⚙ Engine", variable=self.bot_play_mode_var, value="engine", command=self._on_bot_mode_selected).pack(side=tk.LEFT)

        r_str = tk.Frame(ctrl_col, bg=BG_ELEVATED)
        r_str.pack(fill=tk.X, pady=(0, 6))
        tk.Label(r_str, text="DNA Weight:", bg=BG_ELEVATED, fg=FG_MUTED, font=("Segoe UI", 9, "bold"), width=11, anchor="w").pack(side=tk.LEFT)
        tk.Scale(
            r_str, from_=0, to=100, orient=tk.HORIZONTAL, variable=self.clone_strength_var,
            bg=BG_ELEVATED, fg=FG_TEXT, troughcolor=BG_INPUT, highlightthickness=0, length=200, showvalue=True
        ).pack(side=tk.LEFT, fill=tk.X, expand=True)

        t_grid = tk.Frame(ctrl_col, bg=BG_ELEVATED)
        t_grid.pack(fill=tk.X, pady=(2, 10))
        ttk.Checkbutton(
            t_grid, text="Recent Mistakes", variable=self.imitate_mistakes_var, command=self._apply_engine_style_options
        ).pack(side=tk.LEFT, padx=(0, 12))
        ttk.Checkbutton(t_grid, text="Human Pacing", variable=self.human_pacing_var).pack(side=tk.LEFT, padx=(0, 12))
        ttk.Checkbutton(t_grid, text="Lock Side", variable=self.lock_board_var).pack(side=tk.LEFT)

        ttk.Button(
            ctrl_col, text="▶   Play vs ptm Twin", style="Green.TButton",
            command=lambda: self.launch_mode("bot")
        ).pack(side=tk.BOTTOM, fill=tk.X)

        # Bottom Visual Lab Tiles (Analysis + Board Editor + Fix My Mistakes in same Tab 1)
        lab_row = tk.Frame(tab, bg=BG_MAIN)
        lab_row.pack(fill=tk.BOTH, expand=True)
        lab_row.columnconfigure(0, weight=1, uniform="labcol")
        lab_row.columnconfigure(1, weight=1, uniform="labcol")
        lab_row.columnconfigure(2, weight=1, uniform="labcol")
        lab_row.rowconfigure(0, weight=1)

        an_outer = self._make_section_card(
            lab_row,
            "Analysis & Memory",
            "Live eval bar, best arrows & position history.",
            accent=ACCENT_BLUE, pad_y=12
        )
        an_outer.grid(row=0, column=0, sticky="nsew", padx=(0, 6))
        an = an_outer._inner  # type: ignore[attr-defined]
        an_top = tk.Frame(an, bg=BG_CARD)
        an_top.pack(fill=tk.X, pady=(0, 8))
        an_ico = tk.Canvas(an_top, width=54, height=46, bg=BG_INPUT, highlightthickness=1, highlightbackground=BORDER_SUBTLE)
        an_ico.pack(side=tk.LEFT, padx=(0, 12))
        self._draw_lab_icon(an_ico, "analysis")
        an_toggles = tk.Frame(an_top, bg=BG_CARD)
        an_toggles.pack(side=tk.LEFT, fill=tk.X, expand=True)
        ttk.Checkbutton(an_toggles, text="All Cell Labels (a1–h8)", variable=self.show_all_coords_var).pack(anchor="w")
        ttk.Checkbutton(an_toggles, text="Arrows & Right-Drag", variable=self.show_arrows_var).pack(anchor="w")
        ttk.Button(
            an, text="Open Analysis Board  →", style="Cyan.TButton",
            command=lambda: self.launch_mode("analysis")
        ).pack(side=tk.BOTTOM, fill=tk.X)

        ed_outer = self._make_section_card(
            lab_row,
            "Board Editor Studio",
            "Custom endgames, FEN loader & test vs ptm.",
            accent=ACCENT_AMBER, pad_y=12
        )
        ed_outer.grid(row=0, column=1, sticky="nsew", padx=6)
        ed = ed_outer._inner  # type: ignore[attr-defined]
        ed_top = tk.Frame(ed, bg=BG_CARD)
        ed_top.pack(fill=tk.X, pady=(0, 8))
        ed_ico = tk.Canvas(ed_top, width=54, height=46, bg=BG_INPUT, highlightthickness=1, highlightbackground=BORDER_SUBTLE)
        ed_ico.pack(side=tk.LEFT, padx=(0, 12))
        self._draw_lab_icon(ed_ico, "editor")
        tk.Label(
            ed_top, text="Click to place/remove pieces\nSet turn, castling & launch vs Bot",
            bg=BG_CARD, fg=FG_MUTED, font=("Segoe UI", 9), anchor="w", justify=tk.LEFT
        ).pack(side=tk.LEFT, fill=tk.X, expand=True)
        ttk.Button(
            ed, text="Open Board Editor  →", style="Amber.TButton",
            command=lambda: self.launch_mode("editor")
        ).pack(side=tk.BOTTOM, fill=tk.X)

        pz_outer = self._make_section_card(
            lab_row,
            "Fix My Mistakes",
            "Drill your real blunders.",
            accent=ACCENT_DANGER, pad_y=12
        )
        pz_outer.grid(row=0, column=2, sticky="nsew", padx=(6, 0))
        pz = pz_outer._inner  # type: ignore[attr-defined]
        pz_top = tk.Frame(pz, bg=BG_CARD)
        pz_top.pack(fill=tk.X, pady=(0, 8))
        pz_ico = tk.Canvas(pz_top, width=54, height=46, bg=BG_INPUT, highlightthickness=1, highlightbackground=BORDER_SUBTLE)
        pz_ico.pack(side=tk.LEFT, padx=(0, 12))
        self._draw_lab_icon(pz_ico, "puzzle")
        self.puzzle_summary_lbl = tk.Label(
            pz_top, text="", bg=BG_CARD, fg=FG_MUTED, font=("Segoe UI", 9, "bold"), anchor="w", justify=tk.LEFT
        )
        self.puzzle_summary_lbl.pack(side=tk.LEFT, fill=tk.X, expand=True)
        ttk.Button(
            pz, text="Train Mistakes  →", style="Rose.TButton",
            command=lambda: self.launch_mode("puzzle")
        ).pack(side=tk.BOTTOM, fill=tk.X)

        self.root.after(80, self._draw_preview_board)

    def _build_theme_swatch_strip(self, parent: tk.Widget, bg: str) -> None:
        self._swatch_canvases: list[tuple[str, tk.Canvas]] = getattr(self, "_swatch_canvases", [])
        for name, pal in BOARD_THEMES.items():
            wrap = tk.Frame(parent, bg=bg)
            wrap.pack(side=tk.LEFT, expand=True, padx=2)
            c = tk.Canvas(wrap, width=36, height=36, bg=bg, highlightthickness=2, highlightbackground=BORDER_SUBTLE, cursor="hand2")
            c.pack()
            c.create_rectangle(2, 2, 18, 18, fill=pal["light"], outline="")
            c.create_rectangle(18, 2, 34, 18, fill=pal["dark"], outline="")
            c.create_rectangle(2, 18, 18, 34, fill=pal["dark"], outline="")
            c.create_rectangle(18, 18, 34, 34, fill=pal["light"], outline="")
            c.bind("<Button-1>", lambda _e, tn=name: self._select_theme_swatch(tn))
            Tooltip(c, name)
            self._swatch_canvases.append((name, c))
        self._update_swatch_highlights()

    def _select_theme_swatch(self, theme_name: str) -> None:
        self.theme_var.set(theme_name)
        self._update_swatch_highlights()
        self._draw_preview_board()
        if self.active_screen == "game":
            self._redraw_board()

    def _update_swatch_highlights(self) -> None:
        cur = self.theme_var.get()
        for tname, c in getattr(self, "_swatch_canvases", []):
            try:
                c.configure(highlightbackground=ACCENT_BLUE if tname == cur else BORDER_SUBTLE)
            except Exception:
                pass

    def _draw_lab_icon(self, cv: tk.Canvas, kind: str) -> None:
        cv.delete("all")
        if kind == "analysis":
            bars = [(10, 28, 18, 40, ACCENT), (22, 18, 30, 40, ACCENT_BLUE), (34, 8, 42, 40, ACCENT_GOOD)]
            for x0, y0, x1, y1, col in bars:
                cv.create_rectangle(x0, y0, x1, y1, fill=col, outline="")
        elif kind == "puzzle":
            cv.create_oval(10, 6, 44, 40, outline=ACCENT_DANGER, width=2.5)
            cv.create_oval(18, 14, 36, 32, outline=ACCENT_AMBER, width=2)
            cv.create_oval(24, 20, 30, 26, fill=ACCENT_GOOD, outline="")
        else:
            cols = [(6, 6, "#f0d9b5"), (27, 6, "#9c6b49"), (6, 23, "#9c6b49"), (27, 23, "#f0d9b5")]
            for x, y, fill_c in cols:
                cv.create_rectangle(x, y, x + 19, y + 17, fill=fill_c, outline="")
            cv.create_oval(20, 15, 34, 29, fill=ACCENT_AMBER, outline="#ffffff", width=1.5)

    def _draw_preview_board(self) -> None:
        if not hasattr(self, "preview_board_canvas"):
            return
        try:
            if self.root.state() == "iconic":
                return
        except Exception:
            pass
        cv = self.preview_board_canvas
        cv.delete("all")
        theme = BOARD_THEMES.get(self.theme_var.get(), BOARD_THEMES["Midnight"])
        sq = 24
        flipped = (self.human_color_var.get() == "black")
        b = chess.Board()
        self._preview_icons: list[ImageTk.PhotoImage] = []
        for s in chess.SQUARES:
            f = chess.square_file(s)
            r = chess.square_rank(s)
            col = (7 - f) if flipped else f
            row = r if flipped else (7 - r)
            x0, y0 = col * sq, row * sq
            bg = theme["light"] if (f + r) % 2 == 1 else theme["dark"]
            cv.create_rectangle(x0, y0, x0 + sq, y0 + sq, fill=bg, outline="")
            p = b.piece_at(s)
            if p:
                ico = self.assets.get(p.symbol(), int(sq * 0.85))
                if ico is not None:
                    self._preview_icons.append(ico)
                    cv.create_image(x0 + sq / 2, y0 + sq / 2, image=ico)

    def _build_tab_manage(self) -> None:
        tab = tk.Frame(self.hub_body, bg=BG_MAIN)
        self.hub_tabs["manage"] = tab

        canvas = tk.Canvas(tab, bg=BG_MAIN, highlightthickness=0)
        vbar = ttk.Scrollbar(tab, orient=tk.VERTICAL, command=canvas.yview)
        canvas.configure(yscrollcommand=vbar.set)
        vbar.pack(side=tk.RIGHT, fill=tk.Y)
        canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        inner = tk.Frame(canvas, bg=BG_MAIN)
        win_id = canvas.create_window((0, 0), window=inner, anchor="nw")
        inner.bind("<Configure>", lambda _e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.bind("<Configure>", lambda e: canvas.itemconfigure(win_id, width=e.width))
        canvas.bind_all(
            "<MouseWheel>",
            lambda e: canvas.yview_scroll(int(-1 * (e.delta / 120)), "units")
            if getattr(self, "active_hub_tab", "") == "manage" and self.active_screen == "home"
            else None,
            add="+",
        )

        # 1. KPI Visual Tiles
        kpi_row = tk.Frame(inner, bg=BG_MAIN)
        kpi_row.pack(fill=tk.X, pady=(0, 12))
        self.kpi_labels: dict[str, tk.Label] = {}
        kpi_specs = [
            ("rating", "RECENT RATING", ACCENT),
            ("games", "GAMES TRAINED", ACCENT_BLUE),
            ("friend", "FRIEND CAP (<=10%)", ACCENT_GOOD),
            ("cal", "TWIN GUARDRAILS", ACCENT_AMBER),
        ]
        for idx, (kid, ktitle, kacc) in enumerate(kpi_specs):
            kpi_row.columnconfigure(idx, weight=1, uniform="kpicol")
            tile = tk.Frame(kpi_row, bg=BG_CARD, highlightthickness=1, highlightbackground=BORDER_SUBTLE)
            tile.grid(row=0, column=idx, sticky="nsew", padx=(0 if idx == 0 else 5, 0 if idx == 3 else 5))
            tk.Frame(tile, bg=kacc, height=3).pack(fill=tk.X)
            tk.Label(tile, text=ktitle, bg=BG_CARD, fg="#64748b", font=("Segoe UI", 8, "bold"), anchor="w", padx=12).pack(fill=tk.X, pady=(8, 2))
            val_lbl = tk.Label(tile, text="--", bg=BG_CARD, fg=FG_TEXT, font=("Segoe UI", 11, "bold"), anchor="w", justify=tk.LEFT, padx=12)
            val_lbl.pack(fill=tk.X, pady=(0, 10))
            self.kpi_labels[kid] = val_lbl

        # 2. Visual Data Source Mix + Sync Bar
        sync_outer = self._make_section_card(
            inner,
            "Training Data Mix & Multi-Platform Sync",
            "Live Chess.com + Lichess (hptm9) sync. 150-day half-life prioritizes recent you while capping wemetbychance_hi <= 10%.",
            accent=ACCENT_BLUE, pad_y=12
        )
        sync_outer.pack(fill=tk.X, pady=(0, 12))
        c_sync = sync_outer._inner  # type: ignore[attr-defined]
        self.source_mix_canvas = tk.Canvas(c_sync, height=44, bg=BG_INPUT, highlightthickness=1, highlightbackground=BORDER_SUBTLE)
        self.source_mix_canvas.pack(fill=tk.X, pady=(0, 8))
        self.source_mix_canvas.bind("<Configure>", lambda _e: self._draw_source_mix_bar())

        self.home_accounts_lbl = tk.Label(c_sync, text="", bg=BG_CARD, fg=FG_MUTED, font=("Segoe UI", 9), anchor="w", justify=tk.LEFT, wraplength=740)
        self.home_accounts_lbl.pack(fill=tk.X, pady=(0, 4))
        ttk.Checkbutton(
            c_sync, text="Include Local Shecc Games in Clone Profile",
            variable=self.include_local_in_profile_var, command=self._on_toggle_include_local
        ).pack(anchor="w", pady=2)
        s_btns = tk.Frame(c_sync, bg=BG_CARD)
        s_btns.pack(fill=tk.X, pady=(8, 0))
        ttk.Button(s_btns, text="Sync All (Chess.com + Lichess)", style="Green.TButton", command=self._sync_chesscom_clicked).pack(side=tk.LEFT, padx=(0, 8))
        ttk.Button(s_btns, text="Edit Accounts", command=self._edit_sync_accounts).pack(side=tk.LEFT, padx=(0, 8))
        ttk.Button(s_btns, text="Rebuild Recency Weights", command=self._rebuild_weights_clicked).pack(side=tk.LEFT)

        # 3. Visual Player DNA Meters (Canvas Gauges instead of raw monospace text wall)
        dna_outer = self._make_section_card(
            inner,
            "Player DNA Visual Signature",
            "Sample-weighted behavioral bars computed from your historical + recent games.",
            accent=ACCENT_GOOD, pad_y=12
        )
        dna_outer.pack(fill=tk.X, pady=(0, 12))
        c_dna = dna_outer._inner  # type: ignore[attr-defined]
        self.dna_canvas = tk.Canvas(c_dna, height=196, bg=BG_INPUT, highlightthickness=1, highlightbackground=BORDER_SUBTLE)
        self.dna_canvas.pack(fill=tk.X)
        self.dna_canvas.bind("<Configure>", lambda _e: self._draw_dna_meters())

        # 4. Visual Feedback & ACPL Calibration Sparkline Card
        fb_outer = self._make_section_card(
            inner,
            "Closed-Loop ACPL & Error Calibration",
            "Bot match ACPL bars vs your Target ACPL dashed baseline. Use buttons below to steer realism.",
            accent=ACCENT_AMBER, pad_y=12
        )
        fb_outer.pack(fill=tk.X, pady=(0, 12))
        c_fb = fb_outer._inner  # type: ignore[attr-defined]
        self.acpl_chart_canvas = tk.Canvas(c_fb, height=120, bg=BG_INPUT, highlightthickness=1, highlightbackground=BORDER_SUBTLE)
        self.acpl_chart_canvas.pack(fill=tk.X, pady=(0, 8))
        self.acpl_chart_canvas.bind("<Configure>", lambda _e: self._draw_acpl_chart())

        fb_btns = tk.Frame(c_fb, bg=BG_CARD)
        fb_btns.pack(fill=tk.X)
        for tag, lbl in [
            ("played_like_me", "👍 Like Me"),
            ("too_strong", "⚡ Too Strong"),
            ("too_weak", "🐢 Too Weak"),
            ("unrealistic_blunder", "⚠ Blunder"),
        ]:
            ttk.Button(fb_btns, text=lbl, command=lambda t=tag: self._submit_feedback(t)).pack(side=tk.LEFT, padx=(0, 6))
        ttk.Button(fb_btns, text="Reset", command=self._reset_feedback_calibration).pack(side=tk.RIGHT)

        # 5. Appearance & Profile Switcher Card
        prof_outer = self._make_section_card(
            inner,
            "Visual Appearance & Profiles",
            "Pick board theme swatches, overlay toggles, or switch isolated profiles.",
            accent=ACCENT, pad_y=12
        )
        prof_outer.pack(fill=tk.X, pady=(0, 6))
        c_prof = prof_outer._inner  # type: ignore[attr-defined]

        split = tk.Frame(c_prof, bg=BG_CARD)
        split.pack(fill=tk.X)
        split.columnconfigure(0, weight=1, uniform="sp")
        split.columnconfigure(1, weight=1, uniform="sp")

        s_col = tk.Frame(split, bg=BG_ELEVATED, padx=12, pady=10, highlightthickness=1, highlightbackground=BORDER_SUBTLE)
        s_col.grid(row=0, column=0, sticky="nsew", padx=(0, 6))
        sw_row = tk.Frame(s_col, bg=BG_ELEVATED)
        sw_row.pack(fill=tk.X, pady=(0, 8))
        self._build_theme_swatch_strip(sw_row, bg=BG_ELEVATED)
        ttk.Checkbutton(s_col, text="All Cell Labels (a1–h8)", variable=self.show_all_coords_var).pack(anchor="w", pady=2)
        ttk.Checkbutton(s_col, text="Move & Custom Arrows", variable=self.show_arrows_var).pack(anchor="w", pady=2)
        ttk.Checkbutton(s_col, text="Live Engine Eval Bar", variable=self.live_eval_var).pack(anchor="w", pady=2)
        ttk.Checkbutton(s_col, text="Human Think Pacing", variable=self.human_pacing_var).pack(anchor="w", pady=2)

        p_col = tk.Frame(split, bg=BG_ELEVATED, padx=12, pady=10, highlightthickness=1, highlightbackground=BORDER_SUBTLE)
        p_col.grid(row=0, column=1, sticky="nsew", padx=(6, 0))
        pbar = tk.Frame(p_col, bg=BG_ELEVATED)
        pbar.pack(fill=tk.X, pady=(0, 8))
        tk.Label(pbar, text="Profile:", bg=BG_ELEVATED, fg=FG_MUTED, font=("Segoe UI", 9, "bold")).pack(side=tk.LEFT)
        self.tab_prof_var = tk.StringVar(value=self.active_profile_id)
        self.tab_prof_combo = ttk.Combobox(pbar, textvariable=self.tab_prof_var, state="readonly", width=14)
        self.tab_prof_combo.pack(side=tk.LEFT, padx=6)
        ttk.Button(pbar, text="Switch", style="Green.TButton", command=self._tab_switch_profile).pack(side=tk.LEFT, padx=2)
        ttk.Button(p_col, text="Open Lifecycle, Drift & Rollback Tools", command=self._open_profile_tools_dialog).pack(fill=tk.X, pady=(4, 0))

    def _draw_source_mix_bar(self) -> None:
        if not hasattr(self, "source_mix_canvas"):
            return
        cv = self.source_mix_canvas
        cv.delete("all")
        w = max(240, cv.winfo_width())
        style = self._active_style_dict()
        src = style.get("source_counts", {})
        cc = int(src.get("chesscom", 0))
        li = int(src.get("lichess", 0))
        loc = int(self.db.local_games_analyzed)
        tot = max(1, cc + li + loc)
        f_pct = float(style.get("friend_share_pct", self.friend_share_pct))

        pad = 10
        bar_w = max(100, w - 2 * pad)
        y0, y1 = 8, 22
        cc_w = int(bar_w * (cc / tot))
        li_w = max(6 if li > 0 else 0, int(bar_w * (li / tot)))
        loc_w = bar_w - cc_w - li_w
        if cc_w + li_w > bar_w:
            cc_w = max(0, bar_w - li_w)
            loc_w = 0

        cx = pad
        for seg_w, col in [(cc_w, ACCENT), (li_w, ACCENT_BLUE), (max(0, loc_w), ACCENT_AMBER)]:
            if seg_w > 0:
                cv.create_rectangle(cx, y0, cx + seg_w, y1, fill=col, outline="")
                cx += seg_w

        legends = [
            (ACCENT, f"Chess.com {cc:,}"),
            (ACCENT_BLUE, f"Lichess {li:,}"),
            (ACCENT_AMBER, f"Local {loc:,}"),
            (ACCENT_GOOD, f"Friend Cap {f_pct:.1f}% (<=10%)"),
        ]
        lx = pad
        for lcol, ltxt in legends:
            cv.create_oval(lx, 29, lx + 8, 37, fill=lcol, outline="")
            cv.create_text(lx + 12, 33, text=ltxt, anchor="w", fill=FG_TEXT, font=("Segoe UI", 8, "bold"))
            lx += len(ltxt) * 6 + 26

    def _draw_dna_meters(self) -> None:
        if not hasattr(self, "dna_canvas"):
            return
        cv = self.dna_canvas
        cv.delete("all")
        w = max(320, cv.winfo_width())
        style = self._active_style_dict()
        stats = style.get("stats", {})
        tc = style.get("traits_confidence", {})

        agg = float(style.get("aggression", 1.0))
        cas = float(stats.get("castle_rate", 0.5) or 0.5)
        qtr = float(stats.get("q_trade_rate", 0.5) or 0.5)
        cap = float(stats.get("capture_rate", 0.2) or 0.2)
        chk = float(stats.get("check_rate", 0.08) or 0.08)
        bs_diff = 0.5 + (float(style.get("bishop_bias", 1.0)) - float(style.get("knight_bias", 1.0))) * 3.0

        bars = [
            ("Aggression Index", f"{agg:.2f}x", (agg - 0.7) / 0.8, ACCENT, tc.get("aggression", {})),
            ("Castling Rate", f"{cas*100:.0f}%", cas, ACCENT_GOOD, tc.get("castling_bonus", {})),
            ("Queen Trade Rate", f"{qtr*100:.0f}%", qtr, ACCENT_AMBER, tc.get("trade_bias", {})),
            ("Captures / Move", f"{cap*100:.1f}%", cap / 0.40, ACCENT_BLUE, tc.get("aggression", {})),
            ("Checks / Move", f"{chk*100:.1f}%", chk / 0.20, "#a855f7", tc.get("aggression", {})),
            ("Bishop vs Knight", f"{style.get('bishop_bias',1.0):.2f}/{style.get('knight_bias',1.0):.2f}", bs_diff, "#ec4899", tc.get("minor_piece_bias", {})),
        ]

        row_h = 30
        bar_x0 = 155
        bar_x1 = max(bar_x0 + 80, w - 125)
        for i, (label, val_txt, ratio, col, cinfo) in enumerate(bars):
            y_mid = 18 + i * row_h
            pct = max(0.04, min(1.0, float(ratio)))
            cv.create_text(14, y_mid, text=label, anchor="w", fill=FG_MUTED, font=("Segoe UI", 9, "bold"))
            cv.create_rectangle(bar_x0, y_mid - 6, bar_x1, y_mid + 6, fill="#1b2638", outline="")
            fill_x = bar_x0 + (bar_x1 - bar_x0) * pct
            cv.create_rectangle(bar_x0, y_mid - 6, fill_x, y_mid + 6, fill=col, outline="")
            cv.create_text(bar_x1 + 10, y_mid, text=val_txt, anchor="w", fill=FG_TEXT, font=("Segoe UI", 9, "bold"))

            clevel = cinfo.get("confidence_level", "high") if isinstance(cinfo, dict) else "high"
            ccol = ACCENT_GOOD if clevel == "high" else (ACCENT_AMBER if clevel == "medium" else "#64748b")
            cv.create_oval(w - 24, y_mid - 4, w - 16, y_mid + 4, fill=ccol, outline="")

    def _draw_acpl_chart(self) -> None:
        if not hasattr(self, "acpl_chart_canvas"):
            return
        cv = self.acpl_chart_canvas
        cv.delete("all")
        w = max(280, cv.winfo_width())
        h = 120
        style = self._active_style_dict()
        cal = get_calibrated_selector_params(style, self.feedback_state)
        target_acpl = float(cal["target_acpl"])
        fb = self.feedback_state
        matches = [m for m in fb.get("match_history", []) if m.get("bot_acpl") is not None][-10:]

        # Header pills inside canvas
        cv.create_text(
            12, 14, anchor="w", fill=FG_TEXT, font=("Segoe UI", 9, "bold"),
            text=f"Evaluated Matches: {fb.get('total_games_evaluated', 0)}   •   Tau Offset: {fb.get('temp_offset_cp', 0.0):+.1f} cp   •   Guardrail: {cal['guardrail_cp']:.0f} cp"
        )
        max_y = max(140.0, target_acpl * 1.4, *(float(m["bot_acpl"]) for m in matches)) if matches else 140.0
        base_y = h - 16
        chart_h = h - 42

        # Dashed Target ACPL baseline
        tgt_y = base_y - (target_acpl / max_y) * chart_h
        cv.create_line(12, tgt_y, w - 12, tgt_y, fill=ACCENT_BLUE, dash=(4, 3), width=1.5)
        cv.create_text(w - 14, tgt_y - 8, anchor="e", fill=ACCENT_BLUE, font=("Segoe UI", 8, "bold"), text=f"Target {target_acpl:.0f} ACPL")

        if not matches:
            cv.create_text(
                w / 2, h / 2 + 10, fill=FG_MUTED, font=("Segoe UI", 9),
                text="Play 1+ bot matches (12+ plies) to populate ACPL & mistake bars automatically."
            )
            return

        bar_w = max(16, min(42, (w - 40) // max(1, len(matches)) - 8))
        bx = 16
        for m in matches:
            acpl = float(m.get("bot_acpl", 0.0))
            bl = int(m.get("blunders", 0))
            bh = max(4, (acpl / max_y) * chart_h)
            col = ACCENT_DANGER if bl >= 2 else (ACCENT_AMBER if abs(acpl - target_acpl) > 30 else ACCENT_GOOD)
            cv.create_rectangle(bx, base_y - bh, bx + bar_w, base_y, fill=col, outline="")
            cv.create_text(bx + bar_w / 2, base_y + 8, text=f"{acpl:.0f}", fill=FG_MUTED, font=("Segoe UI", 7, "bold"))
            bx += bar_w + 8

    def _refresh_manage_tab(self) -> None:
        if not hasattr(self, "kpi_labels"):
            return
        style = self._active_style_dict()
        cal = get_calibrated_selector_params(style, self.feedback_state)
        src_counts = style.get("source_counts", {})
        cc_cnt = src_counts.get("chesscom", 0)
        li_cnt = src_counts.get("lichess", 0)

        self.kpi_labels["rating"].config(
            text=f"~{int(round(float(style.get('recent_rating', self.recent_rating))))} Elo\nTarget ACPL {cal['target_acpl']}"
        )
        self.kpi_labels["games"].config(
            text=f"{self.db.games_analyzed:,} Hist • {self.db.local_games_analyzed} Local\nCC {cc_cnt:,} + Lichess {li_cnt:,}"
        )
        f_pct = float(style.get("friend_share_pct", self.friend_share_pct))
        self.kpi_labels["friend"].config(
            text=f"{f_pct:.1f}% power\nCap <= {style.get('friend_max_share_pct', 10.0):.0f}%"
        )
        fid = self._get_clone_fidelity_metrics()
        fid_s = f"Fidelity Top1 {fid[0]:.0f}% / Top3 {fid[1]:.0f}%" if fid else f"Depth {cal['depth']} • PV {cal['multipv']}"
        self.kpi_labels["cal"].config(
            text=f"Guard {cal['guardrail_cp']:.0f} cp\n{fid_s}"
        )

        self._draw_source_mix_bar()
        self._draw_dna_meters()
        self._draw_acpl_chart()
        self._refresh_profile_tab()

    def _refresh_profile_tab(self) -> None:
        if not hasattr(self, "tab_prof_combo"):
            return
        profs = self.profile_manager.list_profiles()
        self.tab_prof_combo["values"] = [p["profile_id"] for p in profs]
        self.tab_prof_var.set(self.active_profile_id)

    def _tab_switch_profile(self) -> None:
        pid = self.tab_prof_var.get().strip()
        if not pid:
            return
        try:
            self._switch_active_profile(pid)
            self._refresh_manage_tab()
        except Exception as e:
            messagebox.showerror("Switch Profile Error", str(e), parent=self.root)

    def _update_home_stats(self) -> None:
        style = self._active_style_dict()
        cal = get_calibrated_selector_params(style, getattr(self, "feedback_state", default_feedback_state()))
        if hasattr(self, "nav_profile_badge"):
            self.nav_profile_badge.config(
                text=f"Twin: {self.profile_name} (~{self.recent_rating} Elo)\n{self.games_count:,}g • Friend {self.friend_share_pct:.1f}%"
            )
        if hasattr(self, "home_stats_lbl"):
            self.home_stats_lbl.config(
                text=(
                    f"Twin: {self.profile_name}   •   Recent Elo: ~{self.recent_rating}   •   "
                    f"DB: {self.db.games_analyzed:,} Hist / {self.db.local_games_analyzed} Local   •   "
                    f"Friend: {self.friend_share_pct:.1f}% (<=10%)   •   Guardrail: {cal['guardrail_cp']:.0f} cp"
                )
            )
        if hasattr(self, "home_accounts_lbl"):
            li = ", ".join(getattr(self.db, "lichess_accounts", ["hptm9"])) or "none"
            cc = ", ".join(self.db.sync_accounts) or "none"
            self.home_accounts_lbl.config(text=f"Chess.com: {cc}   |   Lichess: {li}")
        if hasattr(self, "header_label"):
            self.header_label.config(text=f"{self.profile_name} (~{self.recent_rating} Elo)")
        if hasattr(self, "puzzle_summary_lbl"):
            solved_n = sum(1 for p in self.puzzles if p.get("solved"))
            self.puzzle_summary_lbl.config(
                text=f"{len(self.puzzles)} real blunders\n{solved_n} solved"
            )
        self._update_swatch_highlights()
        if getattr(self, "active_hub_tab", "") == "manage":
            self._refresh_manage_tab()
        else:
            self._draw_preview_board()

    def _build_game_screen(self) -> None:
        self.game_frame = tk.Frame(self.root, bg=BG_MAIN)

        # Top Navigation & Inline Mode Switcher Bar
        topbar = tk.Frame(self.game_frame, bg=BG_PANEL, padx=16, pady=9, highlightthickness=1, highlightbackground=BORDER_SUBTLE)
        topbar.pack(fill=tk.X)
        ttk.Button(topbar, text="← Studio Hub", command=self.show_home).pack(side=tk.LEFT)

        mode_seg = tk.Frame(topbar, bg=BG_PANEL)
        mode_seg.pack(side=tk.LEFT, padx=16)
        self.game_mode_pills: dict[str, ttk.Button] = {}
        for mkey, mlbl in [
            ("bot", "vs ptm Twin"),
            ("analysis", "Analysis"),
            ("editor", "Board Editor"),
            ("puzzle", "🎯 Fix Mistakes"),
        ]:
            b = ttk.Button(mode_seg, text=mlbl, style="Pill.TButton", command=lambda mk=mkey: self._switch_game_mode_pill(mk))
            b.pack(side=tk.LEFT, padx=2)
            self.game_mode_pills[mkey] = b

        self.mode_title_lbl = tk.Label(
            topbar, text="Play vs Twin", bg=BG_PANEL, fg=FG_TEXT, font=("Segoe UI", 11, "bold")
        )
        self.mode_title_lbl.pack(side=tk.LEFT, padx=(10, 6))

        self.header_label = tk.Label(
            topbar, text=f"{self.profile_name} (~{self.recent_rating} Elo)",
            bg=BG_PANEL, fg=ACCENT_BLUE, font=("Segoe UI", 9, "bold")
        )
        self.header_label.pack(side=tk.LEFT, padx=6)

        ttk.OptionMenu(
            topbar, self.theme_var, self.theme_var.get(), *BOARD_THEMES.keys(),
            command=lambda _: self._select_theme_swatch(self.theme_var.get())
        ).pack(side=tk.RIGHT)
        tk.Label(topbar, text="Board Theme:", bg=BG_PANEL, fg=FG_MUTED, font=("Segoe UI", 9)).pack(side=tk.RIGHT, padx=(0, 6))

        # Main Body
        main = tk.Frame(self.game_frame, bg=BG_MAIN)
        main.pack(fill=tk.BOTH, expand=True, padx=16, pady=12)

        # Left: Live Eval Bar
        eval_col = tk.Frame(main, bg=BG_MAIN, width=40)
        eval_col.pack(side=tk.LEFT, fill=tk.Y, padx=(0, 12), pady=36)
        self.eval_label = tk.Label(eval_col, text="0.0", bg=BG_MAIN, fg=FG_TEXT, font=("Segoe UI", 9, "bold"), width=5)
        self.eval_label.pack(side=tk.TOP, pady=(0, 4))
        self.eval_canvas = tk.Canvas(eval_col, width=24, bg="#1e293b", highlightthickness=1, highlightbackground=BORDER_SUBTLE)
        self.eval_canvas.pack(side=tk.TOP, fill=tk.Y, expand=True)

        # Center: Player Bars + Chessboard
        board_col = tk.Frame(main, bg=BG_MAIN)
        board_col.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        self.top_bar = tk.Frame(board_col, bg=BG_PANEL, padx=12, pady=7, highlightthickness=1, highlightbackground=BORDER_SUBTLE)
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

        self.bottom_bar = tk.Frame(board_col, bg=BG_PANEL, padx=12, pady=7, highlightthickness=1, highlightbackground=BORDER_SUBTLE)
        self.bottom_bar.pack(fill=tk.X, pady=(6, 0))
        self.bottom_dot = tk.Label(self.bottom_bar, text="●", bg=BG_PANEL, fg=ACCENT, font=("Segoe UI", 10))
        self.bottom_dot.pack(side=tk.LEFT, padx=(0, 6))
        self.bottom_name_lbl = tk.Label(self.bottom_bar, text="You", bg=BG_PANEL, fg=FG_TEXT, font=("Segoe UI", 10, "bold"))
        self.bottom_name_lbl.pack(side=tk.LEFT)
        self.bottom_cap_lbl = tk.Label(self.bottom_bar, text="", bg=BG_PANEL, fg="#cbd5e1", font=("Segoe UI Symbol", 11))
        self.bottom_cap_lbl.pack(side=tk.RIGHT)

        # Right Inspector Sidebar (Clean studio cards, zero clipping)
        panel = tk.Frame(main, bg=BG_PANEL, width=376, highlightthickness=1, highlightbackground=BORDER_SUBTLE)
        panel.pack(side=tk.RIGHT, fill=tk.Y, padx=(14, 0))
        panel.pack_propagate(False)

        # Card 1: Board & Mode Settings
        self.settings_card = tk.Frame(panel, bg=BG_CARD, padx=12, pady=10, highlightthickness=1, highlightbackground=BORDER_SUBTLE)
        self.settings_card.pack(fill=tk.X, padx=10, pady=(10, 8))

        r_lock = tk.Frame(self.settings_card, bg=BG_CARD)
        r_lock.pack(fill=tk.X, pady=2)
        ttk.Checkbutton(r_lock, text="Lock Side", variable=self.lock_board_var, command=self._on_lock_toggle).pack(side=tk.LEFT)
        make_info_badge(r_lock, "Locks board rotation to your side.").pack(side=tk.LEFT, padx=(2, 10))
        ttk.Checkbutton(r_lock, text="Cell Labels", variable=self.show_all_coords_var, command=self._redraw_board).pack(side=tk.LEFT)
        make_info_badge(r_lock, "Marks every square (a1–h8).").pack(side=tk.RIGHT)

        r_vis = tk.Frame(self.settings_card, bg=BG_CARD)
        r_vis.pack(fill=tk.X, pady=2)
        ttk.Checkbutton(r_vis, text="Arrows", variable=self.show_arrows_var, command=self._redraw_board).pack(side=tk.LEFT)
        make_info_badge(r_vis, "Last-move & best-move arrows (right-drag for custom arrows).").pack(side=tk.LEFT, padx=(2, 10))
        ttk.Checkbutton(r_vis, text="Live Eval", variable=self.live_eval_var, command=self._trigger_live_eval).pack(side=tk.LEFT)
        make_info_badge(r_vis, "Updates evaluation bar after every move.").pack(side=tk.RIGHT)

        # Context sub-row
        self.bot_opts = tk.Frame(self.settings_card, bg=BG_CARD)
        r_bm = tk.Frame(self.bot_opts, bg=BG_CARD)
        r_bm.pack(fill=tk.X, pady=(4, 0))
        ttk.Radiobutton(r_bm, text="Clone", variable=self.bot_play_mode_var, value="clone", command=self._on_bot_mode_selected).pack(side=tk.LEFT, padx=(0, 4))
        ttk.Radiobutton(r_bm, text="Stronger Self", variable=self.bot_play_mode_var, value="stronger_self", command=self._on_bot_mode_selected).pack(side=tk.LEFT, padx=4)
        ttk.Radiobutton(r_bm, text="Engine", variable=self.bot_play_mode_var, value="engine", command=self._on_bot_mode_selected).pack(side=tk.LEFT, padx=4)
        r_bm_err = tk.Frame(self.bot_opts, bg=BG_CARD)
        r_bm_err.pack(fill=tk.X, pady=(3, 0))
        ttk.Checkbutton(r_bm_err, text="Recent Mistakes", variable=self.imitate_mistakes_var, command=self._apply_engine_style_options).pack(side=tk.LEFT)
        ttk.Checkbutton(r_bm_err, text="Human Pacing", variable=self.human_pacing_var).pack(side=tk.LEFT, padx=(10, 0))

        self.analysis_opts = tk.Frame(self.settings_card, bg=BG_CARD)
        ttk.Button(self.analysis_opts, text="Open / Close Board Editor", style="Green.TButton", command=self._toggle_editor).pack(side=tk.LEFT, fill=tk.X, expand=True)

        # Card 2: Editor Drawer (shown only when editing)
        self.editor_frame = tk.Frame(panel, bg=BG_CARD, padx=10, pady=8, highlightthickness=1, highlightbackground=BORDER_SUBTLE)
        ed_hdr = tk.Frame(self.editor_frame, bg=BG_CARD)
        ed_hdr.pack(fill=tk.X, pady=(0, 4))
        tk.Label(ed_hdr, text="Board Editor", bg=BG_CARD, fg=ACCENT_AMBER, font=("Segoe UI", 9, "bold")).pack(side=tk.LEFT)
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
                        bg="#202c3f", selectcolor=ACCENT, relief=tk.FLAT, bd=1
                    )
                else:
                    rb = tk.Radiobutton(
                        palette_grid, text=code, variable=self.editor_piece_var, value=code,
                        indicatoron=False, width=3, bg="#202c3f", fg=FG_TEXT, selectcolor=ACCENT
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
        ttk.Button(ed_btns, text="Start", command=self._editor_start_pos).pack(side=tk.LEFT, expand=True, fill=tk.X, padx=(0, 3))
        ttk.Button(ed_btns, text="Clear", command=self._editor_clear_board).pack(side=tk.LEFT, expand=True, fill=tk.X, padx=3)
        ttk.Button(ed_btns, text="Analyze", style="Cyan.TButton", command=lambda: self._finish_editor("analysis")).pack(side=tk.LEFT, expand=True, fill=tk.X, padx=3)
        ttk.Button(ed_btns, text="Test vs Bot", style="Green.TButton", command=lambda: self._finish_editor("bot")).pack(side=tk.LEFT, expand=True, fill=tk.X, padx=(3, 0))

        # Card 3: Engine Eval Summary + Live Bot Rationale + Explainability Trigger
        eval_card = tk.Frame(panel, bg=BG_CARD, padx=12, pady=8, highlightthickness=1, highlightbackground=BORDER_SUBTLE)
        eval_card.pack(fill=tk.X, padx=10, pady=(0, 8))
        eval_row = tk.Frame(eval_card, bg=BG_CARD)
        eval_row.pack(fill=tk.X)
        self.engine_info_label = tk.Label(
            eval_row, text="Eval: 0.0", bg=BG_CARD, fg=FG_TEXT,
            font=("Consolas", 9), anchor="w", justify=tk.LEFT, wraplength=230
        )
        self.engine_info_label.pack(side=tk.LEFT, fill=tk.X, expand=True)
        self.explain_btn = ttk.Button(eval_row, text="Why / Memory", command=self._explain_current_position)
        self.explain_btn.pack(side=tk.RIGHT, padx=(6, 0))
        self.bot_reason_lbl = tk.Label(
            eval_card, text="", bg=BG_CARD, fg=ACCENT_BLUE,
            font=("Segoe UI", 8, "bold"), anchor="w", justify=tk.LEFT, wraplength=332
        )
        self.bot_reason_lbl.pack(fill=tk.X, pady=(4, 0))

        # Fix-My-Mistakes Trainer Card (shown only in puzzle mode)
        self.puzzle_panel = tk.Frame(panel, bg=BG_CARD, padx=12, pady=10, highlightthickness=1, highlightbackground=ACCENT_DANGER)
        self.puzzle_hdr_lbl = tk.Label(
            self.puzzle_panel, text="Fix My Mistakes", bg=BG_CARD, fg=ACCENT_DANGER,
            font=("Segoe UI", 10, "bold"), anchor="w"
        )
        self.puzzle_hdr_lbl.pack(fill=tk.X)
        self.puzzle_prompt_lbl = tk.Label(
            self.puzzle_panel, text="", bg=BG_CARD, fg=FG_TEXT,
            font=("Segoe UI", 9), anchor="w", justify=tk.LEFT, wraplength=332
        )
        self.puzzle_prompt_lbl.pack(fill=tk.X, pady=(4, 4))
        self.puzzle_msg_lbl = tk.Label(
            self.puzzle_panel, text="Play the stronger move on the board!", bg=BG_INPUT, fg=ACCENT_BLUE,
            font=("Segoe UI", 9, "bold"), anchor="w", justify=tk.LEFT, wraplength=324, padx=8, pady=6
        )
        self.puzzle_msg_lbl.pack(fill=tk.X, pady=(2, 6))
        pz_btns = tk.Frame(self.puzzle_panel, bg=BG_CARD)
        pz_btns.pack(fill=tk.X)
        ttk.Button(pz_btns, text="Retry", command=self._puzzle_retry).pack(side=tk.LEFT, expand=True, fill=tk.X, padx=(0, 3))
        ttk.Button(pz_btns, text="Hint", command=self._puzzle_hint).pack(side=tk.LEFT, expand=True, fill=tk.X, padx=3)
        ttk.Button(pz_btns, text="Next  →", style="Rose.TButton", command=self._puzzle_next).pack(side=tk.LEFT, expand=True, fill=tk.X, padx=(3, 0))

        # Live Feedback Strip (Bot matches)
        self.feedback_strip = tk.Frame(panel, bg=BG_CARD, padx=10, pady=6, highlightthickness=1, highlightbackground=BORDER_SUBTLE)
        tk.Label(self.feedback_strip, text="Teach Twin:", bg=BG_CARD, fg=FG_MUTED, font=("Segoe UI", 8, "bold")).pack(anchor="w", pady=(0, 3))
        fb_r = tk.Frame(self.feedback_strip, bg=BG_CARD)
        fb_r.pack(fill=tk.X)
        for tag, lbl in [
            ("played_like_me", "👍 Like Me"),
            ("too_strong", "⚡ Too Strong"),
            ("too_weak", "🐢 Too Weak"),
            ("unrealistic_blunder", "⚠ Blunder"),
        ]:
            ttk.Button(fb_r, text=lbl, style="Pill.TButton", command=lambda t=tag: self._submit_feedback(t)).pack(side=tk.LEFT, expand=True, fill=tk.X, padx=1)

        # Card 4: Move List
        hist_card = tk.Frame(panel, bg=BG_CARD, padx=12, pady=8, highlightthickness=1, highlightbackground=BORDER_SUBTLE)
        hist_card.pack(fill=tk.BOTH, expand=True, padx=10, pady=(0, 8))
        tk.Label(hist_card, text="Move List", bg=BG_CARD, fg=FG_MUTED, font=("Segoe UI", 9, "bold")).pack(anchor="w")

        self.moves_text = tk.Text(
            hist_card, bg=BG_INPUT, fg=FG_TEXT, font=("Consolas", 10),
            wrap=tk.NONE, state=tk.DISABLED, relief=tk.FLAT, height=7, padx=6, pady=4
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

    def _switch_game_mode_pill(self, pill_key: str) -> None:
        if pill_key == "editor":
            self.mode_var.set("analysis")
            if not self.editor_active_var.get():
                self._on_mode_change()
                self._toggle_editor()
            return
        if self.editor_active_var.get():
            self._toggle_editor()
        self.mode_var.set(pill_key)
        self._on_mode_change()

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
        self.current_game_calibrated = False
        self.selected_sq = None
        self.legal_targets.clear()
        self.user_arrows.clear()
        self.user_circles.clear()
        self.best_move_arrow = None
        self.eval_cp = 0
        self.eval_text = "0.0"
        if hasattr(self, "bot_reason_lbl"):
            self.bot_reason_lbl.config(text="")

        self.mode_var.set(actual_mode)
        if actual_mode == "puzzle":
            self._load_puzzle_by_index(self.puzzle_idx)
        else:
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

    def _toggle_fullscreen(self, _event: tk.Event | None = None) -> None:
        self._is_fullscreen = not self._is_fullscreen
        try:
            self.root.attributes("-fullscreen", self._is_fullscreen)
        except Exception:
            pass

    def _on_window_restore(self, _event: tk.Event | None = None) -> None:
        if hasattr(self, "canvas") and self.active_screen == "game":
            self.root.after_idle(self._redraw_board)
        elif hasattr(self, "preview_board_canvas") and self.active_screen == "home":
            self.root.after_idle(self._draw_preview_board)

    def _redraw_board(self) -> None:
        try:
            if self.root.state() == "iconic":
                return
        except Exception:
            pass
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
        if self.mode_var.get() == "puzzle" and self.puzzles and not self.puzzle_solved_current:
            self._handle_puzzle_move(move)
            return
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
        if over and self.mode_var.get() == "bot":
            self._auto_record_game_if_ready(force_even_short=True)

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
            self.status_label.config(text="Editor Mode: Place/remove pieces, then click Analyze or Test vs Bot", fg=ACCENT_BLUE)
            return

        over, msg, col = self._chesscom_game_over(self.board)
        if over:
            self.status_label.config(text=msg, fg=col)
            return

        turn_str = "White" if self.board.turn == chess.WHITE else "Black"
        chk = " (CHECK!)" if self.board.is_check() else ""
        if self._is_bot_turn():
            self.status_label.config(text=f"{turn_str} ({self.profile_name}) is thinking...{chk}", fg=ACCENT_BLUE)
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

        # Keep raw historical PGNs immutable; record local games in Shecc's separate local bucket
        if self.mode_var.get() != "bot" or self.initial_board.fen() != chess.STARTING_FEN:
            return

        h_col = chess.WHITE if self.human_color_var.get() == "white" else chess.BLACK
        b_col = not h_col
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
                    text=f"Saved local match (Local: {self.db.local_games_analyzed:,}, Historical: {self.db.games_analyzed:,})",
                    fg=ACCENT
                )
        if self.engine and len(self.moves) >= 12 and not getattr(self, "current_game_calibrated", False):
            self.current_game_calibrated = True
            self._calibrate_completed_match_async(game, b_col, self.bot_play_mode_var.get())

    def _calibrate_completed_match_async(self, game: chess.pgn.Game, bot_color: chess.Color, bot_mode: str) -> None:
        style_dict = self._active_style_dict()
        cal = get_calibrated_selector_params(style_dict, self.feedback_state)
        target_acpl = float(cal["target_acpl"])
        fb_path = self._feedback_path()

        def worker() -> None:
            if not self.engine:
                return
            try:
                with self.engine_lock:
                    metrics = evaluate_completed_match(game, bot_color, self.engine)
                if metrics.get("bot_moves", 0) <= 0:
                    return
                res_str = game.headers.get("Result", "*")
                new_state, msg = apply_auto_calibration(
                    self.feedback_state, target_acpl, metrics, bot_mode=bot_mode, result=res_str
                )
                save_feedback_state(fb_path, new_state)
                self.ui_queue.put(lambda: self._on_feedback_updated(new_state, msg))
            except Exception:
                pass

        threading.Thread(target=worker, daemon=True).start()

    def _on_feedback_updated(self, new_state: dict, msg: str) -> None:
        self.feedback_state = new_state
        self._update_home_stats()
        if hasattr(self, "home_status_lbl"):
            self.home_status_lbl.config(text=msg, fg=ACCENT_BLUE)
        if self.active_screen == "game":
            self.status_label.config(text=msg, fg=ACCENT_GOOD)

    def _submit_feedback(self, tag: str) -> None:
        new_state, msg = record_user_feedback(self.feedback_state, tag)
        save_feedback_state(self._feedback_path(), new_state)
        self._on_feedback_updated(new_state, msg)

    def _reset_feedback_calibration(self) -> None:
        new_state = default_feedback_state()
        save_feedback_state(self._feedback_path(), new_state)
        self._on_feedback_updated(new_state, "Calibration reset to default baseline.")

    def _sync_chesscom_clicked(self) -> None:
        if self.sync_running:
            return
        self.sync_running = True
        if hasattr(self, "home_status_lbl"):
            self.home_status_lbl.config(text="Syncing Chess.com + Lichess archives...", fg=ACCENT_BLUE)

        inc_local = bool(self.include_local_in_profile_var.get())
        pths = self._profile_paths()

        def worker() -> None:
            try:
                if getattr(self, "active_profile_id", "ptm") != "ptm":
                    self.profile_manager.require_consent(self.active_profile_id)
                with self.db_lock:
                    c_add, l_add, total = self.db.sync_all(append_pgn_path=pths["pgn"], delay=0.05)
                    added = c_add + l_add
                    if added > 0:
                        self.db.save(pths["db"])
                        entries, style = self.db.export_files(pths["book"], pths["style"], include_local=inc_local)
                        record_profile_snapshot(style, pths["history"], reason="multi_platform_sync", book_entries=entries)
                    elif not pths["db"].exists():
                        self.db.save(pths["db"])
                err = None
            except Exception as e:
                c_add, l_add, added, total, err = 0, 0, 0, self.games_count, str(e)
            self.ui_queue.put(lambda: self._on_sync_done(added, total, err, c_add=c_add, l_add=l_add))

        threading.Thread(target=worker, daemon=True).start()

    def _on_sync_done(self, added: int, total: int, err: str | None, c_add: int = 0, l_add: int = 0) -> None:
        self.sync_running = False
        if err:
            msg, col = f"Sync failed: {err[:60]}", ACCENT_DANGER
        elif added > 0:
            self._reload_engine_profile()
            msg, col = f"Synced +{c_add} Chess.com & +{l_add} Lichess ({total:,} total)", ACCENT_GOOD
        else:
            msg, col = f"All platforms up to date ({total:,} unique games)", ACCENT_BLUE

        if hasattr(self, "home_status_lbl"):
            self.home_status_lbl.config(text=msg, fg=col)
        if self.active_screen == "game":
            self.status_label.config(text=msg, fg=col)

    def _rebuild_weights_clicked(self) -> None:
        if self.sync_running:
            return
        pths = self._profile_paths()
        pgn_src = pths["pgn"] if pths["pgn"].exists() else _resolve_data_file("data/my_games.pgn")
        if not pgn_src.exists():
            messagebox.showinfo("Rebuild Weights", "No historical PGN file found to rebuild from.", parent=self.root)
            return
        self.sync_running = True
        if hasattr(self, "home_status_lbl"):
            self.home_status_lbl.config(text="Recomputing recency decay & <=10% friend cap...", fg=ACCENT_BLUE)
        inc_local = bool(self.include_local_in_profile_var.get())

        def worker() -> None:
            try:
                pgn_txt = pgn_src.read_text(encoding="utf-8", errors="replace")
                with self.db_lock:
                    fresh = ChessProfileDB(player_name=self.db.player_name)
                    fresh.targets = list(self.db.targets)
                    fresh.sync_accounts = list(self.db.sync_accounts)
                    fresh.lichess_accounts = list(getattr(self.db, "lichess_accounts", ["hptm9"]))
                    fresh.friend_accounts = set(getattr(self.db, "friend_accounts", {"wemetbychance_hi"}))
                    fresh.player_weights = dict(self.db.player_weights)
                    fresh.local = dict(self.db.local)
                    fresh.local_book_counts = self.db.local_book_counts
                    fresh.ingest_pgn_text(pgn_txt, source="historical")
                    fresh.save(pths["db"])
                    entries, style = fresh.export_files(pths["book"], pths["style"], include_local=inc_local)
                    record_profile_snapshot(style, pths["history"], reason="rebuild_recency", book_entries=entries)
                    self.db = fresh
                err = None
            except Exception as e:
                err = str(e)
            self.ui_queue.put(lambda: self._on_rebuild_done(err))

        threading.Thread(target=worker, daemon=True).start()

    def _on_rebuild_done(self, err: str | None) -> None:
        self.sync_running = False
        if err:
            if hasattr(self, "home_status_lbl"):
                self.home_status_lbl.config(text=f"Rebuild failed: {err[:60]}", fg=ACCENT_DANGER)
            return
        self._reload_engine_profile()
        if hasattr(self, "home_status_lbl"):
            self.home_status_lbl.config(
                text=f"Rebuilt recency profile ({self.db.games_analyzed:,} games, Friend={self.friend_share_pct:.1f}% <= 10%).",
                fg=ACCENT_GOOD
            )

    def _edit_sync_accounts(self) -> None:
        cur_cc = ", ".join(self.db.sync_accounts)
        entered_cc = simpledialog.askstring(
            "Chess.com Accounts",
            "Comma-separated Chess.com usernames to sync:",
            initialvalue=cur_cc,
            parent=self.root,
        )
        if entered_cc is not None:
            accs = [a.strip() for a in entered_cc.split(",") if a.strip()]
            if accs:
                with self.db_lock:
                    self.db.sync_accounts = accs
                    for a in accs:
                        if a.lower() not in {t.lower() for t in self.db.targets}:
                            self.db.targets.append(a)

        cur_li = ", ".join(getattr(self.db, "lichess_accounts", ["hptm9"]))
        entered_li = simpledialog.askstring(
            "Lichess Accounts",
            "Comma-separated Lichess usernames to sync (e.g. hptm9):",
            initialvalue=cur_li,
            parent=self.root,
        )
        if entered_li is not None:
            li_accs = [a.strip() for a in entered_li.split(",") if a.strip()]
            with self.db_lock:
                self.db.lichess_accounts = li_accs
                for a in li_accs:
                    if a.lower() not in {t.lower() for t in self.db.targets}:
                        self.db.targets.append(a)

        with self.db_lock:
            self.db.save(self._profile_paths()["db"])
        self._update_home_stats()
        if hasattr(self, "home_status_lbl"):
            self.home_status_lbl.config(text="Saved Chess.com & Lichess accounts. Click Sync to fetch.", fg=ACCENT_BLUE)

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
        ply = len(self.moves[: self.view_index])
        want_eval = self.live_eval_var.get()
        want_pacing = bool(self.human_pacing_var.get())
        pm, strength, use_book = self._effective_bot_params()
        imitate_err = bool(self.imitate_mistakes_var.get()) and (pm != "stronger_self")
        inc_local = bool(self.include_local_in_profile_var.get())
        style_dict = self._active_style_dict()
        cal = get_calibrated_selector_params(style_dict, self.feedback_state)
        weights = style_dict.get("policy_weights", DEFAULT_POLICY_WEIGHTS_17)
        self.bot_thinking = True

        def worker() -> None:
            t_start = time.monotonic()
            mv = None
            human_eval_info = None
            reason_txt = ""
            try:
                cp_by_uci: dict[str, float] = {}
                with self.engine_lock:
                    if pm == "engine":
                        self.engine.configure({"PlayMode": "engine", "UseBook": False, "Deterministic": True, "Temperature": 0})
                        info = self.engine.analyse(board_copy, chess.engine.Limit(depth=cal["depth"], time=0.75))
                        if want_eval:
                            human_eval_info = info
                        pv = info.get("pv", [])
                        mv = pv[0] if pv else self.engine.play(board_copy, chess.engine.Limit(depth=cal["depth"])).move
                        if mv:
                            reason_txt = f"Engine D{cal['depth']}: {board_copy.san(mv)}"
                    else:
                        cp_by_uci = get_engine_candidate_scores(
                            board_copy, self.engine, depth=cal["depth"], multipv=cal["multipv"], time_limit=0.75
                        )
                        if want_eval and cp_by_uci:
                            best_uci, best_sc = max(cp_by_uci.items(), key=lambda kv: kv[1])
                            white_cp = int(round(best_sc if board_copy.turn == chess.WHITE else -best_sc))
                            human_eval_info = {
                                "score": chess.engine.PovScore(chess.engine.Cp(white_cp), chess.WHITE),
                                "depth": cal["depth"],
                                "nodes": 0,
                                "pv": [chess.Move.from_uci(best_uci)],
                            }

                if mv is None:
                    with self.db_lock:
                        book_ref = dict(self.db.merged_book(include_local=inc_local))
                    fen4 = four_field_fen(board_copy)
                    book_cnt_map = book_ref.get(fen4) if (use_book and ply < self.db.book_max_ply) else None
                    book_hit = bool(book_cnt_map)
                    sel = PersonalityMoveSelector(weights, book_ref)
                    cfg = SelectorConfig(
                        mode=pm,
                        clone_strength=strength,
                        deterministic=False,
                        seed=self.bot_rng.randint(1, 10**9),
                        book_max_ply=self.db.book_max_ply,
                        imitate_mistakes=imitate_err,
                        tau_cp_override=cal["tau_cp"],
                        max_cp_loss_guardrail=cal["guardrail_cp"] if (pm == "clone" and imitate_err) else None,
                        inaccuracy_nudge=cal["inaccuracy_nudge"] if (pm == "clone" and imitate_err) else 0.0,
                    )
                    sel_res = sel.score_moves(board_copy, ply, cfg, cp_by_uci=cp_by_uci, rng=self.bot_rng)
                    mv = sel_res.selected_move

                    chosen_cand = next((c for c in sel_res.candidates if c.uci == mv.uci()), None)
                    san_m = board_copy.san(mv)
                    if book_hit and book_cnt_map and mv.uci() in book_cnt_map:
                        tot_b = sum(book_cnt_map.values())
                        mv_b = book_cnt_map[mv.uci()]
                        reason_txt = f"Twin Book: {san_m} (played {mv_b}/{tot_b} weight in your repertoire)"
                    elif chosen_cand is not None:
                        rank_idx = sel_res.candidates.index(chosen_cand) + 1
                        loss_v = chosen_cand.cp_loss if chosen_cand.cp_loss is not None else 0.0
                        reason_txt = (
                            f"Twin #{rank_idx} fit: {san_m} • fit {chosen_cand.combined_prob * 100:.0f}% • "
                            f"-{loss_v:.0f}cp (guard {cal['guardrail_cp']:.0f}cp)"
                        )

                    if want_pacing and req == self.request_id:
                        target_s = estimate_human_think_seconds(ply, book_hit, cp_by_uci, self.bot_rng)
                        elapsed = time.monotonic() - t_start
                        rem = max(0.0, target_s - elapsed)
                        while rem > 0.0 and req == self.request_id:
                            sl = min(0.08, rem)
                            time.sleep(sl)
                            rem -= sl
            except Exception:
                mv = None
            self.ui_queue.put(lambda: self._on_bot_move_ready(req, board_copy, human_eval_info, mv, reason_txt))

        threading.Thread(target=worker, daemon=True).start()

    def _on_bot_move_ready(
        self, req: int, pre_board: chess.Board, human_eval_info: dict | None, mv: chess.Move | None, reason_txt: str = ""
    ) -> None:
        self.bot_thinking = False
        if req != self.request_id:
            return
        if human_eval_info is not None and self.live_eval_var.get():
            self._apply_eval_info(pre_board, human_eval_info, show_best_arrow=False)
        if reason_txt and hasattr(self, "bot_reason_lbl"):
            self.bot_reason_lbl.config(text=reason_txt)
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
            if self.mode_var.get() == "bot":
                self.flipped = (self.human_color_var.get() == "black")
        else:
            self.rotate_btn.config(text="Rotate", state=tk.NORMAL)

    def _on_lock_toggle(self) -> None:
        self._sync_lock_ui_state()
        self._redraw_board()

    def _on_mode_change(self) -> None:
        for f in (self.bot_opts, self.analysis_opts):
            f.pack_forget()
        self.editor_frame.pack_forget()
        self.feedback_strip.pack_forget()
        self.puzzle_panel.pack_forget()
        self.editor_active_var.set(False)
        self.best_move_arrow = None

        m = self.mode_var.get()
        if m == "bot":
            self.mode_title_lbl.config(text=f"Play vs {self.profile_name} Twin")
            self.bot_opts.pack(fill=tk.X, pady=(4, 0))
            self.feedback_strip.pack(fill=tk.X, padx=10, pady=(0, 8), before=self.moves_text.master)
            self.flipped = (self.human_color_var.get() == "black")
        elif m == "puzzle":
            self.mode_title_lbl.config(text="Fix My Mistakes Trainer")
            self.puzzle_panel.pack(fill=tk.X, padx=10, pady=(0, 8), after=self.settings_card)
            self._load_puzzle_by_index(self.puzzle_idx)
        else:
            self.mode_title_lbl.config(text="Analysis & Board Editor")
            self.analysis_opts.pack(fill=tk.X, pady=(4, 0))

        if hasattr(self, "game_mode_pills"):
            active_pill = "editor" if self.editor_active_var.get() else m
            for pk, pb in self.game_mode_pills.items():
                pb.configure(style="PillActive.TButton" if pk == active_pill else "Pill.TButton")

        self._sync_lock_ui_state()
        self._apply_engine_style_options()
        self._update_status()
        self._redraw_board()
        self._after_position_changed()

    def _load_puzzle_by_index(self, idx: int) -> None:
        self.puzzle_solved_current = False
        if not self.puzzles:
            self.initial_board = chess.Board()
            self.moves.clear()
            self.view_index = 0
            self.puzzle_hdr_lbl.config(text="No Blunder Puzzles Found")
            self.puzzle_prompt_lbl.config(text="Sync recent games to extract personal blunder puzzles.")
            self.puzzle_msg_lbl.config(text="Empty puzzle deck.", fg=ACCENT_AMBER)
            self._sync_board_to_view()
            return
        self.puzzle_idx = idx % len(self.puzzles)
        pz = self.puzzles[self.puzzle_idx]
        self.initial_board = chess.Board(pz["fen"])
        self.moves.clear()
        self.view_index = 0
        self.selected_sq = None
        self.legal_targets.clear()
        self.best_move_arrow = None
        self.flipped = (pz.get("turn") == "black")
        solved_tag = " [Solved]" if pz.get("solved") else ""
        self.puzzle_hdr_lbl.config(
            text=f"Mistake #{self.puzzle_idx + 1}/{len(self.puzzles)}{solved_tag}  ({pz.get('phase', '')})"
        )
        self.puzzle_prompt_lbl.config(
            text=(
                f"vs {pz.get('opponent', '?')} ({pz.get('date', '')})\n"
                f"You played {pz.get('played_san', '?')} (-{float(pz.get('cp_loss', 0)):.0f} cp). Find the stronger move!"
            )
        )
        self.puzzle_msg_lbl.config(text="Make your move on the board...", fg=ACCENT_BLUE)
        self._sync_board_to_view()

    def _handle_puzzle_move(self, move: chess.Move) -> None:
        if not self.puzzles:
            return
        pz = self.puzzles[self.puzzle_idx]
        uci = move.uci()
        self.puzzle_msg_lbl.config(text="Checking move...", fg=ACCENT_BLUE)

        def worker() -> None:
            res = {"correct": False, "msg": "Could not evaluate."}
            if self.engine:
                with self.engine_lock:
                    res = evaluate_puzzle_attempt(pz, uci, engine=self.engine, depth=5)
            else:
                res = evaluate_puzzle_attempt(pz, uci, engine=None)
            self.ui_queue.put(lambda: self._on_puzzle_graded(pz, move, res))

        threading.Thread(target=worker, daemon=True).start()

    def _on_puzzle_graded(self, pz: dict, move: chess.Move, res: dict) -> None:
        if self.mode_var.get() != "puzzle":
            return
        if res.get("correct"):
            self.puzzle_solved_current = True
            pz["solved"] = True
            save_puzzles(USER_PUZZLES_JSON, self.puzzles)
            self.puzzle_msg_lbl.config(text=res.get("msg", "Correct!"), fg=ACCENT_GOOD)
            self._commit_move(move)
            bm = chess.Move.from_uci(pz["best_uci"])
            self.best_move_arrow = (bm.from_square, bm.to_square)
            self._redraw_board()
            self._update_home_stats()
        else:
            self.selected_sq = None
            self.legal_targets.clear()
            self.puzzle_msg_lbl.config(text=res.get("msg", "Try again!"), fg=ACCENT_AMBER)
            self._redraw_board()

    def _puzzle_hint(self) -> None:
        if not self.puzzles:
            return
        pz = self.puzzles[self.puzzle_idx]
        bm = chess.Move.from_uci(pz["best_uci"])
        self.best_move_arrow = (bm.from_square, bm.to_square)
        self.puzzle_msg_lbl.config(text=f"Hint: look at {pz.get('best_san', pz['best_uci'])[:2]}... (arrow shown)", fg=ACCENT_AMBER)
        self._redraw_board()

    def _puzzle_retry(self) -> None:
        if self.puzzles:
            self._load_puzzle_by_index(self.puzzle_idx)

    def _puzzle_next(self) -> None:
        if self.puzzles:
            self._load_puzzle_by_index(self.puzzle_idx + 1)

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

        if hasattr(self, "game_mode_pills"):
            active_pill = "editor" if active else self.mode_var.get()
            for pk, pb in self.game_mode_pills.items():
                pb.configure(style="PillActive.TButton" if pk == active_pill else "Pill.TButton")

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
        self.current_game_calibrated = False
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
        self.current_game_calibrated = False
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
        self.current_game_calibrated = False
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
                book_ref = dict(self.db.merged_book(include_local=bool(self.include_local_in_profile_var.get())))
            cal = get_calibrated_selector_params(style_dict, self.feedback_state)
            sel = PersonalityMoveSelector(weights, book_ref)
            cfg = SelectorConfig(
                mode=pm,
                clone_strength=strength,
                deterministic=True,
                imitate_mistakes=imitate_err,
                tau_cp_override=cal["tau_cp"],
                max_cp_loss_guardrail=cal["guardrail_cp"] if (pm == "clone" and imitate_err) else None,
                inaccuracy_nudge=cal["inaccuracy_nudge"] if (pm == "clone" and imitate_err) else 0.0,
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
