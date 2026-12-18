# Changelog

All notable changes to **Shecc** are documented in this file.

## [v3.1.0] - 2026-12-18
### Added
- **Live Bot Rationale Strip**: Displays why `ptm` picked its move inline beneath Eval (book hits, candidate ranking, guardrail status, and think time).
- **Clone Fidelity Badge**: Surfaces held-out move match accuracy (`evaluate_clone.py`) visually in Tab 2 alongside refreshed Lichess + Chess.com benchmarks.
- **"Fix My Mistakes" Personal Puzzle Trainer**: Builds puzzles from your own historical blunders (`>= 150 cp` drops) in `data/my_games.pgn` so you can drill real mistakes you missed.
- **GitHub Actions CI**: Automated workflow running C++ engine build + `--perft`, `pytest tests/ server/tests/`, and `flutter analyze` + `flutter test`.

### Fixed & Changed
- Rebalanced `PersonalityMoveSelector` quality vs style weights and added an advantage/endgame consolidation guardrail (`105–125 cp` cap) + MultiPV-10 outside-pool blocking so winning positions aren't thrown into checkmate.
- Made desktop window sizing screen-adaptive (`minsize 820x520`) with smooth Windows minimize/restore redraw guards and `F11` fullscreen toggle.
- Removed duplicate `server/Dockerfile`, tightened upload permissions in root `Dockerfile` (`775`), cleaned `DEPLOY_FREE.md` paths, and ignored runtime `data/feedback_state.json`.

## [v3.0.0] - 2026-12-18
- Added Lichess (`hptm9`) incremental sync, 150-day recency decay, strict `<= 10%` cap on `wemetbychance_hi`, closed-loop ACPL feedback calibrator, natural human think pacing, and redesigned visual 2-tab Studio UI (removing 1v1 from desktop).

## [v2.0.0] - 2026-12-15
- Added custom Shecc icon, renamed app and binaries to `Shecc.exe` / `Shecc_Mobile.apk`, added FastAPI multiplayer backend, Email OTP auth, bot ladder (200–2700), and Flutter mobile client.

## [v1.0.0] - 2026-12-13
- Initial release of the `ptm` C++20 bitboard chess engine, Chess.com profile builder, and Tkinter studio UI.
