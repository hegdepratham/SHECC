#!/usr/bin/env python3
"""
profile_history.py - Phase 5 Profile Comparison, Export/Import & Change History.

Manages traceable snapshots in data/profile_history/, computes numeric and
confidence deltas between profile versions, and validates profile bundles.
"""

import json
from datetime import datetime, timezone
from pathlib import Path

COMPARE_NUMERIC_KEYS = (
    "games_analyzed",
    "historical_games",
    "local_shecc_games",
    "raw_moves_analyzed",
    "book_positions",
    "aggression",
    "trade_bias",
    "castling_bonus",
    "knight_bias",
    "bishop_bias",
    "pawn_advance",
    "avg_rating",
    "estimated_acpl",
    "temperature",
    "search_depth_cap",
)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def record_profile_snapshot(
    style_profile: dict,
    history_dir: Path,
    reason: str = "update",
    book_entries: int | None = None,
) -> dict:
    """Persist an immutable JSON snapshot and append an entry to changelog.jsonl."""
    history_dir.mkdir(parents=True, exist_ok=True)
    ts = _utc_now_iso()
    ts_slug = ts.replace(":", "").replace("-", "")
    ver = int(style_profile.get("schema_version", style_profile.get("style_version", 1)))
    snapshot_name = f"snapshot_v{ver}_{ts_slug}.json"
    snapshot_path = history_dir / snapshot_name

    # Guarantee unique filename when recording rapid snapshots in same second
    seq = 1
    while snapshot_path.exists():
        snapshot_name = f"snapshot_v{ver}_{ts_slug}_{seq}.json"
        snapshot_path = history_dir / snapshot_name
        seq += 1

    payload = dict(style_profile)
    if book_entries is not None:
        payload["book_positions"] = int(book_entries)
    snapshot_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")

    entry = {
        "timestamp_utc": ts,
        "reason": reason,
        "snapshot_file": snapshot_name,
        "player_name": style_profile.get("player_name", "ptm"),
        "style_version": ver,
        "games_analyzed": int(style_profile.get("games_analyzed", 0)),
        "local_shecc_games": int(style_profile.get("local_shecc_games", style_profile.get("local_games_analyzed", 0))),
        "book_positions": int(payload.get("book_positions", 0)),
        "aggression": style_profile.get("aggression"),
        "trade_bias": style_profile.get("trade_bias"),
        "temperature": style_profile.get("temperature", style_profile.get("temp_cp")),
        "search_depth_cap": style_profile.get("search_depth_cap", style_profile.get("depth_cap")),
    }
    changelog_path = history_dir / "changelog.jsonl"
    with changelog_path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry) + "\n")
    return entry


def list_profile_history(history_dir: Path) -> list[dict]:
    """Return recorded change history entries ordered newest first."""
    changelog_path = history_dir / "changelog.jsonl"
    if not changelog_path.exists():
        return []
    rows: list[dict] = []
    for line in changelog_path.read_text(encoding="utf-8").splitlines():
        s = line.strip()
        if not s:
            continue
        try:
            rows.append(json.loads(s))
        except Exception:
            continue
    rows.reverse()
    return rows


def load_snapshot_profile(history_dir: Path, snapshot_file: str) -> dict | None:
    p = history_dir / snapshot_file
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return None


def compare_profiles(baseline: dict, candidate: dict) -> dict:
    """Compute traceable numeric, trait-confidence, and metadata diffs between two profiles."""
    metric_diffs: dict[str, dict] = {}
    for k in COMPARE_NUMERIC_KEYS:
        va = baseline.get(k)
        vb = candidate.get(k)
        if va is None and vb is None:
            continue
        delta = None
        if isinstance(va, (int, float)) and isinstance(vb, (int, float)):
            delta = round(float(vb) - float(va), 4)
        metric_diffs[k] = {"before": va, "after": vb, "delta": delta}

    conf_a = baseline.get("traits_confidence", {})
    conf_b = candidate.get("traits_confidence", {})
    trait_diffs: dict[str, dict] = {}
    for tname in sorted(set(conf_a.keys()) | set(conf_b.keys())):
        ta = conf_a.get(tname, {})
        tb = conf_b.get(tname, {})
        sa = int(ta.get("sample_count", 0)) if isinstance(ta, dict) else 0
        sb = int(tb.get("sample_count", 0)) if isinstance(tb, dict) else 0
        trait_diffs[tname] = {
            "before_value": ta.get("value") if isinstance(ta, dict) else None,
            "after_value": tb.get("value") if isinstance(tb, dict) else None,
            "before_samples": sa,
            "after_samples": sb,
            "delta_samples": sb - sa,
            "before_level": ta.get("confidence_level", "none") if isinstance(ta, dict) else "none",
            "after_level": tb.get("confidence_level", "none") if isinstance(tb, dict) else "none",
        }

    return {
        "before_player": baseline.get("player_name", "unknown"),
        "after_player": candidate.get("player_name", "unknown"),
        "before_version": baseline.get("schema_version", baseline.get("style_version", 1)),
        "after_version": candidate.get("schema_version", candidate.get("style_version", 1)),
        "include_local_before": bool(baseline.get("include_local_games", False)),
        "include_local_after": bool(candidate.get("include_local_games", False)),
        "metrics": metric_diffs,
        "traits_confidence": trait_diffs,
    }


