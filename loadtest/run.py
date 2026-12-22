"""Isolated Docker/k6 runner and fail-closed resource watchdog (stdlib only)."""

import argparse
import json
import re
from pathlib import Path
import subprocess
import time
from urllib.parse import urlencode
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "loadtest/results"
COMPOSE = ["docker", "compose", "--project-name", "studio-loadtest", "--env-file",
           str(ROOT / "loadtest/compose.env"), "-f", str(ROOT / "compose.loadtest.yaml")]
LIMITS = {"backend": 2, "postgres": 2, "frontend": 1, "prometheus": 1,
          "grafana": 1, "k6": 1, "resources": .25, "postgres-exporter": .25}
PROM = "http://127.0.0.1:29090"


def command(args, **kwargs):
    return subprocess.run(args, cwd=ROOT, check=True, text=True, encoding="utf-8", **kwargs)


def compose(*args, **kwargs):
    return command(COMPOSE + list(args), **kwargs)


def query(expression):
    with urlopen(PROM + "/api/v1/query?" + urlencode({"query": expression}), timeout=4) as response:
        payload = json.load(response)
    if payload["status"] != "success":
        raise RuntimeError("Prometheus query failed")
    return payload["data"]["result"]


def scalar(expression):
    values = query(expression)
    if len(values) != 1:
        raise RuntimeError("Missing or ambiguous safety metric: " + expression)
    return float(values[0]["value"][1])


def bytes_value(value):
    match = re.fullmatch(r"\s*([0-9.]+)\s*([A-Za-z]+)\s*", value)
    if not match:
        raise ValueError("Invalid Docker memory value")
    number, unit = match.groups()
    units = {"B": 1, "kB": 1000, "MB": 1000**2, "GB": 1000**3,
             "KiB": 1024, "MiB": 1024**2, "GiB": 1024**3}
    return float(number) * units[unit]


def sustained(previous, failures, now, seconds=15):
    """Track each limit separately so unrelated spikes cannot accumulate."""
    current = {key: previous.get(key, now) for key in failures}
    exceeded = [key for key, start in current.items() if now - start >= seconds]
    return current, exceeded


def sample_resources():
    raw = compose("ps", "--all", "--format", "json", capture_output=True).stdout.strip()
    containers = json.loads(raw) if raw.startswith("[") else [json.loads(line) for line in raw.splitlines()]
    selected = {c["ID"]: c["Service"] for c in containers if c["Service"] in LIMITS
                and c["State"] == "running"}
    if not {"backend", "postgres", "frontend", "prometheus", "postgres-exporter", "resources"}.issubset(selected.values()):
        raise RuntimeError("Required test container exited")
    output = command(["docker", "stats", "--no-stream", "--format", "{{json .}}", *selected],
                     capture_output=True, timeout=10).stdout
    samples, lines = {}, []
    for raw in output.splitlines():
        stat = json.loads(raw)
        service = next((s for cid, s in selected.items() if cid.startswith(stat["ID"])), None)
        if not service:
            raise RuntimeError("Unexpected container in stats")
        used, limit = map(bytes_value, stat["MemUsage"].split("/"))
        sample = {"cpu_ratio": float(stat["CPUPerc"].rstrip("%")) / 100 / LIMITS[service],
                  "memory_ratio": float(stat["MemPerc"].rstrip("%")) / 100,
                  "memory_bytes": used, "memory_limit_bytes": limit}
        samples[service] = sample
        for metric, value in sample.items():
            lines.append(f'studio_loadtest_{metric}{{service="{service}"}} {value}')
    lines.append(f"studio_loadtest_sample_timestamp_seconds {time.time()}")
    temporary = RESULTS / "resources.tmp"
    temporary.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    temporary.replace(RESULTS / "resources.prom")
    return samples


