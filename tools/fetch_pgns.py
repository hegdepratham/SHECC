#!/usr/bin/env python3
"""
fetch_pgns.py - Download standard Chess.com games for your accounts and/or friends.

Examples:
    # Fetch ALL games played by these accounts (against anyone):
    python tools/fetch_pgns.py --players Hegdeptm hptm9 yourancestor9th wemetbychance_hi --out data/my_games.pgn

    # Or scan friends' archives filtering for specific target usernames:
    python tools/fetch_pgns.py --friends friend1 --targets Hegdeptm hptm9 --out data/my_games.pgn
"""

import argparse
import io
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import chess.pgn

USER_AGENT = "chess_clone/2.0 (personal chess style bot)"


def get_json(url: str) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))


def fetch_archives(
    username: str,
    filter_targets_lower: set[str] | None,
    allowed_time_classes: set[str] | None,
    seen_urls: set[str],
    delay: float = 0.15,
) -> list[str]:
    archives_url = f"https://api.chess.com/pub/player/{username.lower()}/games/archives"
    try:
        data = get_json(archives_url)
    except urllib.error.HTTPError as e:
        print(f"[WARN] Could not fetch archives for '{username}': HTTP {e.code}", file=sys.stderr)
        return []
    except Exception as e:
        print(f"[WARN] Could not fetch archives for '{username}': {e}", file=sys.stderr)
        return []

    archives = data.get("archives", [])
    print(f"[INFO] {username}: found {len(archives)} monthly archives")

    matched_pgns: list[str] = []
    for idx, month_url in enumerate(archives, 1):
        try:
            month_data = get_json(month_url)
        except Exception as e:
            print(f"[WARN] Skipping {month_url}: {e}", file=sys.stderr)
            continue

        for g in month_data.get("games", []):
            if g.get("rules") != "chess":
                continue
            if allowed_time_classes and g.get("time_class") not in allowed_time_classes:
                continue

            if filter_targets_lower is not None:
                white_user = g.get("white", {}).get("username", "").lower()
                black_user = g.get("black", {}).get("username", "").lower()
                if white_user not in filter_targets_lower and black_user not in filter_targets_lower:
                    continue

            url = g.get("url", "")
            if url and url in seen_urls:
                continue
            if url:
                seen_urls.add(url)

            pgn = g.get("pgn", "").strip()
            if pgn:
                matched_pgns.append(pgn)

        if idx % 5 == 0 or idx == len(archives):
            print(f"       {username}: {idx}/{len(archives)} archives -> {len(matched_pgns)} new games")
        time.sleep(delay)

    return matched_pgns