def format_profile_diff(diff: dict) -> str:
    lines: list[str] = [
        f"Profile Comparison: {diff['before_player']} (v{diff['before_version']}, local={diff['include_local_before']}) -> "
        f"{diff['after_player']} (v{diff['after_version']}, local={diff['include_local_after']})",
        "",
        "Metric Deltas:",
    ]
    for k, row in diff["metrics"].items():
        d_str = f"{row['delta']:+g}" if row["delta"] is not None else "n/a"
        lines.append(f"  {k:<22}: {row['before']} -> {row['after']}  ({d_str})")

    if diff["traits_confidence"]:
        lines.append("")
        lines.append("Trait Sample & Confidence Changes:")
        for tname, td in diff["traits_confidence"].items():
            lines.append(
                f"  {tname:<22}: {td['before_value']} (n={td['before_samples']}, {td['before_level']}) -> "
                f"{td['after_value']} (n={td['after_samples']}, {td['after_level']})"
            )
    return "\n".join(lines)


def _read_book_tsv_lines(book_path: Path) -> list[str]:
    if not book_path.exists():
        return []
    out: list[str] = []
    for line in book_path.read_text(encoding="utf-8", errors="ignore").splitlines():
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        if len(s.split("\t")) == 3:
            out.append(s)
    return out


def export_profile_bundle(
    style_path: Path,
    book_path: Path,
    out_path: Path,
    history_dir: Path | None = None,
) -> dict:
    """Export style_profile.json + opening_book.tsv into a portable validated bundle."""
    style = json.loads(style_path.read_text(encoding="utf-8"))
    book_rows = _read_book_tsv_lines(book_path)

    bundle = {
        "bundle_format": "shecc_profile_bundle_v1",
        "exported_utc": _utc_now_iso(),
        "style_profile": style,
        "opening_book_rows": book_rows,
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(bundle, indent=2) + "\n", encoding="utf-8")

    if history_dir is not None:
        record_profile_snapshot(style, history_dir, reason="export_bundle", book_entries=len(book_rows))

    return {
        "bundle_path": str(out_path),
        "player_name": style.get("player_name", "ptm"),
        "games_analyzed": int(style.get("games_analyzed", 0)),
        "book_entries": len(book_rows),
    }


def parse_and_validate_bundle(bundle_path: Path) -> dict:
    """Load and validate an exported profile bundle without modifying active files."""
    data = json.loads(bundle_path.read_text(encoding="utf-8"))
    if data.get("bundle_format") != "shecc_profile_bundle_v1":
        raise ValueError("Unsupported bundle format")
    style = data.get("style_profile")
    rows = data.get("opening_book_rows")
    if not isinstance(style, dict) or "player_name" not in style:
        raise ValueError("Bundle missing valid style_profile")
    if not isinstance(rows, list):
        raise ValueError("Bundle missing opening_book_rows list")
    for r in rows[:20]:
        if not isinstance(r, str) or len(r.split("\t")) != 3:
            raise ValueError("Malformed opening book row in bundle")
    return data


def apply_imported_bundle(
    bundle_data: dict,
    target_style_path: Path,
    target_book_path: Path,
    history_dir: Path | None = None,
) -> dict:
    """Apply a validated bundle to target style/book paths, recording pre/post snapshots."""
    if history_dir is not None and target_style_path.exists():
        try:
            prev = json.loads(target_style_path.read_text(encoding="utf-8"))
            record_profile_snapshot(prev, history_dir, reason="pre_import_backup")
        except Exception:
            pass

    style = bundle_data["style_profile"]
    rows = bundle_data["opening_book_rows"]

    target_style_path.parent.mkdir(parents=True, exist_ok=True)
    target_style_path.write_text(json.dumps(style, indent=2) + "\n", encoding="utf-8")

    target_book_path.parent.mkdir(parents=True, exist_ok=True)
    book_text = "\n".join(["# fen4\tuci_move\tcount", *rows]) + "\n"
    target_book_path.write_text(book_text, encoding="utf-8")

    if history_dir is not None:
        record_profile_snapshot(style, history_dir, reason="import_bundle", book_entries=len(rows))

    return {
        "player_name": style.get("player_name", "ptm"),
        "games_analyzed": int(style.get("games_analyzed", 0)),
        "book_entries": len(rows),
    }