def validate_config():
    config = json.loads(compose("config", "--format", "json", capture_output=True).stdout)
    services = config["services"]
    backend = services["backend"]
    env = backend["environment"]
    assert config["name"] == "studio-loadtest"
    assert env["POSTGRES_HOST"] == "postgres" and env["POSTGRES_DB"] == "studio_loadtest"
    assert all(env[key] == "mock" for key in (
        "STUDIO_PROVIDER", "STUDIO_PLANNER_PROVIDER", "STUDIO_REVIEWER_PROVIDER"))
    assert not any("API_KEY" in key for key in env)
    assert config["networks"]["loadtest"].get("internal")
    for name, service in services.items():
        if name not in ("prometheus", "grafana"):
            assert set(service.get("networks", {"loadtest": {}})) == {"loadtest"}
    assert not config.get("volumes")
    assert not services["postgres"].get("ports")
    for service in services.values():
        for mount in service.get("volumes", []):
            assert mount["type"] != "volume", "Persistent volumes are forbidden in load tests"


def stop_k6():
    found = command(["docker", "ps", "-q", "--filter", "name=^/studio-loadtest-k6$",
                     "--filter", "label=com.docker.compose.project=studio-loadtest"], capture_output=True).stdout.strip()
    if found:
        command(["docker", "stop", "-t", "2", found], capture_output=True)


def run_k6(folder, vus, seconds, phase):
    previous_container = command(["docker", "ps", "-aq", "--filter", "name=^/studio-loadtest-k6$",
        "--filter", "label=com.docker.compose.project=studio-loadtest"], capture_output=True).stdout.strip()
    if previous_container:
        command(["docker", "rm", previous_container], capture_output=True)
    name = f"{folder.name}-{phase}"
    summary = f"/results/{folder.relative_to(RESULTS).as_posix()}/{phase}.json"
    args = COMPOSE + ["run", "--no-deps", "-T", "--name", "studio-loadtest-k6",
                      "-e", f"VUS={vus}", "-e", f"DURATION={seconds}s",
                      "-e", f"SUMMARY_PATH={summary}", "k6", "run",
                      "-o", "experimental-prometheus-rw", "--tag", f"run_id={name}",
                      "/scripts/scenarios.js"]
    previous = {}
    with (folder / f"{phase}.log").open("w", encoding="utf-8") as log, \
            (folder / f"{phase}-resources.jsonl").open("w", encoding="utf-8") as resource_log:
        process = subprocess.Popen(args, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT, text=True)
        started = time.time()
        try:
            while process.poll() is None:
                if time.time() - started > seconds + 60:
                    raise RuntimeError("k6 exceeded wall-clock deadline")
                samples = sample_resources()
                failures = []
                for service, sample in samples.items():
                    if sample["cpu_ratio"] > .95:
                        failures.append(service + ": CPU >95% quota")
                    if sample["memory_ratio"] > .90:
                        failures.append(service + ": memory >90% limit")
                if scalar('min(up{job=~"fastapi|postgres|loadtest-resources"})') != 1:
                    raise RuntimeError("Monitoring target unavailable")
                if scalar("pg_up") != 1:
                    raise RuntimeError("PostgreSQL unavailable")
                connections = scalar("sum(pg_stat_database_numbackends)")
                maximum = scalar("max(pg_settings_max_connections)")
                if connections / maximum > .85:
                    failures.append("PostgreSQL connections >85%")
                previous, exceeded = sustained(previous, failures, time.monotonic())
                resource_log.write(json.dumps({"time": time.time(), "services": samples,
                                                "db_connections": connections, "db_limit": maximum}) + "\n")
                resource_log.flush()
                if exceeded:
                    raise RuntimeError("Safety stop (15s sustained): " + ", ".join(exceeded))
                time.sleep(1)
            if process.returncode:
                raise RuntimeError(f"k6 failed ({process.returncode}); see {folder / (phase + '.log')}")
        except BaseException as failure:
            (folder / f"{phase}-status.json").write_text(json.dumps({"status":"aborted", "reason":str(failure)}), encoding="utf-8")
            stop_k6()
            process.wait(timeout=20)
            raise
    (folder / f"{phase}-status.json").write_text(json.dumps({"status":"completed"}), encoding="utf-8")
    return {"start": started, "end": time.time()}


