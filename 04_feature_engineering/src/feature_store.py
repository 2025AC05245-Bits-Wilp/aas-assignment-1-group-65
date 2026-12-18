"""Unified feature store: metadata registry + offline (point-in-time) + online (latest) stores.

Backed by SQLite so it runs anywhere with zero infrastructure. The API mirrors Feast concepts
(entity, feature view, event timestamp, get_historical_features, materialize, get_online_features)
so the design can be swapped for Feast/Redis/BigQuery in production (see README, tool justification).
"""
from __future__ import annotations
import hashlib, json, sqlite3, time
from pathlib import Path
import yaml

SCHEMA = """
CREATE TABLE IF NOT EXISTS registry(feature_name TEXT, version TEXT, def_hash TEXT, view TEXT, dtype TEXT,
    is_label INTEGER, definition TEXT, registered_at REAL, PRIMARY KEY(feature_name, version));
CREATE TABLE IF NOT EXISTS offline_features(entity_id TEXT, feature_name TEXT, value TEXT, event_ts TEXT,
    source_max_ts TEXT, created_ts REAL, def_version TEXT, run_id TEXT);
CREATE INDEX IF NOT EXISTS ix_off ON offline_features(entity_id, feature_name, event_ts);
CREATE TABLE IF NOT EXISTS online_features(entity_id TEXT, feature_name TEXT, value TEXT, event_ts TEXT,
    def_version TEXT, PRIMARY KEY(entity_id, feature_name));
CREATE TABLE IF NOT EXISTS labels(entity_id TEXT, label_name TEXT, value TEXT, available_at TEXT,
    PRIMARY KEY(entity_id, label_name));
CREATE TABLE IF NOT EXISTS audit_log(ts REAL, event TEXT, detail TEXT);
"""


class LeakageError(RuntimeError): ...
class SkewError(RuntimeError): ...


