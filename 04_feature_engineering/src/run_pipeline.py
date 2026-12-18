"""End-to-end Task-4 run:  precheck -> feature compute -> feature store (offline) -> materialize (online)
-> skew / leakage / fairness proofs.  Writes logs, CSV and a JSON report to ./outputs and regenerates docs."""
import csv, json, pathlib, sys, time, uuid, copy
import yaml
sys.path.insert(0, str(pathlib.Path(__file__).parent))
from feature_logic import compute_features
from feature_store import FeatureStore, LeakageError, SkewError
from precheck import validate
import fairness_checks as fc

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "outputs"; OUT.mkdir(exist_ok=True)
RUN_ID = uuid.uuid4().hex[:8]
LOG = open(OUT / "run_log.jsonl", "w", encoding="utf-8")


def log(stage, status, **kw):
    rec = {"ts": round(time.time(), 3), "run_id": RUN_ID, "stage": stage, "status": status, **kw}
    LOG.write(json.dumps(rec) + "\n"); print(f"[{stage}] {status} " + " ".join(f"{k}={v}" for k, v in kw.items()))


def main():
    cases = json.load(open(ROOT / "data/cases.json", encoding="utf-8"))
    catalogue = json.load(open(ROOT / "data/module_catalogue.json", encoding="utf-8"))
    cfg = yaml.safe_load(open(ROOT / "config/scoring_config.yaml", encoding="utf-8"))
    (OUT / "feature_store.sqlite").unlink(missing_ok=True)
    fs = FeatureStore(str(OUT / "feature_store.sqlite"))
    ver = fs.register(ROOT / "config/feature_definitions.yaml", ROOT / "config/scoring_config.yaml")
    log("registry", "ok", version=ver, scoring_cfg=cfg["scoring_config_version"], n_features=len(fs.registry))

    report = {"run_id": RUN_ID, "registry_version": ver, "quarantined": [], "features": {}, "leakage": {}}
    computed_names, rows = set(), []

    # ---- stage 1+2: gate and compute -----------------------------------------------------
    for rec in cases:
        errs = validate(rec)
        if errs:
            log("quality_gate", "QUARANTINE", entity=rec["entity_id"], reasons=errs)
            report["quarantined"].append({"entity": rec["entity_id"], "reasons": errs}); continue
        log("quality_gate", "PASS", entity=rec["entity_id"])
        res = compute_features(rec, catalogue, cfg)
        computed_names |= set(res.values)
        fs.write_features(res, RUN_ID)
        for lname, l in rec["labels"].items():
            fs.write_label(rec["entity_id"], lname, l["value"], l["available_at"])
        report["features"][rec["entity_id"]] = res.values
        report["leakage"][rec["entity_id"]] = res.audit["dropped_future_records"]
        rows.append({"entity_id": rec["entity_id"], "track": rec["track"], "as_of": res.as_of, **res.values})
        log("feature_compute", "ok", entity=rec["entity_id"], n=len(res.values), dropped_future=res.audit["dropped_future_records"])
    fs.validate_registry_vs_code(computed_names)

    integrated = bool(cases) and all(c.get("source_kind") == "validated_silver" for c in cases)
    pr = next((c for c in cases if c["entity_id"] == "PR-002"), None)
    if not integrated:
        fs.write_features(compute_features(pr, catalogue, cfg, as_of="2026-06-30"), RUN_ID)

    # ---- stage 3: online materialisation --------------------------------------------------
    n = fs.materialize_online(max(c["as_of"] for c in cases))
    log("materialize_online", "ok", rows=n)

    # ---- proofs ----------------------------------------------------------------------------
    proofs = {}
    # (a) skew: online-served == freshly recomputed with the same shared logic
    skew = {}
    for rec in cases:
        if rec["entity_id"] in {q["entity"] for q in report["quarantined"]}: continue
        online = fs.get_online_features(rec["entity_id"])
        fresh = compute_features(rec, catalogue, cfg).values
        skew[rec["entity_id"]] = {"max_abs_diff": max(abs(online[k] - fresh[k]) for k in fresh), "n": len(fresh)}
    proofs["skew_online_vs_recomputed"] = {"results": skew, "pass": all(v["max_abs_diff"] == 0 for v in skew.values())}
    # (a2) stale definition is refused at serving time
    fs.registry["skill_gap_severity"]["def_hash"] = "tampered"
    try: fs.get_online_features(next(iter(report["features"]))); stale = "NOT BLOCKED"
    except SkewError as e: stale = f"blocked: {e}"
    proofs["stale_definition_blocked"] = stale
    fs.register(ROOT / "config/feature_definitions.yaml", ROOT / "config/scoring_config.yaml")  # restore
    if integrated:
        # Do not manufacture historical employee snapshots or outcomes for this source dataset.
        proofs["no_earlier_snapshot"] = {"pass": all(not fs.get_historical_features(c["entity_id"], "2026-12-13") for c in cases)}
        try:
            compute_features(cases[0], catalogue, cfg, as_of="2026-12-13")
            future = "NOT BLOCKED"
        except ValueError as e:
            future = f"blocked: {e}"
        proofs["future_snapshot_blocked"] = future
        try:
            fs.write_label(cases[0]["entity_id"], "skill_gap_severity", 1, "2027-04-01")
            label_guard = "NOT BLOCKED"
        except LeakageError as e:
            label_guard = f"blocked: {e}"
        proofs["feature_cannot_be_written_as_label"] = label_guard
        try:
            fs.write_features(type("R", (), {"entity_id":cases[0]["entity_id"], "values":{"promotion_outcome":1}, "as_of":"2026-12-14", "source_max_ts":"2026-12-01"})(), RUN_ID)
            label_guard = "NOT BLOCKED"
        except LeakageError as e:
            label_guard = f"blocked: {e}"
        proofs["label_cannot_be_written_as_feature"] = label_guard
        report["source_kind"] = "validated_silver"
    else:
        # (b) leakage: point-in-time retrieval + label guard
        h0, h1 = fs.get_historical_features("PR-002", "2026-06-30"), fs.get_historical_features("PR-002", "2026-12-14")
        naive_leaky = compute_features({**copy.deepcopy(pr), "as_of": "2027-03-01"}, catalogue, cfg).values   # what a leaky 'latest' read would use
        proofs["point_in_time_PR-002"] = {
            "as_of_2026-06-30": {k: h0[k] for k in ("appraisal_strength", "promotion_readiness_gap")},
            "as_of_2026-12-14": {k: h1[k] for k in ("appraisal_strength", "promotion_readiness_gap")},
            "leaky_if_future_appraisal_used(as_of 2027-03-01)": {k: naive_leaky[k] for k in ("appraisal_strength", "promotion_readiness_gap")}}
        proofs["future_records_dropped"] = report["leakage"]
        try: fs.write_label("PR-002", "skill_gap_severity", 1, "2027-04-01"); lab = "NOT BLOCKED"
        except LeakageError as e: lab = f"blocked: {e}"
        proofs["feature_cannot_be_written_as_label"] = lab
        try: fs.write_features(type("R", (), {"entity_id": "PR-002", "values": {"promotion_outcome": 1}, "as_of": "2026-12-14", "source_max_ts": "2026-12-01"})(), RUN_ID); lk = "NOT BLOCKED"
        except LeakageError as e: lk = f"blocked: {e}"
        proofs["label_cannot_be_written_as_feature"] = lk
        proofs["label_hidden_before_available_at"] = {"known_at_2026-12-14": fs.get_labels("PR-002", "promotion_outcome", "2026-12-14"),
                                                      "known_at_2027-04-02": fs.get_labels("PR-002", "promotion_outcome", "2027-04-02")}
        try: fs.build_training_set(["PR-002"], "2027-05-01", "promotion_outcome"); tr = "NOT BLOCKED"
        except LeakageError as e: tr = f"blocked: {e}"
        proofs["training_set_rejects_label_known_before_as_of"] = tr
        proofs["training_set_row(as_of=2026-12-14)"] = fs.build_training_set(["PR-002"], "2026-12-14", "promotion_outcome")
    # (c) fairness
    proofs["fairness_counterfactual"] = [fc.counterfactual_invariance(c, catalogue, cfg) for c in cases[:3]]
    proofs["fairness_cohort_parity"] = fc.cohort_parity()
    report["proofs"] = proofs
    failed = []
    for k, v in proofs.items():
        ok = proof_ok(v)
        log("proof", "ok" if ok else "FAIL", name=k)
        if not ok:
            failed.append(k)
    report["failed_proofs"] = failed

    json.dump(report, open(OUT / "feature_report.json", "w", encoding="utf-8"), indent=2, default=str)
    cols = sorted({k for r in rows for k in r}, key=lambda c: (c not in ("entity_id", "track", "as_of"), c))
    with open(OUT / "feature_vectors.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, cols); w.writeheader(); w.writerows(rows)
    write_metadata_doc(fs, ver)
    log("pipeline", "complete" if not failed else "FAILED", registry_version=ver, failed_proofs=failed)
    if failed:
        sys.exit(1)


def proof_ok(v):
    """A guard proof passes only if it was blocked; dict/list proofs pass only if every pass* flag is true."""
    if isinstance(v, str):
        return v.startswith("blocked")
    if isinstance(v, list):
        return all(proof_ok(x) for x in v)
    if isinstance(v, dict):
        flags = [val for key, val in v.items() if key.startswith("pass")]
        return all(flags) if flags else True
    return True


def write_metadata_doc(fs, ver):
    L = [f"# Feature Metadata (auto-generated)\n\nRegistry: `lnd_unified_feature_store` | version `{ver}`\n"]
    for view in ("fitment_gap", "schedule_capacity", "labels"):
        L.append(f"\n## View: `{view}`\n\n| Feature | Type | Tracks | Source | Formula | Skew safeguard | Leakage safeguard | Fairness safeguard |\n|---|---|---|---|---|---|---|---|")
        for n, f in fs.registry.items():
            if f["view"] != view: continue
            s = f.get("safeguards", {})
            L.append(f"| `{n}` | {f['dtype']} | {', '.join(f['tracks'])} | {f['source']} | {f['formula']} | {s.get('skew','-')} | {s.get('leakage','-')} | {s.get('fairness','-')} |")
    (ROOT / "docs/feature_metadata.md").write_text("\n".join(L) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
