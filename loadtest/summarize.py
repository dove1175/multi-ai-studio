"""Print per-run measurements without averaging percentiles across runs."""

import argparse
import json
from pathlib import Path
from statistics import mean


def summarize(folder):
    data = json.loads((folder / "measured.json").read_text(encoding="utf-8"))
    metrics = data["metrics"]
    samples = [json.loads(line) for line in (folder / "measured-resources.jsonl").read_text(encoding="utf-8").splitlines()]
    resources = {}
    for service in ("backend", "postgres", "frontend", "k6"):
        values = [sample["services"][service] for sample in samples if service in sample["services"]]
        resources[service] = {
            "cpu_quota_avg_pct": mean(v["cpu_ratio"] for v in values) * 100,
            "cpu_quota_max_pct": max(v["cpu_ratio"] for v in values) * 100,
            "memory_max_mib": max(v["memory_bytes"] for v in values) / 1024**2,
            "memory_limit_pct_max": max(v["memory_ratio"] for v in values) * 100,
        }
    return {
        "run": folder.name,
        "status": json.loads((folder / "measured-status.json").read_text(encoding="utf-8")) if (folder / "measured-status.json").exists() else {"status":"unclassified"},
        "duration_ms": metrics["http_req_duration"]["values"],
        "rps": metrics["http_reqs"]["values"]["rate"],
        "requests": metrics["http_reqs"]["values"]["count"],
        "error_rate": metrics["http_req_failed"]["values"]["rate"],
        "server_error_rate": metrics["server_errors"]["values"]["rate"],
        "invalid_rate": metrics["invalid_responses"]["values"]["rate"],
        "operation_duration_ms": {key: metric["values"] for key, metric in metrics.items()
                                  if key.startswith("http_req_duration{") and "operation:" in key},
        "resources": resources,
        "db_connections_max": max(s["db_connections"] for s in samples),
        "db_limit": samples[0]["db_limit"],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", help="Run timestamp prefix; defaults to latest completed run")
    args = parser.parse_args()
    results = Path(__file__).resolve().parent / "results"
    prefix = args.run
    if prefix is None:
        complete = [p for p in sorted(results.glob("*-run.json"))
                    if json.loads(p.read_text(encoding="utf-8"))["status"] == "completed"]
        if not complete:
            parser.error("No completed run. Inspect *-run.json and phase logs for abort reason.")
        prefix = complete[-1].name.removesuffix("-run.json")
    reports = [summarize(p.parent) for p in sorted(results.glob(prefix + "-r*-vu*/measured.json"))]
    print(json.dumps(reports, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