def capture(folder, window):
    expressions = {
        "db_connections": "sum(pg_stat_database_numbackends)",
        "db_max_connections": "max(pg_settings_max_connections)",
        "api_cpu_cores": 'rate(process_cpu_seconds_total{job="fastapi"}[10s])',
        "api_rss_bytes": 'process_resident_memory_bytes{job="fastapi"}',
        "api_inflight": "studio_http_requests_in_progress",
        "provider_calls": "studio_ai_provider_calls_total",
        "provider_latency": 'sum(rate(studio_ai_provider_duration_seconds_sum[10s])) / clamp_min(sum(rate(studio_ai_provider_duration_seconds_count[10s])), 0.0001)',
    }
    payload = {"window": window, "instant": {key: query(expr) for key, expr in expressions.items()}}
    for key, expression in expressions.items():
        url = PROM + "/api/v1/query_range?" + urlencode({"query": expression, **window, "step": "2s"})
        with urlopen(url, timeout=5) as response:
            payload[key] = json.load(response)["data"]["result"]
    (folder / "prometheus.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")
    sql = "SELECT json_agg(s) FROM (SELECT datname,numbackends,xact_commit,xact_rollback,blks_read,blks_hit,temp_bytes,deadlocks,sessions,session_time,active_time FROM pg_stat_database WHERE datname='studio_loadtest') s"
    snapshot = compose("exec", "-T", "postgres", "psql", "-U", "loadtest", "-d", "studio_loadtest", "-Atc", sql,
                       capture_output=True).stdout
    (folder / "postgres.json").write_text(snapshot, encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--duration", type=int, default=30, help="Measured seconds per VU level")
    parser.add_argument("--warmup", type=int, default=10)
    parser.add_argument("--repeats", type=int, default=2)
    parser.add_argument("--down", action="store_true", help="Stop only the isolated test project")
    args = parser.parse_args()
    if min(args.duration, args.warmup, args.repeats) < 1:
        parser.error("durations and repeats must be positive")
    RESULTS.mkdir(parents=True, exist_ok=True)
    validate_config()
    if args.down:
        compose("down", "--remove-orphans")
        return
    stamp = time.strftime("%Y%m%d-%H%M%S")
    metadata = {"duration": args.duration, "warmup": args.warmup, "repeats": args.repeats,
                "vus": [10, 50, 100], "think_seconds": .2, "status": "running"}
    meta_path = RESULTS / f"{stamp}-run.json"
    try:
        compose("build", "backend", "frontend")
        for repeat in range(1, args.repeats + 1):
            for vus in (10, 50, 100):
                folder = RESULTS / f"{stamp}-r{repeat}-vu{vus}"
                folder.mkdir()
                print(f"Starting repetition {repeat}, {vus} VUs (fresh DB)", flush=True)
                compose("down", "--remove-orphans", capture_output=True)
                compose("up", "-d", "--wait", "--wait-timeout", "120")
                sample_resources()
                # Allow two scrapes; also fail closed if exporters do not initialize.
                deadline = time.monotonic() + 30
                while True:
                    try:
                        if scalar("pg_up") == 1 and scalar("max(pg_settings_max_connections)") > 0 and scalar('min(up{job=~"fastapi|postgres|loadtest-resources"})') == 1:
                            break
                    except (OSError, RuntimeError):
                        pass
                    if time.monotonic() >= deadline:
                        raise RuntimeError("Monitoring readiness deadline exceeded")
                    time.sleep(2)
                run_k6(folder, 10, args.warmup, "warmup")
                window = run_k6(folder, vus, args.duration, "measured")
                capture(folder, window)
                (folder / "images.json").write_text(
                    compose("images", "--format", "json", capture_output=True).stdout, encoding="utf-8")
                print(f"Saved {folder.relative_to(ROOT)}", flush=True)
        metadata["status"] = "completed"
    except BaseException as error:
        metadata.update(status="aborted", reason=str(error))
        logs = compose("logs", "--no-color", "--tail", "100", capture_output=True).stdout
        (RESULTS / f"{stamp}-abort.log").write_text(logs, encoding="utf-8")
        stop_k6()
        # No automatic retry or escalation to a higher load after a failure.
        raise
    finally:
        metadata["git_revision"] = command(["git", "rev-parse", "HEAD"], capture_output=True).stdout.strip()
        metadata["docker"] = command(["docker", "version", "--format", "{{json .Server}}"], capture_output=True).stdout.strip()
        metadata["host"] = json.loads(command(["docker", "info", "--format", '{"cpus":{{.NCPU}},"memory_bytes":{{.MemTotal}}}'], capture_output=True).stdout)
        meta_path.write_text(json.dumps(metadata, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
