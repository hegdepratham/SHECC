#!/usr/bin/env python3
"""
profile_lifecycle.py - Phase 6 Isolated Multi-Player Profiles, Consent,
Backup/Export/Deletion, Drift Monitoring, Shadow Evaluation & Rollback.
"""

import json
import re
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

import chess

_TOOLS_DIR = str(Path(__file__).resolve().parent)
if _TOOLS_DIR not in sys.path:
    sys.path.insert(0, _TOOLS_DIR)

from chess_db import ChessProfileDB, four_field_fen  # noqa: E402
from context_model import extract_context_move_features  # noqa: E402
from evaluate_clone import (  # noqa: E402
    build_train_book,
    evaluate_policy_on_games,
    extract_move_features,
    fit_lightweight_policy,
    load_game_samples,
    softmax_probs,
    split_games,
)
from profile_history import (  # noqa: E402
    export_profile_bundle,
    list_profile_history,
    load_snapshot_profile,
    record_profile_snapshot,
)

DEFAULT_DRIFT_TOLERANCES = {
    "aggression": 0.20,
    "trade_bias": 0.25,
    "castling_bonus": 0.20,
    "temperature": 12.0,
    "estimated_acpl": 15.0,
}


class ConsentRequiredError(PermissionError):
    """Raised when an operation attempts to access or ingest data without explicit consent."""


class ProfileNotFoundError(FileNotFoundError):
    """Raised when referencing a profile ID that does not exist."""


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _sanitize_profile_id(raw_id: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9_-]+", "_", raw_id.strip().lower()).strip("_")
    if not slug:
        raise ValueError("Profile ID must contain alphanumeric characters.")
    return slug


def detect_profile_drift(
    baseline_style: dict,
    candidate_style: dict,
    tolerances: dict[str, float] | None = None,
) -> dict:
    """
    Monitor numeric trait drift and data-leakage risk between active and candidate profiles.
    Severity: 'none', 'moderate', or 'high'.
    """
    tols = dict(DEFAULT_DRIFT_TOLERANCES)
    if tolerances:
        tols.update(tolerances)

    flags: list[dict] = []
    for key, tol in tols.items():
        va = baseline_style.get(key)
        vb = candidate_style.get(key)
        if not isinstance(va, (int, float)) or not isinstance(vb, (int, float)):
            continue
        delta = round(float(vb) - float(va), 4)
        abs_d = abs(delta)
        if abs_d >= tol:
            sev = "high" if abs_d >= tol * 1.75 else "moderate"
            flags.append({
                "metric": key,
                "baseline": va,
                "candidate": vb,
                "delta": delta,
                "tolerance": tol,
                "severity": sev,
            })

    if (not bool(baseline_style.get("include_local_games", False))) and bool(candidate_style.get("include_local_games", False)):
        flags.append({
            "metric": "include_local_games",
            "baseline": False,
            "candidate": True,
            "delta": None,
            "tolerance": 0,
            "severity": "moderate",
        })

    if any(f["severity"] == "high" for f in flags):
        overall_sev = "high"
    elif flags:
        overall_sev = "moderate"
    else:
        overall_sev = "none"

    summary = (
        f"Drift {overall_sev}: {len(flags)} threshold alert(s) ("
        + ", ".join(f"{f['metric']} delta={f['delta']}" for f in flags)
        + ")"
        if flags
        else "Drift none: all tracked style and calibration metrics within tolerance."
    )
    return {
        "drift_detected": bool(flags),
        "severity": overall_sev,
        "flags": flags,
        "summary": summary,
    }


def _policy_predictor(weights: list[float], book: dict, book_max_ply: int = 24):
    use_ctx = len(weights) >= 17

    def pred(b: chess.Board, legal: list[chess.Move], ply: int, clk_sec: float | None = None) -> list[float]:
        bc = book.get(four_field_fen(b)) if ply < book_max_ply else None
        feats = extract_move_features(b, legal, bc)
        if use_ctx:
            ctx_f = extract_context_move_features(b, legal, ply, clk_sec)
            feats = [bf + cf for bf, cf in zip(feats, ctx_f)]
        logits = [sum(wi * fi for wi, fi in zip(weights, f)) for f in feats]
        return softmax_probs(logits)

    return pred


