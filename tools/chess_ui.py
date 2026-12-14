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
from tkinter import messagebox, simpledialog, ttk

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

BOARD_THEMES = {
    "Green": {
        "light": "#eeeed2",
        "dark": "#769656",
        "last_light": "#f5f682",
        "last_dark": "#b9ca43",
        "sel_light": "#f5f682",
        "sel_dark": "#baca2b",
        "dot_light": "#d6d6b8",
        "dot_dark": "#5e7a43",
        "lbl_on_light": "#769656",
        "lbl_on_dark": "#eeeed2",
        "best_arrow": "#4aa3df",
        "last_arrow": "#c9a227",
        "user_arrow": "#f59b23",
    },
    "Walnut": {
        "light": "#f0d9b5",
        "dark": "#b58863",
        "last_light": "#f7ec75",
        "last_dark": "#dbc34f",
        "sel_light": "#f7ec75",
        "sel_dark": "#dbc34f",
        "dot_light": "#d6be9a",
        "dot_dark": "#966f4e",
        "lbl_on_light": "#9c724f",
        "lbl_on_dark": "#f0d9b5",
        "best_arrow": "#4aa3df",
        "last_arrow": "#b88a1c",
        "user_arrow": "#81b64c",
    },
    "Blue": {
        "light": "#eae9d2",
        "dark": "#4b7399",
        "last_light": "#ffff99",
        "last_dark": "#7aa6c2",
        "sel_light": "#ffff99",
        "sel_dark": "#7aa6c2",
        "dot_light": "#cfd0ba",
        "dot_dark": "#3b5d7d",
        "lbl_on_light": "#4b7399",
        "lbl_on_dark": "#eae9d2",
        "best_arrow": "#81b64c",
        "last_arrow": "#d4ad2c",
        "user_arrow": "#f59b23",
    },
}

HILITE_CHECK = "#e04848"
PIECE_VALUES = {chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3, chess.ROOK: 5, chess.QUEEN: 9}
UNI_CAP_W = {chess.QUEEN: "♕", chess.ROOK: "♖", chess.BISHOP: "♗", chess.KNIGHT: "♘", chess.PAWN: "♙"}
UNI_CAP_B = {chess.QUEEN: "♛", chess.ROOK: "♜", chess.BISHOP: "♝", chess.KNIGHT: "♞", chess.PAWN: "♟"}

