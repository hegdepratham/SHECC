# SHECC — Digital Chess Twin (`ptm`), Desktop Studio & Mobile Arena

![C++20](https://img.shields.io/badge/Engine-C%2B%2B20%20Bitboards-blue)
![Python](https://img.shields.io/badge/Desktop%20%26%20Server-Python%203.12%2B-green)
![Flutter](https://img.shields.io/badge/Mobile-Flutter%20APK-02569B)
![FastAPI](https://img.shields.io/badge/Realtime-FastAPI%20%2B%20WebSocket-009688)
![License](https://img.shields.io/badge/License-MIT-lightgrey)

**SHECC** is an end-to-end chess platform built around **`ptm`**, a custom C++20 UCI chess engine and calibrated Digital Chess Twin trained on real **Chess.com + Lichess** games. It ships as:
1. **`Shecc.exe`** — Standalone Windows Desktop Studio (Obsidian UI, local analysis, board editor, `ptm` training & DNA dashboard).
2. **`Shecc_Mobile.apk` (`v3.4.1`, 19.9 MB `arm64-v8a`)** — Offline-first Android app with bundled **Stockfish 13 NNUE** (~3450 Elo offline Analysis & Game Review), **Online 1v1**, friend challenges, live spectatorship, `200→2700` bots, read-only `ptm` bots, and personal mistake puzzles.
3. **FastAPI + WebSocket Backend (`server/`)** — Containerized API powering auth, matchmaking, anti-inflation Elo, head-to-head stats, admin user CRUD, version gating (`HTTP 426`), and stateless bot inference.

---

## Features

### Desktop Studio (`Shecc.exe`)
- **2-Tab Studio Workspace (`Play` + `ptm`):** Responsive, minimizable Tkinter/Pillow desktop UI with switchable board palettes.
- **Modes on `Play`:**
  - **Play vs `ptm` Twin / Stronger Self:** Play against your personalized Chess.com + Lichess repertoire, human accuracy profile, and advantage-consolidation guardrails.
  - **Analysis Board:** Live evaluation bar across all moves, best-move arrows, right-click square annotations, SAN move navigation, and FEN import/export.
  - **Board Editor:** Freely place/erase pieces, configure turn/castling rights, and jump directly into Analysis or Bot play.
  - **Fix My Mistakes:** Interactive puzzle trainer generated from blunders in your recent Chess.com and Lichess games.
  - **Offline Pass & Play:** Local two-player board with auto-flip and Chess.com draw/termination rules.
- **Profile, Sync & Calibration on `ptm`:**
  - **One-Click Incremental Sync:** Fetches new games from Chess.com and Lichess (`hptm9`) with SHA1 deduplication, **150-day recency decay**, and a strict **`<= 10%` friend-influence cap**.
  - **Quick Feedback Loop & DNA Stats:** Log feedback (`Like Me`, `Strong`, `Weak`, `Blunder`) and view Clone Fidelity (`Top-1` / `Top-3`) alongside live move rationale (`memory_explain.py`).

### Mobile App (`Shecc_Mobile.apk` — `v3.4.1`) & Multiplayer Server (`server/`)
- **On-Device Stockfish 13 NNUE (~3450 Elo):** Bundled `libstockfish.so` (`1.0 MB` stripped `arm64-v8a`) + `nn-62ef826d1a6d.nnue` powers fully offline **Analysis Board** and **Game Review** with zero server `502` timeouts.
- **Dedicated Game Report:** Chess.com-style report screen with **Eval Graph**, **Key Moments**, move classifications (`Brilliant`, `Great`, `Best`, `Excellent`, `Good`, `Inaccuracy`, `Mistake`, `Miss`, `Blunder`), on-board badges, tap-to-jump moves, and navigation buttons directly below the board.
- **Offline-First 4-Tab Layout (`Home`, `Play`, `Tools`, `Account`):** Royal Indian Chess UI theme (preserving classic `Midnight` board squares by default) with a **Board Theme Picker** (`Midnight`, `Royal Rosewood`, `Tournament B&W`), **split-screen** NavigationRail & side-by-side board, **One-Hand Mode**, **Move Haptics** toggle, captured pieces & material counter, and low-time crimson clock (`<20s`).
- **Online 1v1 (`1+0`, `3+0`, `3+2`, `10+0`) & Social:** Challenge friends directly (with live online indicators) or enter open lobbies with real-time WebSocket clocks, **pre-move queueing**, one-tap **Rematch**, **Copy PGN**, draw offers, resignations, live spectatorship, **Friend Profiles** with history, **Head-to-Head stats**, and **My Openings**.
- **Anti-Inflation Elo & Privacy:** Hard **`400` Elo floor** plus rolling ACPL performance caps. `ptm` Chess DNA, `ptm` mistakes, and `ptm` feedback are strictly **admin-only**; every user gets private `Fix My Mistakes` puzzles from their own games.
- **FireRed-Lean Optimizations:** `Hash=16` MB, automatic `stop()` cleanup of `libstockfish.so` on screen dispose/app background, paused `HomeShell` 15s polling when backgrounded, R8 minify/shrink, removed unused `cupertino_icons`, and `--split-per-abi --obfuscate` (**19.9 MB** `arm64-v8a` APK).
- **Admin, Auth & Security Hardening:** Admin user CRUD (`/admin/users`), **30-day rolling sessions** with Remember Me, hidden backend URL, confirmed logout, copyable error dialogs, **force-update version gate** (`GET /app/version` / `HTTP 426` enforcing `>= 3.4.1`), `PBKDF2-SHA256` (`310,000` iterations), Email OTP signup/recovery (or instant auto-verify mode), JWT `token_version` revocation, Pillow EXIF-stripped PFP uploads, rate limiting, and encrypted mobile token storage (`flutter_secure_storage`).

---

## How the `ptm` Digital Chess Twin Works

1. **Opening Repertoire Memory (`data/opening_book.tsv`):** In the first 24 plies, `ptm` probes Zobrist-indexed four-field FENs from recent Chess.com and Lichess games, weighting recent games higher while capping friend styles at `<= 10%`.
2. **Context-Calibrated Policy (`tools/move_selector.py`, `tools/context_model.py`):** Blends human move-feature log-probabilities, book frequency, and centipawn evaluation normalized with temperature `tau_cp`.
3. **Advantage-Consolidation & Queen-Hang Guardrails:** Prevents sudden late-game collapses when ahead or in endgames while preserving natural human inaccuracies.
4. **Evidence-Grounded Rationale (`tools/memory_explain.py`):** Traces bot recommendations back to exact historical game counts, candidate probabilities, and centipawn deltas rather than synthetic explanations.

---

## Quick Start

### Option 1: Download Prebuilt Binaries
Grab **`Shecc.exe`** (Windows Desktop) and **`Shecc_Mobile.apk`** (Android) directly from the [GitHub Releases](https://github.com/hegdepratham/SHECC/releases) page.

### Option 2: Run Desktop & Tests From Source (Windows / PowerShell)
```powershell
# 1. Install Python dependencies
pip install -r tools/requirements.txt -r server/requirements.txt

# 2. Compile the C++20 UCI engine
g++ -std=c++20 -O3 -march=native -Iengine/src engine/src/*.cpp -o chess_clone.exe

# 3. Verify move generation (14/14 Perft cases) and Python/Server test suites (35 tests)
.\chess_clone.exe --perft
pytest tests/ server/tests/ -v

# 4. Launch Desktop Studio
python tools/chess_ui.py
```

### Build Releases Locally
```powershell
# Single-file Windows Shecc.exe
pip install pyinstaller
.\build_exe.bat

# Android release APK (arm64-v8a only — bundles libstockfish.so)
cd mobile
flutter pub get
flutter analyze --no-fatal-infos
flutter test
flutter build apk --release --split-per-abi --obfuscate --split-debug-info=build/symbols
# Upload build/app/outputs/flutter-apk/app-arm64-v8a-release.apk as Shecc_Mobile.apk
```

### Server Deployment
The FastAPI + WebSocket backend packages the C++20 engine and Python runtime inside [Dockerfile](Dockerfile). See [DEPLOY_FREE.md](DEPLOY_FREE.md) for free-tier cloud setup (Render + SMTP email OTP).

---

## Project Structure

```text
├── engine/src/              # C++20 bitboard UCI engine (magic bitboards, Zobrist, TT, Multi-PV)
├── tools/
│   ├── chess_ui.py          # SHECC Desktop Studio UI (Play + ptm tabs, Analysis, Editor, Puzzles)
│   ├── chess_db.py          # Incremental compressed DB, SHA1 dedup, recency & friend-cap weighting
│   ├── fetch_pgns.py        # Chess.com & Lichess PGN archive fetcher
│   ├── build_profile.py     # PGN-to-book & style_profile generator
│   ├── move_selector.py     # Calibrated selector with consolidation guardrails & mistake imitation
│   ├── context_model.py     # 17-feature positional context & mistake fingerprinting
│   ├── memory_explain.py    # Position-memory & move rationale tracer
│   ├── feedback_calibrator.py # Online feedback calibration & pacing adjustments
│   ├── mistake_trainer.py   # Recent blunder puzzle miner & grader
│   ├── evaluate_clone.py    # Held-out move-imitation fidelity evaluator
│   └── profile_lifecycle.py # Schema migration, rollback, backup & drift gates
├── server/                  # FastAPI + SQLAlchemy + WebSocket 1v1, matchmaking, bots & game review
├── mobile/                  # Flutter Android app (Online 1v1, DNA card, Analysis, Puzzles, Secure JWT)
├── tests/ & server/tests/   # Automated pytest suites for twin fidelity, guardrails, auth & 1v1
├── .github/workflows/ci.yml # Automated CI (C++20 Perft, pytest & Flutter analyze/test)
├── Dockerfile               # Production container build for Render / Docker hosts
├── CHANGELOG.md             # Release history
└── build_exe.bat            # One-click single-file Shecc.exe builder
```

---

## Fair Play Notice
SHECC and `ptm` are built for **offline training, personal game review, and consenting online matches inside the SHECC arena**. Do not use engines or bots on Chess.com, Lichess, or other platforms where external assistance is prohibited.

## License
[MIT](LICENSE) | See [CHANGELOG.md](CHANGELOG.md) for release notes.