def shadow_evaluate_candidate(
    baseline_style: dict,
    candidate_style: dict,
    baseline_book: dict | None = None,
    candidate_book: dict | None = None,
    baseline_weights: list[float] | None = None,
    candidate_weights: list[float] | None = None,
    eval_games: list | None = None,
    pgn_path: Path | None = None,
    targets: list[str] | None = None,
    max_regression_logloss: float = 0.08,
    max_regression_top1: float = 0.02,
    block_on_high_drift: bool = True,
) -> dict:
    """
    Evaluate a candidate profile update before promotion using:
      1. Basic sample & schema sanity checks
      2. Drift check against baseline
      3. Chronological / held-out policy evaluation when games are provided
    """
    drift = detect_profile_drift(baseline_style, candidate_style)
    cand_games = int(candidate_style.get("games_analyzed", 0))

    checks: dict[str, bool] = {
        "has_games": cand_games > 0,
        "valid_temperature": float(candidate_style.get("temperature", 0.0)) > 0.0,
        "drift_acceptable": (drift["severity"] != "high") if block_on_high_drift else True,
        "held_out_non_regressing": True,
    }

    current_metrics: dict | None = None
    candidate_metrics: dict | None = None

    games = list(eval_games) if eval_games is not None else []
    if not games and pgn_path is not None and pgn_path.exists():
        t_list = targets or [candidate_style.get("player_name", "ptm")]
        samples = load_game_samples(pgn_path, t_list, candidate_style.get("weights", {}))
        if len(samples) >= 3:
            train_g, _, test_g = split_games(samples, mode="chrono", seed=42)
            games = test_g or samples
            if baseline_book is None:
                baseline_book = build_train_book(train_g)
            if candidate_book is None:
                candidate_book = build_train_book(train_g)
            if baseline_weights is None and train_g:
                baseline_weights = fit_lightweight_policy(train_g, baseline_book, seed=42, include_context=True)
            if candidate_weights is None and train_g:
                candidate_weights = fit_lightweight_policy(train_g, candidate_book, seed=42, include_context=True)

    if games and baseline_weights is not None and candidate_weights is not None:
        b_book = baseline_book or {}
        c_book = candidate_book or b_book
        cur_ev = evaluate_policy_on_games(games, "current", _policy_predictor(baseline_weights, b_book), pass_clk=True)
        cand_ev = evaluate_policy_on_games(games, "candidate", _policy_predictor(candidate_weights, c_book), pass_clk=True)
        current_metrics = cur_ev["overall"]
        candidate_metrics = cand_ev["overall"]

        top1_delta = round(candidate_metrics["top1_accuracy"] - current_metrics["top1_accuracy"], 4)
        logloss_delta = round(candidate_metrics["log_loss"] - current_metrics["log_loss"], 4)
        checks["held_out_non_regressing"] = (
            top1_delta >= -max_regression_top1 and logloss_delta <= max_regression_logloss
        )

    approved = all(checks.values())
    failed = [k for k, ok in checks.items() if not ok]
    reason = (
        "Candidate approved for promotion."
        if approved
        else "Candidate blocked (" + ", ".join(failed) + ")."
    )
    return {
        "approved": approved,
        "checks": checks,
        "drift": drift,
        "current_metrics": current_metrics,
        "candidate_metrics": candidate_metrics,
        "reason": reason,
    }


def promote_candidate_profile(
    candidate_style: dict,
    candidate_book_text: str,
    target_style_path: Path,
    target_book_path: Path,
    history_dir: Path,
    shadow_result: dict | None = None,
    force: bool = False,
) -> dict:
    """
    Safely promote a candidate profile update only after passing shadow evaluation
    (unless force=True), saving a rollback snapshot beforehand.
    """
    baseline_style: dict = {}
    if target_style_path.exists():
        baseline_style = json.loads(target_style_path.read_text(encoding="utf-8"))

    eval_res = shadow_result or shadow_evaluate_candidate(baseline_style, candidate_style)
    if not eval_res["approved"] and not force:
        return {"promoted": False, "evaluation": eval_res}

    if baseline_style:
        record_profile_snapshot(baseline_style, history_dir, reason="pre_promote_rollback")

    target_style_path.parent.mkdir(parents=True, exist_ok=True)
    target_style_path.write_text(json.dumps(candidate_style, indent=2) + "\n", encoding="utf-8")

    target_book_path.parent.mkdir(parents=True, exist_ok=True)
    target_book_path.write_text(candidate_book_text, encoding="utf-8")

    reason = "promoted_forced" if (force and not eval_res["approved"]) else "promoted_shadow_verified"
    book_entries = sum(
        1 for ln in candidate_book_text.splitlines() if ln.strip() and not ln.startswith("#")
    )
    snap = record_profile_snapshot(candidate_style, history_dir, reason=reason, book_entries=book_entries)
    return {"promoted": True, "evaluation": eval_res, "snapshot": snap}


