# Changelog

All notable changes to **Shecc** are documented in this file.

## [v3.4.1] - 2026-12-27
### Added
- **On-Device Stockfish 13 NNUE (~3450 Elo)**: Bundled stripped `arm64-v8a` `libstockfish.so` (`1.0 MB`) + `nn-62ef826d1a6d.nnue` (`20.0 MB` raw / `11.2 MB` compressed) for fully offline Analysis Board and Game Review with zero server `502` timeouts.
- **Game Report & Analysis Upgrades**: Dedicated `GameReportScreen` with Eval Graph, Key Moments, tap-to-jump moves, on-board badges, and move navigation buttons directly below the board.
- **Gameplay & Social Polish**: `1+0` Bullet and `3+2` Blitz increment clocks, one-tap Rematch, Copy PGN, captured pieces & material counter, low-time crimson clock (`<20s`), Move Haptics toggle, Board Theme Picker (`Midnight` default, `Royal Rosewood`, `Tournament B&W`), Friend Head-to-Head (`GET /users/{username}/h2h`), `My Openings` (`GET /me/openings`), and copyable error dialogs.
- **Force-Update Version Gate**: Server `GET /app/version` and `HTTP 426` enforcement (`min_app_version = 3.4.1`).

### Optimized
- **FireRed-Lean Build (`19.9 MB` `arm64-v8a` APK)**: `Hash=16` MB, automatic `stop()` cleanup of `libstockfish.so` on screen dispose and `MainActivity.onStop()`, `WidgetsBindingObserver` pausing `HomeShell` 15s polling when backgrounded, removed unused `cupertino_icons`, R8 `isMinifyEnabled`/`isShrinkResources`, and `--split-per-abi --obfuscate --split-debug-info=build/symbols`.

## [v3.3.0] - 2026-12-26
### Added
- **Royal Indian Chess UI Theme**: Redesigned app chrome while preserving the classic `Midnight` board palette by default.
- **Friend Profiles & Rolling Sessions**: View friend profiles and game history (`GET /users/{username}/games`), plus 30-day rolling JWT sessions (`POST /auth/refresh`).
- **Privacy & Tab Cleanup**: Locked `ptm` DNA, `ptm` mistakes, and `ptm` feedback strictly to admin `ptm`; added private per-user `GET /me/mistakes`; de-duplicated the 4-tab layout (`Home`, `Play`, `Tools`, `Account`); and removed synthetic `ptm` quote counts.

## [v3.2.0] - 2026-12-20
### Added
- **Admin User CRUD**: `/admin/users` endpoints and UI for adding, editing, resetting passwords, and deleting users.
- **Offline-First Mobile Experience**: Remember Me + persistent session, hidden backend URL, confirmed logout, split-screen `NavigationRail` & side-by-side board, One-Hand Mode, and pre-move queueing & auto-execution.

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