BG_MAIN = "#302e2b"
BG_PANEL = "#262522"
BG_CARD = "#201f1c"
BG_INPUT = "#181715"
FG_TEXT = "#ffffff"
FG_MUTED = "#aba7a0"
ACCENT = "#81b64c"
ACCENT_HOVER = "#95cc5e"
ACCENT_BLUE = "#5dade2"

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
            bg="#1a1917", fg="#f5f5f5", font=("Segoe UI", 8),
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
        parent, text="ⓘ", bg=bg, fg="#96928b",
        font=("Segoe UI", 9, "bold"), cursor="question_arrow", padx=3
    )
    lbl.bind("<Enter>", lambda e: lbl.config(fg=ACCENT), add="+")
    lbl.bind("<Leave>", lambda e: lbl.config(fg="#96928b"), add="+")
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
        self.root.title("SHECC — Home, Play, 2P Board, Analysis & Editor")
        self.root.configure(bg=BG_MAIN)
        self.root.minsize(1020, 720)

        self.assets = PieceAssetManager(PIECES_DIR)
        self.db_lock = threading.Lock()
        self.db = self._load_or_init_db()

        self.profile_name = self.db.player_name
        self.profile_temp = 0.0
        self.profile_rating = 0
        self.games_count = self.db.games_analyzed
        self.book_positions = len(self.db.book_counts)
        self.aggression = 1.0
        self._refresh_profile_metadata()

        # Game / History state
        self.initial_board = chess.Board()
        self.moves: list[chess.Move] = []
        self.view_index = 0
        self.board = chess.Board()
        self.current_game_saved = False

        # Modes & UI vars
        self.active_screen = "home"  # "home" or "game"
        self.mode_var = tk.StringVar(value="bot")  # "bot", "2p", "analysis"
        self.theme_var = tk.StringVar(value="Green")
        self.human_color_var = tk.StringVar(value="white")
        self.bot_style_var = tk.BooleanVar(value=True)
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

        self._configure_ttk_styles()
        self._build_home_screen()
        self._build_game_screen()
        self._start_engine()
        self.show_home()
        self.root.after(40, self._poll_ui_queue)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

    # ---------------- Database & Profile Helpers ----------------
    def _load_or_init_db(self) -> ChessProfileDB:
        if USER_DB_PATH.exists():
            try:
                return ChessProfileDB.load(USER_DB_PATH)
            except Exception:
                pass
        bundled_db = BUNDLE_DIR / "data" / "db_state.json.gz"
        if bundled_db.exists():
            try:
                USER_DATA_DIR.mkdir(parents=True, exist_ok=True)
                shutil.copy2(bundled_db, USER_DB_PATH)
                return ChessProfileDB.load(USER_DB_PATH)
            except Exception:
                pass
        db = ChessProfileDB("ptm")
        pgn_src = _resolve_data_file("data/my_games.pgn")
        if pgn_src.exists():
            db.ingest_pgn_text(pgn_src.read_text(encoding="utf-8", errors="replace"))
        return db

    def _refresh_profile_metadata(self) -> None:
        self.book_positions = len(self.db.book_counts)
        style_p = USER_STYLE_JSON if USER_STYLE_JSON.exists() else _resolve_data_file("data/style_profile.json")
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
        style = self.db.build_style_dict()
        self.profile_name = style["player_name"]
        self.profile_temp = float(style["temperature"])
        self.profile_rating = int(round(float(style["avg_rating"])))
        self.games_count = int(style["games_analyzed"])
        self.aggression = float(style["aggression"])

    def _active_book_path(self) -> Path:
        return USER_BOOK_TSV if USER_BOOK_TSV.exists() else _resolve_data_file("data/opening_book.tsv")

    def _active_style_path(self) -> Path:
        return USER_STYLE_JSON if USER_STYLE_JSON.exists() else _resolve_data_file("data/style_profile.json")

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
        style.configure("TButton", background="#3a3834", foreground=FG_TEXT, borderwidth=0, font=("Segoe UI", 9, "bold"), padding=7)
        style.map("TButton", background=[("active", "#4d4a45")], foreground=[("disabled", "#706d67")])
        style.configure("Green.TButton", background=ACCENT, foreground="#ffffff", borderwidth=0, font=("Segoe UI", 10, "bold"), padding=8)
        style.map("Green.TButton", background=[("active", ACCENT_HOVER)])
        style.configure("TRadiobutton", background=BG_CARD, foreground=FG_TEXT, font=("Segoe UI", 9))
        style.map("TRadiobutton", background=[("active", BG_CARD)])
        style.configure("TCheckbutton", background=BG_CARD, foreground=FG_TEXT, font=("Segoe UI", 9))
        style.map("TCheckbutton", background=[("active", BG_CARD)])

    def _build_home_screen(self) -> None:
        self.home_frame = tk.Frame(self.root, bg=BG_MAIN)

        container = tk.Frame(self.home_frame, bg=BG_MAIN)
        container.pack(fill=tk.BOTH, expand=True, padx=32, pady=18)

        # Hero Banner
        hero = tk.Frame(container, bg=BG_PANEL, padx=20, pady=14)
        hero.pack(fill=tk.X, pady=(0, 12))

        hero_top = tk.Frame(hero, bg=BG_PANEL)
        hero_top.pack(fill=tk.X)
        hero_icon = self.assets.get("N", 44)
        if hero_icon is not None:
            self._hero_icon = hero_icon
            tk.Label(hero_top, image=hero_icon, bg=BG_PANEL).pack(side=tk.LEFT, padx=(0, 12))
        title_col = tk.Frame(hero_top, bg=BG_PANEL)
        title_col.pack(side=tk.LEFT, fill=tk.X, expand=True)
        tk.Label(
            title_col, text="SHECC", bg=BG_PANEL, fg=ACCENT,
            font=("Segoe UI", 22, "bold"), anchor="w"
        ).pack(anchor="w")
        tk.Label(
            title_col, text="Your personalized chess engine, 2-player board, analysis board & piece editor",
            bg=BG_PANEL, fg=FG_MUTED, font=("Segoe UI", 10), anchor="w"
        ).pack(anchor="w")

        self.home_stats_lbl = tk.Label(
            hero, text="", bg=BG_CARD, fg="#e8e6e1",
            font=("Segoe UI", 10, "bold"), anchor="w", padx=12, pady=8
        )
        self.home_stats_lbl.pack(fill=tk.X, pady=(12, 0))

        # Bottom Sync & Accounts Card (packed bottom first so it is NEVER clipped)
        sync_card = tk.Frame(container, bg=BG_PANEL, padx=18, pady=12)
        sync_card.pack(side=tk.BOTTOM, fill=tk.X, pady=(12, 0))

        sync_top = tk.Frame(sync_card, bg=BG_PANEL)
        sync_top.pack(fill=tk.X)

        left_sync = tk.Frame(sync_top, bg=BG_PANEL)
        left_sync.pack(side=tk.LEFT, fill=tk.X, expand=True)
        lbl_row = tk.Frame(left_sync, bg=BG_PANEL)
        lbl_row.pack(anchor="w")
        tk.Label(lbl_row, text="Database & Chess.com Sync", bg=BG_PANEL, fg=FG_TEXT, font=("Segoe UI", 11, "bold")).pack(side=tk.LEFT)
        make_info_badge(lbl_row, "Games played here auto-sync to your database. Click Sync Chess.com to pull new online games without duplicates.", bg=BG_PANEL).pack(side=tk.LEFT, padx=4)
        self.home_accounts_lbl = tk.Label(left_sync, text="", bg=BG_PANEL, fg=FG_MUTED, font=("Segoe UI", 9), anchor="w")
        self.home_accounts_lbl.pack(anchor="w", pady=(2, 0))

        btn_sync_col = tk.Frame(sync_top, bg=BG_PANEL)
        btn_sync_col.pack(side=tk.RIGHT)
        ttk.Button(btn_sync_col, text="Sync Chess.com", style="Green.TButton", command=self._sync_chesscom_clicked).pack(side=tk.LEFT, padx=(0, 8))
        ttk.Button(btn_sync_col, text="Edit Accounts", command=self._edit_sync_accounts).pack(side=tk.LEFT)

        self.home_status_lbl = tk.Label(
            sync_card, text="Ready • Local matches auto-save & update your clone profile.",
            bg=BG_PANEL, fg=ACCENT, font=("Segoe UI", 9, "bold"), anchor="w"
        )
        self.home_status_lbl.pack(fill=tk.X, pady=(8, 0))

        # 2x2 Mode Cards Grid
        grid = tk.Frame(container, bg=BG_MAIN)
        grid.pack(fill=tk.BOTH, expand=True)
        grid.columnconfigure(0, weight=1, uniform="col")
        grid.columnconfigure(1, weight=1, uniform="col")
        grid.rowconfigure(0, weight=1, uniform="row")
        grid.rowconfigure(1, weight=1, uniform="row")

        # Card 1: Play vs Bot
        c1 = self._make_home_card(
            grid, 0, 0,
            "Play vs Clone Bot",
            "Play against your personal clone trained 3:1 on your own Chess.com accounts. Games you play here auto-sync into the bot's database."
        )
        r_side = tk.Frame(c1, bg=BG_CARD)
        r_side.pack(fill=tk.X, pady=4)
        tk.Label(r_side, text="Play as:", bg=BG_CARD, fg=FG_MUTED, font=("Segoe UI", 9, "bold")).pack(side=tk.LEFT)
        ttk.Radiobutton(r_side, text="White", variable=self.human_color_var, value="white").pack(side=tk.LEFT, padx=8)
        ttk.Radiobutton(r_side, text="Black", variable=self.human_color_var, value="black").pack(side=tk.LEFT, padx=4)
        make_info_badge(r_side, "Choose whether you start as White or Black.").pack(side=tk.RIGHT)

        r_opt1 = tk.Frame(c1, bg=BG_CARD)
        r_opt1.pack(fill=tk.X, pady=2)
        ttk.Checkbutton(r_opt1, text="Use Clone Style & Opening Book", variable=self.bot_style_var).pack(side=tk.LEFT)
        make_info_badge(r_opt1, "ON: Mirrors your openings & playing style. OFF: Plays at full engine strength.").pack(side=tk.RIGHT)

        r_opt2 = tk.Frame(c1, bg=BG_CARD)
        r_opt2.pack(fill=tk.X, pady=2)
        ttk.Checkbutton(r_opt2, text="Lock Board to My Side", variable=self.lock_board_var).pack(side=tk.LEFT)
        make_info_badge(r_opt2, "Keeps your chosen side locked at the bottom of the board.").pack(side=tk.RIGHT)

        ttk.Button(c1, text="Start Bot Match", style="Green.TButton", command=lambda: self.launch_mode("bot")).pack(side=tk.BOTTOM, fill=tk.X, pady=(8, 0))

        # Card 2: 2 Players
        c2 = self._make_home_card(
            grid, 0, 1,
            "2 Players (Pass & Play)",
            "Play locally against a friend on the same screen with full Chess.com rules and live evaluation bar."
        )
        r_2p1 = tk.Frame(c2, bg=BG_CARD)
        r_2p1.pack(fill=tk.X, pady=4)
        ttk.Checkbutton(r_2p1, text="Lock Board Side", variable=self.lock_board_var).pack(side=tk.LEFT)
        make_info_badge(r_2p1, "Prevents the board from rotating automatically or accidentally.").pack(side=tk.RIGHT)

        r_2p2 = tk.Frame(c2, bg=BG_CARD)
        r_2p2.pack(fill=tk.X, pady=2)
        ttk.Checkbutton(r_2p2, text="Auto-Flip Each Turn (when unlocked)", variable=self.auto_flip_2p_var).pack(side=tk.LEFT)
        make_info_badge(r_2p2, "Automatically rotates the board to face whoever's turn it is (requires Lock Board OFF).").pack(side=tk.RIGHT)

        ttk.Button(c2, text="Start 2-Player Match", style="Green.TButton", command=lambda: self.launch_mode("2p")).pack(side=tk.BOTTOM, fill=tk.X, pady=(8, 0))

        # Card 3: Analysis Board
        c3 = self._make_home_card(
            grid, 1, 0,
            "Analysis Board",
            "Analyze any position or game freely with live engine evaluation bar, best-move arrow, move tree navigation, and right-drag arrows."
        )
        r_an1 = tk.Frame(c3, bg=BG_CARD)
        r_an1.pack(fill=tk.X, pady=4)
        ttk.Checkbutton(r_an1, text="Show All Cell Labels (a1–h8)", variable=self.show_all_coords_var).pack(side=tk.LEFT)
        make_info_badge(r_an1, "Labels every square (e4, e5, c6...) directly on the board.").pack(side=tk.RIGHT)

        r_an2 = tk.Frame(c3, bg=BG_CARD)
        r_an2.pack(fill=tk.X, pady=2)
        ttk.Checkbutton(r_an2, text="Show Move & Custom Arrows", variable=self.show_arrows_var).pack(side=tk.LEFT)
        make_info_badge(r_an2, "Shows last-move arrow, best-move arrow, and right-drag custom arrows.").pack(side=tk.RIGHT)

        ttk.Button(c3, text="Open Analysis Board", style="Green.TButton", command=lambda: self.launch_mode("analysis")).pack(side=tk.BOTTOM, fill=tk.X, pady=(8, 0))

        # Card 4: Board Editor
        c4 = self._make_home_card(
            grid, 1, 1,
            "Board Editor (Set Pieces)",
            "Place or remove White and Black pieces on any square, set turn & castling rights, then jump directly into Play vs Bot, 2P, or Analysis."
        )
        tk.Label(
            c4, text="Supports custom endgames, puzzles, and FEN import/export.",
            bg=BG_CARD, fg=FG_MUTED, font=("Segoe UI", 9), anchor="w", justify=tk.LEFT, wraplength=380
        ).pack(fill=tk.X, pady=6)
        ttk.Button(c4, text="Open Board Editor", style="Green.TButton", command=lambda: self.launch_mode("editor")).pack(side=tk.BOTTOM, fill=tk.X, pady=(8, 0))

        self._update_home_stats()

    def _make_home_card(self, parent: tk.Widget, row: int, col: int, title: str, desc: str) -> tk.Frame:
        pad_x = (0, 7) if col == 0 else (7, 0)
        pad_y = (0, 7) if row == 0 else (7, 0)
        card = tk.Frame(parent, bg=BG_CARD, padx=16, pady=14)
        card.grid(row=row, column=col, sticky="nsew", padx=pad_x, pady=pad_y)

        hdr = tk.Frame(card, bg=BG_CARD)
        hdr.pack(fill=tk.X)
        tk.Label(hdr, text=title, bg=BG_CARD, fg=FG_TEXT, font=("Segoe UI", 13, "bold")).pack(side=tk.LEFT)
        make_info_badge(hdr, desc).pack(side=tk.RIGHT)

        tk.Label(
            card, text=desc, bg=BG_CARD, fg=FG_MUTED, font=("Segoe UI", 9),
            anchor="w", justify=tk.LEFT, wraplength=390
        ).pack(fill=tk.X, pady=(4, 8))
        return card

    def _update_home_stats(self) -> None:
        if hasattr(self, "home_stats_lbl"):
            self.home_stats_lbl.config(
                text=(
                    f"Bot: {self.profile_name}   •   Est. Rating: ~{self.profile_rating}   •   "
                    f"Games in DB: {self.games_count:,}   •   Opening Book: {self.book_positions:,} positions   •   "
                    f"Aggression: {self.aggression:.2f}x"
                )
            )
        if hasattr(self, "home_accounts_lbl"):
            self.home_accounts_lbl.config(text=f"Tracked Chess.com accounts: {', '.join(self.db.sync_accounts)}")
        if hasattr(self, "header_label"):
            self.header_label.config(text=f"{self.profile_name} ({self.games_count}g)")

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
        self.eval_canvas = tk.Canvas(eval_col, width=24, bg="#403d39", highlightthickness=1, highlightbackground="#1b1a18")
        self.eval_canvas.pack(side=tk.TOP, fill=tk.Y, expand=True)

        # Center: Player Bars + Chessboard
        board_col = tk.Frame(main, bg=BG_MAIN)
        board_col.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        self.top_bar = tk.Frame(board_col, bg=BG_PANEL, padx=10, pady=6)
        self.top_bar.pack(fill=tk.X, pady=(0, 6))
        self.top_dot = tk.Label(self.top_bar, text="●", bg=BG_PANEL, fg="#55524d", font=("Segoe UI", 10))
        self.top_dot.pack(side=tk.LEFT, padx=(0, 6))
        self.top_name_lbl = tk.Label(self.top_bar, text="Opponent", bg=BG_PANEL, fg=FG_TEXT, font=("Segoe UI", 10, "bold"))
        self.top_name_lbl.pack(side=tk.LEFT)
        self.top_cap_lbl = tk.Label(self.top_bar, text="", bg=BG_PANEL, fg="#d0ccc4", font=("Segoe UI Symbol", 11))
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
        self.bottom_cap_lbl = tk.Label(self.bottom_bar, text="", bg=BG_PANEL, fg="#d0ccc4", font=("Segoe UI Symbol", 11))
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
        ttk.Checkbutton(self.bot_opts, text="Clone Style & Book", variable=self.bot_style_var, command=self._apply_engine_style_options).pack(side=tk.LEFT)
        make_info_badge(self.bot_opts, "ON: Uses your opening book & style. OFF: Full strength.").pack(side=tk.LEFT, padx=2)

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
                        bg="#3a3834", selectcolor=ACCENT, relief=tk.FLAT, bd=1
                    )
                else:
                    rb = tk.Radiobutton(
                        palette_grid, text=code, variable=self.editor_piece_var, value=code,
                        indicatoron=False, width=3, bg="#3a3834", fg=FG_TEXT, selectcolor=ACCENT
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

        # Card 3: Engine Eval Summary
        eval_card = tk.Frame(panel, bg=BG_CARD, padx=12, pady=8)
        eval_card.pack(fill=tk.X, padx=10, pady=(0, 8))
        self.engine_info_label = tk.Label(
            eval_card, text="Eval: 0.0", bg=BG_CARD, fg=FG_TEXT,
            font=("Consolas", 9), anchor="w", justify=tk.LEFT, wraplength=330
        )
        self.engine_info_label.pack(fill=tk.X)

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
            panel, text="White to move", bg="#1b1a18", fg=ACCENT,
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

    def _apply_engine_style_options(self) -> None:
        if not self.engine:
            return
        use_style = self.bot_style_var.get() and (self.mode_var.get() == "bot")
        try:
            with self.engine_lock:
                self.engine.configure({
                    "UseBook": use_style,
                    "Temperature": int(round(self.profile_temp)) if use_style else 0,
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
        self.top_dot.config(fg=ACCENT if top_active else "#55524d")
        self.bottom_dot.config(fg=ACCENT if not top_active else "#55524d")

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
        theme = BOARD_THEMES.get(self.theme_var.get(), BOARD_THEMES["Green"])

        last_move = self.moves[self.view_index - 1] if (0 < self.view_index <= len(self.moves)) else None
        in_check_sq = self.board.king(self.board.turn) if (not self.editor_active_var.get() and self.board.is_check()) else None

        self.canvas.create_rectangle(
            ox - 2, oy - 2, ox + sq_size * 8 + 2, oy + sq_size * 8 + 2,
            fill="#1b1a18", outline=""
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
        self.eval_canvas.create_rectangle(0, 0, w, h - white_h, fill="#403d39", outline="")
        self.eval_canvas.create_rectangle(0, h - white_h, w, h, fill="#ffffff", outline="")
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
                btn = tk.Button(row, image=ico, bg="#3a3834", activebackground=ACCENT, relief=tk.FLAT, command=lambda p=pt: (choice.set(p), dlg.destroy()))
            else:
                btn = tk.Button(row, text=sym, font=("Segoe UI", 16, "bold"), width=3, bg="#3a3834", fg=FG_TEXT, command=lambda p=pt: (choice.set(p), dlg.destroy()))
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

    def _auto_record_game_if_ready(self, force_even_short: bool = False) -> None:
        if self.current_game_saved or not self.moves:
            return
        if not force_even_short and len(self.moves) < 4:
            return
        self.current_game_saved = True

        game = self._build_current_pgn_game()
        pgn_str = str(game)

        PLAYED_PGN.parent.mkdir(parents=True, exist_ok=True)
        with PLAYED_PGN.open("a", encoding="utf-8") as f:
            f.write(pgn_str + "\n\n")

        # Only learn into the clone DB from standard-start Play vs Bot games (human moves only)
        if self.mode_var.get() != "bot" or self.initial_board.fen() != chess.STARTING_FEN:
            return

        h_col = chess.WHITE if self.human_color_var.get() == "white" else chess.BLACK
        with self.db_lock:
            added = self.db.ingest_game(game, force_colors=[h_col])
            if added:
                with USER_PGN_PATH.open("a", encoding="utf-8") as f:
                    f.write(pgn_str + "\n\n")
                self.db.save(USER_DB_PATH)
                self.db.export_files(USER_BOOK_TSV, USER_STYLE_JSON)
        if added:
            self._reload_engine_profile()
            if hasattr(self, "home_status_lbl"):
                self.home_status_lbl.config(
                    text=f"Auto-synced your local match into DB! ({self.games_count:,} games)",
                    fg=ACCENT
                )

    def _sync_chesscom_clicked(self) -> None:
        if self.sync_running:
            return
        self.sync_running = True
        if hasattr(self, "home_status_lbl"):
            self.home_status_lbl.config(text="Syncing new games from Chess.com...", fg=ACCENT_BLUE)

        def worker() -> None:
            try:
                with self.db_lock:
                    added, total = self.db.sync_chesscom(append_pgn_path=USER_PGN_PATH, delay=0.05)
                    if added > 0:
                        self.db.save(USER_DB_PATH)
                        self.db.export_files(USER_BOOK_TSV, USER_STYLE_JSON)
                    elif not USER_DB_PATH.exists():
                        self.db.save(USER_DB_PATH)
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
        use_style = self.bot_style_var.get()
        self.bot_thinking = True

        def worker() -> None:
            mv = None
            human_eval_info = None
            try:
                with self.engine_lock:
                    if want_eval:
                        self.engine.configure({"UseBook": False, "Temperature": 0})
                        human_eval_info = self.engine.analyse(board_copy, chess.engine.Limit(depth=5))
                        self.engine.configure({
                            "UseBook": use_style,
                            "Temperature": int(round(self.profile_temp)) if use_style else 0,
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
        use_style = self.bot_style_var.get() and (self.mode_var.get() == "bot")
        depth = 7 if is_analysis else 6

        def worker() -> None:
            info = None
            try:
                with self.engine_lock:
                    self.engine.configure({"UseBook": False, "Temperature": 0})
                    info = self.engine.analyse(board_copy, chess.engine.Limit(depth=depth))
                    if use_style:
                        self.engine.configure({
                            "UseBook": True,
                            "Temperature": int(round(self.profile_temp)),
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


def main() -> None:
    root = tk.Tk()
    ChessCloneApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
