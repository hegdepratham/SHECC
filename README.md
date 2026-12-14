# SHECC (`ptm` Chess Clone Engine)

A standalone C++20 UCI chess engine (`chess_clone`) and Chess.com-styled desktop app (**SHECC**) featuring your personalized **`ptm`** clone bot, 2-Player pass-and-play board, live Analysis board, Board Editor, and automatic Chess.com / local game syncing.

## Features
- **Home Page & 4 Modes:** Play vs `ptm` Bot, 2 Players (Pass & Play), Analysis Board, and Board Editor (place/remove any piece freely).
- **C++20 Bitboard Engine:** Magic bitboards, Zobrist hashing, Alpha-Beta + Quiescence search, Transposition Table, Multi-PV + Softmax sampling, and full UCI protocol.
- **Personalized `ptm` Clone:** Weighted `3:1` toward your Chess.com accounts (`Hegdeptm`, `hptm9`, `yourancestor9th`, `payptm`) over `wemetbychance_hi`, with a 20,315-position opening book and style profile.
- **Auto-Sync & Dedup:** Matches played in SHECC auto-sync into `data/db_state.json.gz`, plus one-click live Chess.com syncing.

## Run from Source
```powershell
pip install -r tools/requirements.txt
g++ -std=c++20 -O3 -march=native -Iengine/src engine/src/*.cpp -o chess_clone.exe
python tools/generate_pieces.py
python tools/chess_ui.py
```

## Build Standalone `SHECC.exe`
```powershell
.\build_exe.bat
```
