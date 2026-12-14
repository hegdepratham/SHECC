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
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

USER_AGENT = "chess_clone/1.0 (personal chess style bot)"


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


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Fetch Chess.com PGNs for your own accounts and/or via friends' archives."
    )
    parser.add_argument(
        "--players",
        nargs="*",
        default=[],
        help="Usernames whose ENTIRE standard chess history should be downloaded.",
    )
    parser.add_argument(
        "--friends",
        nargs="*",
        default=[],
        help="Friend usernames whose archives should be filtered for --targets.",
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

    if not args.players and not args.friends:
        parser.error("Provide at least one username via --players or --friends.")
    if args.friends and not args.targets:
        parser.error("--targets is required when using --friends.")

    allowed_tc = set(args.time_classes) if args.time_classes else None
    seen_urls: set[str] = set()
    all_pgns: list[str] = []

    for player in args.players:
        pgns = fetch_archives(player, None, allowed_tc, seen_urls, args.delay)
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