def rollback_profile(
    target_style_path: Path,
    history_dir: Path,
    snapshot_file: str | None = None,
) -> dict:
    """
    Roll back active style_profile.json to a specified snapshot or the most recent
    pre-update / earlier snapshot in history_dir, backing up the current state first.
    """
    hist = list_profile_history(history_dir)
    if not hist:
        raise FileNotFoundError("No profile history snapshots available for rollback.")

    chosen_file = snapshot_file
    if chosen_file is None:
        # Prefer explicit pre_promote_rollback / pre_import_backup, else second-newest entry
        for h in hist:
            if h["reason"] in ("pre_promote_rollback", "pre_import_backup"):
                chosen_file = h["snapshot_file"]
                break
        if chosen_file is None:
            chosen_file = hist[1]["snapshot_file"] if len(hist) >= 2 else hist[0]["snapshot_file"]

    restored = load_snapshot_profile(history_dir, chosen_file)
    if restored is None:
        raise FileNotFoundError(f"Snapshot file not found or invalid: {chosen_file}")

    if target_style_path.exists():
        try:
            current = json.loads(target_style_path.read_text(encoding="utf-8"))
            record_profile_snapshot(current, history_dir, reason="pre_rollback_backup")
        except Exception:
            pass

    target_style_path.parent.mkdir(parents=True, exist_ok=True)
    target_style_path.write_text(json.dumps(restored, indent=2) + "\n", encoding="utf-8")
    snap = record_profile_snapshot(restored, history_dir, reason=f"rollback_to:{chosen_file}")
    return {
        "rolled_back_to": chosen_file,
        "player_name": restored.get("player_name", "unknown"),
        "games_analyzed": int(restored.get("games_analyzed", 0)),
        "snapshot": snap,
    }


def _new_isolated_db(display_name: str, targets: list[str]) -> ChessProfileDB:
    db = ChessProfileDB(player_name=display_name)
    clean_t = [t.strip() for t in targets if t.strip()]
    db.targets = list(clean_t)
    db.sync_accounts = list(clean_t)
    db.player_weights = {t.lower(): 3 for t in clean_t}
    return db