def fetch_lichess_games(
    username: str,
    filter_targets_lower: set[str] | None = None,
    allowed_perf_types: set[str] | None = None,
    since_ms: int | None = None,
    max_games: int | None = None,
    seen_urls: set[str] | None = None,
) -> tuple[list[str], int | None]:
    """Fetch standard chess PGNs from Lichess public API for a user."""
    perfs = ",".join(sorted(allowed_perf_types)) if allowed_perf_types else "bullet,blitz,rapid,classical"
    url = (
        f"https://lichess.org/api/games/user/{username.strip()}"
        f"?pgnInJson=false&clocks=true&evals=false&opening=true&perfType={perfs}"
    )
    if since_ms is not None and since_ms > 0:
        url += f"&since={int(since_ms)}"
    if max_games is not None and max_games > 0:
        url += f"&max={int(max_games)}"

    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "application/x-chess-pgn",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=35) as resp:
            raw_pgn = resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as e:
        print(f"[WARN] Could not fetch Lichess games for '{username}': HTTP {e.code}", file=sys.stderr)
        return [], since_ms
    except Exception as e:
        print(f"[WARN] Could not fetch Lichess games for '{username}': {e}", file=sys.stderr)
        return [], since_ms

    matched_pgns: list[str] = []
    latest_ms = since_ms
    stream = io.StringIO(raw_pgn)
    seen = seen_urls if seen_urls is not None else set()

    while True:
        try:
            game = chess.pgn.read_game(stream)
        except Exception:
            continue
        if game is None:
            break

        variant = game.headers.get("Variant", "Standard").strip().lower()
        if variant not in ("", "standard"):
            continue

        if filter_targets_lower is not None:
            w = game.headers.get("White", "").strip().lower()
            b = game.headers.get("Black", "").strip().lower()
            if w not in filter_targets_lower and b not in filter_targets_lower:
                continue

        site = game.headers.get("Site", "").strip()
        if site and site in seen:
            continue
        if site:
            seen.add(site)

        utc_d = game.headers.get("UTCDate", "").strip()
        utc_t = game.headers.get("UTCTime", "00:00:00").strip()
        if utc_d and "?" not in utc_d:
            try:
                from datetime import datetime, timezone
                dt = datetime.strptime(f"{utc_d} {utc_t}", "%Y.%m.%d %H:%M:%S").replace(tzinfo=timezone.utc)
                ts_ms = int(dt.timestamp() * 1000) + 1000
                if latest_ms is None or ts_ms > latest_ms:
                    latest_ms = ts_ms
            except ValueError:
                pass

        exporter = chess.pgn.StringExporter(headers=True, variations=False, comments=True)
        matched_pgns.append(game.accept(exporter).strip())

    print(f"[INFO] Lichess ({username}): fetched {len(matched_pgns)} standard games")
    return matched_pgns, latest_ms


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Fetch Chess.com & Lichess PGNs for your accounts and/or friends."
    )
    parser.add_argument(
        "--players",
        nargs="*",
        default=[],
        help="Chess.com usernames whose ENTIRE standard chess history should be downloaded.",
    )
    parser.add_argument(
        "--lichess-players",
        nargs="*",
        default=[],
        help="Lichess usernames whose standard chess history should be downloaded.",
    )
    parser.add_argument(
        "--friends",
        nargs="*",
        default=[],
        help="Friend Chess.com usernames whose archives should be filtered for --targets.",
    )
    parser.add_argument(
        "--targets",
        nargs="*",
        default=[],
        help="Your username(s) to filter when scanning --friends.",
    )
    parser.add_argument(
        "--time-classes",
        nargs="*",
        default=None,
        choices=["bullet", "blitz", "rapid", "daily"],
        help="Optional filter for time controls (default: all standard chess).",
    )
    parser.add_argument(
        "--out",
        default="data/my_games.pgn",
        help="Output PGN file path (default: data/my_games.pgn).",
    )
    parser.add_argument(
        "--delay",
        type=float,
        default=0.15,
        help="Delay in seconds between archive requests (default: 0.15).",
    )
    args = parser.parse_args()

    if not args.players and not args.friends and not args.lichess_players:
        parser.error("Provide at least one username via --players, --lichess-players, or --friends.")
    if args.friends and not args.targets:
        parser.error("--targets is required when using --friends.")

    allowed_tc = set(args.time_classes) if args.time_classes else None
    seen_urls: set[str] = set()
    all_pgns: list[str] = []

    for player in args.players:
        pgns = fetch_archives(player, None, allowed_tc, seen_urls, args.delay)
        all_pgns.extend(pgns)

    for l_player in args.lichess_players:
        pgns, _ = fetch_lichess_games(l_player, None, None, None, None, seen_urls)
        all_pgns.extend(pgns)

    if args.friends:
        targets_lower = {t.lower() for t in args.targets}
        for friend in args.friends:
            pgns = fetch_archives(friend, targets_lower, allowed_tc, seen_urls, args.delay)
            all_pgns.extend(pgns)

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("\n\n".join(all_pgns) + ("\n" if all_pgns else ""), encoding="utf-8")

    print(f"\n[DONE] Saved {len(all_pgns)} unique games to {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