class FeatureStore:
    def __init__(self, path=":memory:"):
        self.db = sqlite3.connect(path)
        self.db.executescript(SCHEMA)
        self.registry, self.version = {}, None

    # ------------------------------------------------------------------ registry
    def register(self, definitions_path, scoring_cfg_path):
        reg = yaml.safe_load(open(definitions_path, encoding="utf-8"))
        cfg_txt = json.dumps(yaml.safe_load(open(scoring_cfg_path, encoding="utf-8")), sort_keys=True)
        cfg_txt += hashlib.sha256(Path(__file__).with_name("feature_logic.py").read_bytes().replace(b"\r\n", b"\n")).hexdigest()
        self.registry = {}
        self.version = hashlib.sha256((json.dumps(reg, sort_keys=True) + cfg_txt).encode()).hexdigest()[:12]
        for f in reg["features"]:
            h = hashlib.sha256((json.dumps(f, sort_keys=True) + cfg_txt).encode()).hexdigest()[:12]
            self.registry[f["name"]] = {**f, "def_hash": h}
            self.db.execute("INSERT OR REPLACE INTO registry VALUES(?,?,?,?,?,?,?,?)",
                (f["name"], self.version, h, f["view"], f["dtype"], int(f.get("is_label", False)),
                 json.dumps(f), time.time()))
        self.db.commit()
        self.audit("registry_registered", {"version": self.version, "n_features": len(reg["features"])})
        return self.version

    def validate_registry_vs_code(self, computed_names: set):
        """Skew guard: code-computed features must exactly match the registry's non-label features."""
        declared = {n for n, f in self.registry.items() if not f.get("is_label")}
        missing, extra = declared - computed_names, computed_names - declared
        if extra:
            raise SkewError(f"features computed but not registered: {sorted(extra)}")
        return sorted(missing)  # declared but not computed in this run (track-specific) - informational

    # ------------------------------------------------------------------ writes
    def write_features(self, result, run_id):
        now = time.time()
        for name, val in result.values.items():
            meta = self.registry.get(name)
            if meta is None or meta.get("is_label"):
                raise LeakageError(f"'{name}' is unregistered or a label; cannot be written as a feature")
            assert result.source_max_ts <= result.as_of, "source newer than event_ts"
            self.db.execute("INSERT INTO offline_features VALUES(?,?,?,?,?,?,?,?)",
                (result.entity_id, name, json.dumps(val), result.as_of, result.source_max_ts,
                 now, meta["def_hash"], run_id))
        self.db.commit()

    def write_label(self, entity_id, name, value, available_at):
        if not self.registry.get(name, {}).get("is_label"):
            raise LeakageError(f"{name} is not registered as a label")
        self.db.execute("INSERT OR REPLACE INTO labels VALUES(?,?,?,?)", (entity_id, name, json.dumps(value), available_at))
        self.db.commit()

    # ------------------------------------------------------------------ offline (point-in-time)
    def get_historical_features(self, entity_id, as_of, features=None):
        """Latest value per feature with event_ts <= as_of. Never sees anything computed for a later date."""
        q = """SELECT feature_name, value, event_ts, def_version FROM offline_features o
               WHERE entity_id=? AND event_ts<=? AND event_ts=(SELECT MAX(event_ts) FROM offline_features
                    WHERE entity_id=o.entity_id AND feature_name=o.feature_name AND event_ts<=?)
               AND created_ts=(SELECT MAX(created_ts) FROM offline_features WHERE entity_id=o.entity_id
                    AND feature_name=o.feature_name AND event_ts=o.event_ts)
               GROUP BY feature_name"""
        rows = self.db.execute(q, (entity_id, as_of, as_of)).fetchall()
        out = {}
        for n,v,_,version in rows:
            if n not in self.registry or self.registry[n]["def_hash"] != version:
                raise SkewError(f"Historical feature {n} requires recomputation under current definition")
            out[n] = json.loads(v)
        return {k: v for k, v in out.items() if features is None or k in features}

    def get_labels(self, entity_id, label_name, known_at):
        r = self.db.execute("SELECT value, available_at FROM labels WHERE entity_id=? AND label_name=?",
                            (entity_id, label_name)).fetchone()
        if not r or r[1] > known_at:
            return None  # label not yet knowable at that time
        return json.loads(r[0])

    def build_training_set(self, entity_ids, as_of, label_name):
        """Features as of `as_of`; label only joined if its available_at is AFTER as_of (prediction setup)
        and the label is a registered label (never a feature)."""
        rows = []
        for e in entity_ids:
            lab = self.db.execute("SELECT value, available_at FROM labels WHERE entity_id=? AND label_name=?",
                                  (e, label_name)).fetchone()
            if lab is None:
                continue
            if lab[1] <= as_of:
                raise LeakageError(f"label {label_name} for {e} was available {lab[1]} <= feature as_of {as_of}")
            rows.append({"entity_id": e, **self.get_historical_features(e, as_of), label_name: json.loads(lab[0])})
        return rows

    # ------------------------------------------------------------------ online
    def materialize_online(self, as_of):
        n = 0
        # Clear old online values on a fresh materialization; never relabel stale offline values.
        self.db.execute("DELETE FROM online_features")
        for (e,) in self.db.execute("SELECT DISTINCT entity_id FROM offline_features").fetchall():
            for name, val in self.get_historical_features(e, as_of).items():
                ver = self.registry[name]["def_hash"]
                ev = self.db.execute("SELECT MAX(event_ts) FROM offline_features WHERE entity_id=? AND feature_name=? AND event_ts<=?",
                                     (e, name, as_of)).fetchone()[0]
                self.db.execute("INSERT OR REPLACE INTO online_features VALUES(?,?,?,?,?)", (e, name, json.dumps(val), ev, ver))
                n += 1
        self.db.commit()
        self.audit("materialized_online", {"as_of": as_of, "rows": n})
        return n

    def get_online_features(self, entity_id, features=None):
        """Low-latency read. Refuses values written under a stale definition version (skew guard)."""
        out = {}
        for n, v, ver in self.db.execute("SELECT feature_name, value, def_version FROM online_features WHERE entity_id=?", (entity_id,)):
            if features and n not in features:
                continue
            if self.registry[n]["def_hash"] != ver:
                raise SkewError(f"online value of '{n}' computed with definition {ver}, registry now {self.registry[n]['def_hash']}")
            out[n] = json.loads(v)
        return out

    # ------------------------------------------------------------------ audit
    def audit(self, event, detail):
        self.db.execute("INSERT INTO audit_log VALUES(?,?,?)", (time.time(), event, json.dumps(detail)))
        self.db.commit()