class ProfileManager:
    """
    Isolated consent-based multi-player profile registry.

    - Root profile 'ptm' maps cleanly to base_data_dir (e.g. data/) for zero-breakage compatibility.
    - Every additional player profile lives in isolated base_data_dir/profiles/<profile_id>/
      with its own manifest.json, db_state.json.gz, style_profile.json, opening_book.tsv,
      profile_history/, and backups/.
    """

    def __init__(self, base_data_dir: Path) -> None:
        self.base_data_dir = Path(base_data_dir)
        self.profiles_root = self.base_data_dir / "profiles"
        self.profiles_root.mkdir(parents=True, exist_ok=True)

    def _profile_dir(self, profile_id: str) -> Path:
        pid = _sanitize_profile_id(profile_id)
        if pid == "ptm":
            return self.base_data_dir
        return self.profiles_root / pid

    def get_paths(self, profile_id: str) -> dict[str, Path]:
        pid = _sanitize_profile_id(profile_id)
        pdir = self._profile_dir(pid)
        return {
            "dir": pdir,
            "manifest": (self.profiles_root / "ptm_manifest.json") if pid == "ptm" else (pdir / "manifest.json"),
            "db": pdir / "db_state.json.gz",
            "style": pdir / "style_profile.json",
            "book": pdir / "opening_book.tsv",
            "pgn": pdir / "my_games.pgn",
            "played_pgn": pdir / "played_games.pgn",
            "history": pdir / "profile_history",
            "backups": pdir / "backups",
        }

    def list_profiles(self) -> list[dict]:
        items: list[dict] = []
        # Default 'ptm' owner profile
        ptm_paths = self.get_paths("ptm")
        ptm_manifest = self._load_or_init_ptm_manifest(ptm_paths)
        items.append(ptm_manifest)

        if self.profiles_root.exists():
            for sub in sorted(self.profiles_root.iterdir()):
                if sub.is_dir():
                    m_path = sub / "manifest.json"
                    if m_path.exists():
                        try:
                            items.append(json.loads(m_path.read_text(encoding="utf-8")))
                        except Exception:
                            continue
        return items

    def _load_or_init_ptm_manifest(self, ptm_paths: dict[str, Path]) -> dict:
        m_path = ptm_paths["manifest"]
        if m_path.exists():
            try:
                return json.loads(m_path.read_text(encoding="utf-8"))
            except Exception:
                pass
        games_cnt = 0
        if ptm_paths["style"].exists():
            try:
                games_cnt = int(json.loads(ptm_paths["style"].read_text(encoding="utf-8")).get("games_analyzed", 0))
            except Exception:
                pass
        manifest = {
            "profile_id": "ptm",
            "display_name": "ptm (Primary Owner)",
            "targets": ["Hegdeptm", "hptm9", "yourancestor9th", "payptm", "wemetbychance_hi"],
            "consent_granted": True,
            "consent_note": "Primary account owner profile",
            "consent_timestamp_utc": _utc_now_iso(),
            "created_utc": _utc_now_iso(),
            "games_analyzed": games_cnt,
            "is_primary": True,
        }
        m_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        return manifest

    def get_manifest(self, profile_id: str) -> dict:
        pid = _sanitize_profile_id(profile_id)
        if pid == "ptm":
            return self._load_or_init_ptm_manifest(self.get_paths("ptm"))
        m_path = self.get_paths(pid)["manifest"]
        if not m_path.exists():
            raise ProfileNotFoundError(f"Profile '{pid}' does not exist.")
        return json.loads(m_path.read_text(encoding="utf-8"))

    def create_profile(
        self,
        profile_id: str,
        display_name: str,
        targets: list[str],
        consent_granted: bool,
        consent_note: str = "",
    ) -> dict:
        pid = _sanitize_profile_id(profile_id)
        if not consent_granted:
            raise ConsentRequiredError(
                f"Explicit consent is required to create or model isolated profile '{pid}'."
            )
        if pid == "ptm":
            raise ValueError("'ptm' is reserved as the primary owner profile.")
        paths = self.get_paths(pid)
        if paths["manifest"].exists():
            raise FileExistsError(f"Profile '{pid}' already exists.")

        clean_targets = [t.strip() for t in targets if t.strip()]
        if not clean_targets:
            raise ValueError("At least one target player username is required.")

        paths["dir"].mkdir(parents=True, exist_ok=True)
        paths["history"].mkdir(parents=True, exist_ok=True)
        paths["backups"].mkdir(parents=True, exist_ok=True)

        db = _new_isolated_db(display_name.strip() or pid, clean_targets)
        db.save(paths["db"])
        entries, style = db.export_files(paths["book"], paths["style"], include_local=False)
        record_profile_snapshot(style, paths["history"], reason="profile_created", book_entries=entries)

        manifest = {
            "profile_id": pid,
            "display_name": display_name.strip() or pid,
            "targets": clean_targets,
            "consent_granted": True,
            "consent_note": consent_note.strip() or "Explicit user consent confirmed",
            "consent_timestamp_utc": _utc_now_iso(),
            "created_utc": _utc_now_iso(),
            "games_analyzed": 0,
            "is_primary": False,
        }
        paths["manifest"].write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        return manifest

    def require_consent(self, profile_id: str) -> dict:
        manifest = self.get_manifest(profile_id)
        if not bool(manifest.get("consent_granted", False)):
            raise ConsentRequiredError(f"Profile '{profile_id}' lacks active explicit consent.")
        return manifest

    def ingest_pgn_for_profile(self, profile_id: str, pgn_text: str, source: str = "historical") -> dict:
        manifest = self.require_consent(profile_id)
        paths = self.get_paths(profile_id)
        db = ChessProfileDB.load(paths["db"]) if paths["db"].exists() else _new_isolated_db(
            manifest["display_name"], manifest["targets"]
        )
        rep = db.ingest_pgn_with_report(pgn_text, source=source)
        db.save(paths["db"])
        entries, style = db.export_files(paths["book"], paths["style"], include_local=False)
        if source == "historical" and rep.newly_added > 0:
            with paths["pgn"].open("a", encoding="utf-8") as f:
                f.write(pgn_text.rstrip() + "\n\n")
        record_profile_snapshot(style, paths["history"], reason=f"ingest_{source}", book_entries=entries)

        manifest["games_analyzed"] = int(style["games_analyzed"])
        manifest["updated_utc"] = _utc_now_iso()
        paths["manifest"].write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        return {"report": rep, "games_analyzed": style["games_analyzed"], "book_entries": entries}

    def backup_profile(self, profile_id: str) -> Path:
        manifest = self.get_manifest(profile_id)
        paths = self.get_paths(profile_id)
        if not paths["style"].exists() or not paths["book"].exists():
            raise FileNotFoundError(f"Profile '{profile_id}' has no exported style/book to back up.")
        paths["backups"].mkdir(parents=True, exist_ok=True)
        ts = _utc_now_iso().replace(":", "").replace("-", "")
        out_path = paths["backups"] / f"{manifest['profile_id']}_backup_{ts}.json"
        export_profile_bundle(paths["style"], paths["book"], out_path, history_dir=paths["history"])
        return out_path

    def export_profile(self, profile_id: str, out_path: Path) -> dict:
        self.get_manifest(profile_id)
        paths = self.get_paths(profile_id)
        return export_profile_bundle(paths["style"], paths["book"], out_path, history_dir=paths["history"])

    def delete_profile(self, profile_id: str, confirm_id: str) -> bool:
        pid = _sanitize_profile_id(profile_id)
        if pid == "ptm":
            raise PermissionError("Cannot delete the primary owner profile 'ptm'.")
        if confirm_id.strip().lower() != pid:
            raise ValueError("Deletion confirmation ID does not match target profile ID.")
        paths = self.get_paths(pid)
        if not paths["dir"].exists():
            raise ProfileNotFoundError(f"Profile '{pid}' does not exist.")
        shutil.rmtree(paths["dir"])
        return True
