#!/usr/bin/env python3
"""runlog.py — persist experiment metrics next to the sample that produced them.

Review 2027-01-01: scripts/experiment_runs.json held historical numbers that no
training script updated, so re-running a training script could leave old KS/drift
values in the plots. record_run() upserts one run (metrics, config, seed, sample
checksum, timestamp) into that file; check_sample() lets the plot script detect
that a sample file changed after the metrics were recorded.
"""
import datetime
import hashlib
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
RUNS_PATH = os.path.join(HERE, "experiment_runs.json")


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def frame_sha256(df):
    """Checksum of an in-memory sample's CSV serialisation."""
    return hashlib.sha256(df.to_csv(index=False).encode("utf-8")).hexdigest()


def record_run(name, metrics, *, method=None, seed=None, config=None,
               sample_path=None, sample_sha256=None, source=None, path=None):
    """Upsert one run into experiment_runs.json and return the entry.

    metrics needs ks and drift ({channel: relative_drift}); tv_chan and gate_pass
    are optional. config is merged as top-level fields (epochs, batch_size, ...).
    """
    path = path or RUNS_PATH
    with open(path, encoding="utf-8") as f:
        data = json.load(f)

    entry = {"name": name}
    if method:
        entry["method"] = method
    if config:
        entry.update(config)
    if seed is not None:
        entry["seed"] = seed
    entry["ks"] = round(float(metrics["ks"]), 5)
    tv = metrics.get("tv_chan")
    entry["tv_chan"] = None if tv is None else round(float(tv), 4)
    entry["drift"] = {k: round(float(v), 4) for k, v in metrics["drift"].items()}
    entry["gate_pass"] = bool(metrics.get("gate_pass", False))
    if sample_path:
        entry["sample"] = os.path.relpath(sample_path, HERE)
        entry["sample_sha256"] = sha256_file(sample_path)
    elif sample_sha256:
        entry["sample_sha256"] = sample_sha256
    entry["source"] = source or "runlog.record_run"
    entry["recorded_at"] = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    runs = data.setdefault("runs", [])
    for i, old in enumerate(runs):
        if old.get("name") == name:
            runs[i] = entry
            break
    else:
        runs.append(entry)

    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")
    return entry


def check_sample(entry):
    """Return a warning string if the recorded sample checksum no longer matches."""
    rel = entry.get("sample")
    sha = entry.get("sample_sha256")
    if not rel or not sha:
        return None
    path = os.path.join(HERE, rel)
    if not os.path.exists(path):
        return f"sample missing for run '{entry.get('name')}': {rel}"
    if sha256_file(path) != sha:
        return (f"sample {rel} changed since metrics for run '{entry.get('name')}' "
                f"were recorded — re-run the experiment and update experiment_runs.json")
    return None
