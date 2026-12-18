"""Task 6 - versioning and lineage.

Every orchestrated run writes a manifest.json that pins, by SHA-256 content hash:
  * the input dataset (data/input + the Task-4 case snapshot)  -> dataset_version
  * every config / rule / scoring file                          -> config_version
  * the code of every stage (src/, Task 4, Task 5, Task 6)      -> code_version
  * the schedule events the listener consumed                    -> events_version
  * the outputs (Silver tables, feature vectors, plans, timelines)
plus the git commit, the Task-4 feature-registry version and the scoring / rule versions.

inputs + configs + code + events = the run "fingerprint". Two runs with the same fingerprint must produce the
same output hashes (reproducibility); `compare` proves it and `verify` tells you what changed since a run.
No LLM prompts are used: evaluation templates live in Task-5 code and are covered by code_version.
"""
from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path

CODE_DIRS = ["src", "04_feature_engineering/src", "05_customised_plan/src", "06_orchestration/src"]
CONFIG_GLOBS = ["config/*.json", "04_feature_engineering/config/*.yaml", "06_orchestration/config/*.yaml", "05_customised_plan/events/*.json", "requirements.txt"]
# The approved drift baseline only changes alerts, never plans, so it is versioned on its own
# (drift_baseline_version in the manifest) and kept out of the fingerprint.
FEATURE_INPUT_GLOBS = ["04_feature_engineering/data/*.json"]   # Task-4 case snapshot + module catalogue
VOLATILE_COLUMNS = {"run_id"}   # differ on every run by design; excluded from Silver content hashes


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    # Normalise line endings so the same file hashes the same on Windows and macOS.
    data = path.read_bytes()
    if b"\0" not in data[:1024]:
        data = data.replace(b"\r\n", b"\n")
    return sha256_bytes(data)


def combine(hashes: dict) -> str:
    return sha256_bytes(json.dumps(hashes, sort_keys=True).encode())[:12]


def tree(repo: Path, rel_dir: str, suffixes=None) -> dict:
    root = repo / rel_dir
    files = {}
    for p in sorted(root.rglob("*")):
        if not p.is_file() or "__pycache__" in p.parts or p.suffix == ".pyc":
            continue
        if suffixes and p.suffix not in suffixes:
            continue
        files[p.relative_to(repo).as_posix()] = sha256_file(p)
    return files


def globbed(repo: Path, patterns) -> dict:
    files = {}
    for pattern in patterns:
        for p in sorted(repo.glob(pattern)):
            files[p.relative_to(repo).as_posix()] = sha256_file(p)
    return files


def silver_content_hashes(silver_dir: Path) -> dict:
    import pandas as pd
    out = {}
    for p in sorted(silver_dir.glob("*.parquet")):
        df = pd.read_parquet(p)
        df = df[[c for c in sorted(df.columns) if c not in VOLATILE_COLUMNS]]
        rows = df.astype(str).to_dict(orient="records")
        out[p.stem] = sha256_bytes(json.dumps(rows, sort_keys=True).encode())
    return out


def git_info(repo: Path) -> dict:
    def git(*args):
        return subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, timeout=10).stdout.strip()
    try:
        commit = git("rev-parse", "HEAD")
        dirty = bool(git("status", "--porcelain", "--untracked-files=no"))
        return {"commit": commit or None, "uncommitted_changes": dirty if commit else None}
    except Exception:
        return {"commit": None, "uncommitted_changes": None}


def current_versions(repo: Path, events: dict) -> dict:
    """Hashes of everything that determines a run's result (computed before or without running)."""
    inputs = {**tree(repo, "data/input"), **globbed(repo, FEATURE_INPUT_GLOBS)}
    configs = globbed(repo, CONFIG_GLOBS)
    code = {}
    for d in CODE_DIRS:
        code.update(tree(repo, d, suffixes={".py"}))
    versions = {
        "dataset_version": "ds-" + combine(inputs),
        "config_version": "cfg-" + combine(configs),
        "code_version": "code-" + combine(code),
        "events_version": "evt-" + combine(events),
    }
    versions["fingerprint"] = combine(versions)
    return {"versions": versions, "inputs": inputs, "configs": configs, "code": code, "events": events}


def output_hashes(run_dir: Path, silver_dir: Path | None) -> dict:
    ws = run_dir / "workspace"
    files = {
        "feature_vectors.csv": ws / "04_feature_engineering/outputs/feature_vectors.csv",
        "part5_demo_outputs.json": ws / "05_customised_plan/outputs/part5_demo_outputs.json",
        "current_timelines.json": run_dir / "schedule_updates/current_timelines.json",
    }
    out = {name: sha256_file(p) for name, p in files.items() if p.exists()}
    if silver_dir and silver_dir.exists():
        out["silver"] = silver_content_hashes(silver_dir)
    return out


def build_manifest(repo: Path, run_dir: Path, run_meta: dict, events: dict, silver_dir: Path | None,
                   rule_versions: dict) -> dict:
    cur = current_versions(repo, events)
    manifest = {
        "run_id": run_meta["run_id"], "mode": run_meta["mode"], "parent_run": run_meta.get("parent_run"),
        "status": run_meta["status"], "pipeline_run_id":run_meta.get("pipeline_run_id",run_meta["run_id"]), "started_at": run_meta["started_at"], "finished_at": run_meta["finished_at"],
        "git": git_info(repo),
        "versions": {**cur["versions"], **rule_versions},
        "outputs": output_hashes(run_dir, silver_dir),
        "detail": {k: cur[k] for k in ("inputs", "configs", "code", "events")},
    }
    (run_dir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest


def diff_manifests(a: dict, b: dict) -> dict:
    """What changed between two runs: version keys, then individual files, then outputs."""
    changed_versions = {k: [a["versions"].get(k), b["versions"].get(k)]
                        for k in sorted(set(a["versions"]) | set(b["versions"]))
                        if a["versions"].get(k) != b["versions"].get(k)}
    changed_files = {}
    for section in ("inputs", "configs", "code", "events"):
        fa, fb = a["detail"].get(section, {}), b["detail"].get(section, {})
        delta = sorted(f for f in set(fa) | set(fb) if fa.get(f) != fb.get(f))
        if delta:
            changed_files[section] = delta
    oa, ob = a.get("outputs", {}), b.get("outputs", {})
    changed_outputs = sorted(k for k in set(oa) | set(ob) if oa.get(k) != ob.get(k))
    return {"same_fingerprint": a["versions"]["fingerprint"] == b["versions"]["fingerprint"],
            "changed_versions": changed_versions, "changed_files": changed_files,
            "changed_outputs": changed_outputs,
            "reproducible": (a["versions"]["fingerprint"] == b["versions"]["fingerprint"]) and not changed_outputs}


def verify_artifacts(run_dir: Path, manifest: dict, silver_dir: Path | None) -> list:
    """Files of a stored run whose hash no longer matches its manifest (empty list = intact)."""
    now = output_hashes(run_dir, silver_dir)
    return sorted(k for k, v in manifest.get("outputs", {}).items() if now.get(k) != v)
