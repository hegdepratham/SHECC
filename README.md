# SHECC — Personalized Chess Engine (`ptm`) & Desktop App

![C++20](https://img.shields.io/badge/Engine-C%2B%2B20%20Bitboards-blue)
![Python](https://img.shields.io/badge/UI%20%26%20Tools-Python%203.10%2B-green)
![UCI](https://img.shields.io/badge/Protocol-UCI-orange)
![License](https://img.shields.io/badge/License-MIT-lightgrey)

**SHECC** is a standalone Chess.com-styled desktop chess application powered by **`ptm`**, a custom C++20 UCI chess engine built from scratch and calibrated to mimic your openings, playing style, and human accuracy from your Chess.com history.

---

## Features

- **Home Dashboard & 4 Modes:**
  - **Play vs `ptm` Bot:** Play as White or Black with your personalized opening book and style profile (or toggle **Clone Style & Book** off for full engine strength).
  - **2 Players (Pass & Play):** Local two-player board with optional **Auto-Flip** and **Lock Board Side**.
  - **Analysis Board:** Live evaluation bar across all moves, best-move arrow, SAN move list navigation (`|<`, `<`, `>`, `>|`), and FEN import/export.
  - **Board Editor:** Freely place or erase pieces on any square, set turn & castling rights, and launch Play vs Bot, 2P, or Analysis from your custom setup.
- **Chess.com-Inspired Board & UX:**
  - Anti-aliased Staunton piece PNGs with soft drop shadows and switchable board themes (**Green**, **Walnut**, **Blue**).
  - All-64 square labels (`a1`–`h8`), last-move highlights + arrows, and **right-click drag** custom arrows / right-click square circles.
  - Interactive **`ⓘ` tooltips** explaining every setting and control.
  - Exact Chess.com draw & game-over rules (Checkmate, Stalemate, Threefold Repetition, 50-Move Rule, Insufficient Material).
- **Auto-Sync & Duplicate-Free Learning:**
  - Matches played locally against `ptm` automatically update your opening book and style profile without duplicates.
  - One-click **Sync Chess.com** on the Home Page incrementally fetches new games from your configured Chess.com accounts.

---

## How the `ptm` Hybrid Engine Works

1. **Opening Memory (`data/opening_book.tsv`):** In the first 24 plies, `ptm` probes your Zobrist-hashed opening book and samples moves proportionally to how often you played them.
2. **Style-Weighted Evaluation (`engine/src/eval.cpp`):** Out of book, a PeSTO-style tapered evaluation is tilted using style multipliers extracted from your PGNs (`aggression`, `trade_bias`, `knight_bias`, `bishop_bias`, `castling_bonus`, `pawn_advance`).
3. **Humanized Search (`engine/src/search.cpp`):** Instead of cold engine perfection, `ptm` runs Multi-PV Iterative Deepening + Alpha-Beta + Quiescence search and samples among top candidates via Softmax temperature calibrated to your games.

---

## Quick Start

### Option 1: Download Standalone `SHECC.exe` (Windows)
Grab the latest `SHECC.exe` from the repository **Releases** page and double-click to play—no Python or compiler installation required.

### Option 2: Run From Source (Windows / PowerShell)
```powershell
# 1. Install Python dependencies
pip install -r tools/requirements.txt

# 2. Compile the C++20 UCI engine
g++ -std=c++20 -O3 -march=native -Iengine/src engine/src/*.cpp -o chess_clone.exe

# 3. Verify move generation (14/14 Perft cases)
.\chess_clone.exe --perft

# 4. Launch SHECC
python tools/chess_ui.py
```

### Build Single-File `SHECC.exe`
```powershell
pip install pyinstaller
.\build_exe.bat
```

---

## Customizing With Your Own Chess.com Games

Fetch games for your own usernames and rebuild your profile from CLI:

```powershell
# Fetch all standard games for one or more Chess.com accounts
python tools/fetch_pgns.py --players YourUsername1 YourUsername2 --out data/my_games.pgn

# Rebuild opening book and style profile (optional: --stockfish path\to\stockfish.exe)
python tools/build_profile.py --pgn data/my_games.pgn --targets YourUsername1 YourUsername2 --player-name ptm
```

*(You can also edit tracked accounts and click **Sync Chess.com** directly from the SHECC Home Page.)*

---

## Project Structure

```text
├── engine/src/          # C++20 bitboard chess engine (Magic bitboards, Zobrist, TT, Multi-PV, UCI)
├── tools/
│   ├── chess_ui.py      # SHECC desktop UI (Tkinter + Pillow + python-chess)
│   ├── chess_db.py      # Incremental compressed game DB, dedup, weighted profiler & Chess.com sync
│   ├── fetch_pgns.py    # Standalone Chess.com PGN archive fetcher
│   ├── build_profile.py # CLI PGN-to-profile generator
│   └── generate_pieces.py # Renders anti-aliased Staunton piece PNGs
├── assets/pieces/       # 12 RGBA piece sprites (wP..bK)
├── data/                # opening_book.tsv, style_profile.json, db_state.json.gz
├── CMakeLists.txt       # CMake build config for engine
├── build_exe.bat        # One-click single-file SHECC.exe builder
└── launch_ui.bat        # Launch SHECC from source
```

---

## Fair Play Notice
SHECC and `ptm` are built for **offline play, analysis, and local training**. Do not use any chess engine or bot against human opponents on Chess.com or other platforms where external assistance is prohibited.

## License
[MIT](LICENSE)
