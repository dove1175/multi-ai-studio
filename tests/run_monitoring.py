"""Isolated monitoring config + Mock fault/recovery checks, also used by CI.

python tests/run_monitoring.py --config-only
python tests/run_monitoring.py [--backend-image IMAGE] [--frontend-image IMAGE]
Requires Docker Linux containers and prebuilt app images. Never uses .env files,
the existing Compose project, fixed app volumes or production credentials.
"""

import argparse
import base64
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from time import monotonic, sleep
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import ProxyHandler, Request, build_opener
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
OPENER = build_opener(ProxyHandler({}))
MARKER = "PRIVATE-monitoring-payload-marker"


def command(*args, cwd=None, env=None):
    result = subprocess.run(args, cwd=cwd, env=env, text=True, encoding="utf-8",
                            errors="replace", stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=300)
    if result.returncode:
        raise RuntimeError(result.stdout[-16000:])
    return result.stdout


def wait_for(description, check, timeout=90):
    deadline = monotonic() + timeout
    while monotonic() < deadline:
        try:
            result = check()
            if result:
                print("PASS:", description, flush=True)
                return result
        except (OSError, ValueError, KeyError, RuntimeError):
            pass
        sleep(1)
    raise AssertionError("Timed out: " + description)


def request(url, payload=None, headers=None):
    body = json.dumps(payload).encode() if payload is not None else None
    selected = {"Content-Type": "application/json", **(headers or {})}
    try:
        with OPENER.open(Request(url, data=body, headers=selected), timeout=8) as response:
            return response.status, response.read().decode()
    except HTTPError as error:
        return error.code, error.read().decode()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config-only", action="store_true")
    parser.add_argument("--backend-image", default="multi-ai-studio-backend:ci-verify")
    parser.add_argument("--frontend-image", default="multi-ai-studio-frontend:ci-verify")
    args = parser.parse_args()
    project = "studio-monitor-test-" + uuid4().hex[:10]
    env = {key: value for key, value in os.environ.items()
           if not key.startswith(("STUDIO_", "POSTGRES_", "GEMINI_", "GROQ_", "TIMELY_", "CHATGPT_", "COMPOSE_", "GF_", "GRAFANA_"))}
    env.update(POSTGRES_PASSWORD="ci_db_only", POSTGRES_DB="monitor_test", POSTGRES_USER="studio",
               POSTGRES_EXPORTER_PASSWORD="ci_monitor_only", GRAFANA_ADMIN_PASSWORD="ci_grafana_only")
    temp_root = Path(os.environ.get("LOCALAPPDATA", "")) / "Temp" / "opencode" if os.name == "nt" else None
    with tempfile.TemporaryDirectory(prefix="studio-monitor-", dir=temp_root) as folder:
        stage = Path(folder)
        shutil.copytree(ROOT / "monitoring", stage / "monitoring")
        for name in ("compose.yaml", "compose.monitoring.yaml"):
            shutil.copyfile(ROOT / name, stage / name)
        (stage / "frontend").mkdir()
        (stage / "empty.env").touch()
        # Compose config performs interpolation without opening project secrets.
        config = json.loads(command("docker", "compose", "--env-file", str(stage / "empty.env"),
                                    "-p", project, "-f", "compose.yaml", "-f", "compose.monitoring.yaml",
                                    "config", "--format", "json", cwd=stage, env=env))
        prom_image = config["services"]["prometheus"]["image"]
        am_image = config["services"]["alertmanager"]["image"]

        def promtool(*arguments):
            return command("docker", "run", "--rm", "--entrypoint", "/bin/promtool", "--workdir", "/etc/prometheus",
                           "--mount", f"type=bind,source={stage / 'monitoring/prometheus'},target=/etc/prometheus,readonly",
                           prom_image, *arguments)

        # Validate the REAL thresholds/durations before accelerating runtime tests.
        print(promtool("check", "config", "/etc/prometheus/prometheus.yml"), flush=True)
        print(promtool("test", "rules", "alerts.test.yml"), flush=True)
        dashboard = json.loads((stage / "monitoring/grafana/dashboards/studio.json").read_text(encoding="utf-8"))
        expressions = [target["expr"] for panel in dashboard["panels"] for target in panel["targets"]]
        (stage / "monitoring/prometheus/dashboard-check.json").write_text(json.dumps({"groups": [{
            "name": "dashboard-check", "rules": [{"record": f"studio_dashboard_{i}", "expr": expr}
                                                     for i, expr in enumerate(expressions)]}]}), encoding="utf-8")
        print(promtool("check", "rules", "dashboard-check.json"), flush=True)
        print(command("docker", "run", "--rm", "--entrypoint", "/bin/amtool", "--mount",
                      f"type=bind,source={stage / 'monitoring/alertmanager.yml'},target=/etc/alertmanager.yml,readonly",
                      am_image, "check-config", "/etc/alertmanager.yml"), flush=True)
        if args.config_only:
            return

        # Accelerate evaluation windows, not failure thresholds, in this temp copy.
        prom = stage / "monitoring/prometheus/prometheus.yml"
        prom.write_text(prom.read_text(encoding="utf-8").replace("15s", "2s").replace("scrape_timeout: 10s", "scrape_timeout: 1s"), encoding="utf-8")
        rules = stage / "monitoring/prometheus/alerts.yml"
        rules.write_text(rules.read_text(encoding="utf-8").replace("[5m]", "[30s]").replace("for: 1m", "for: 4s")
                         .replace("for: 2m", "for: 4s").replace("for: 5m", "for: 10s"), encoding="utf-8")
        am = stage / "monitoring/alertmanager.yml"
        am.write_text(am.read_text(encoding="utf-8").replace("group_wait: 10s", "group_wait: 1s")
                      .replace("group_interval: 30s", "group_interval: 2s"), encoding="utf-8")
        # Dedicated project-scoped resources even though app Compose pins volumes.
        for name, volume in config.get("volumes", {}).items():
            volume["name"] = project + "_" + name
        for name, network in config.get("networks", {}).items():
            network["internal"] = name != "monitor-ui"
        for service in config["services"].values():
            service["restart"] = "no"
            for port in service.get("ports", []):
                port["published"], port["host_ip"] = "0", "127.0.0.1"
        backend = config["services"]["backend"]
        backend.pop("build", None)
        backend["image"] = args.backend_image
        backend["command"] = ["python", "-B", "/app/monitoring_app.py"]
        fixture = stage / "monitoring_app.py"
        shutil.copyfile(ROOT / "tests/monitoring_app.py", fixture)
        backend["volumes"].append({"type": "bind", "source": str(fixture), "target": "/app/monitoring_app.py", "read_only": True})
        frontend = config["services"]["frontend"]
        frontend.pop("build", None)
        frontend["image"] = args.frontend_image
        frontend["networks"]["monitor-ui"] = None
        compose_file = stage / "compose.test.json"
        compose_file.write_text(json.dumps(config), encoding="utf-8")

        def compose(*arguments):
            return command("docker", "compose", "--env-file", str(stage / "empty.env"), "-p", project,
                           "-f", str(compose_file), *arguments, cwd=stage, env=env)

        def base(service, port):
            return "http://" + compose("port", service, str(port)).strip()

        try:
            compose("up", "-d", "--wait", "--wait-timeout", "180")
            api, prometheus, receiver = base("frontend", 8080), base("prometheus", 9090), base("alert-receiver", 8080)

            def query(expr):
                status, body = request(prometheus + "/api/v1/query?" + urlencode({"query": expr}))
                if status != 200:
                    raise RuntimeError(body)
                return json.loads(body)["data"]["result"]

            def value(expr):
                result = query(expr)
                return float(result[0]["value"][1]) if result else 0

            def events():
                return json.loads(request(receiver + "/events")[1])

            event_start = 0

            def notification(name, status):
                return {"alertname": name, "status": status} in events()[event_start:]

            def fault(mode):
                compose("exec", "-T", "backend", "python", "-c",
                        "from pathlib import Path; Path('/tmp/monitoring-fault').write_text(" + repr(mode) + ")")

            def load(stopped):
                while not stopped.is_set():
                    try:
                        request(api + "/api/health")
                    except (OSError, URLError):
                        pass
                    stopped.wait(.1)

            wait_for("all nine scrape targets healthy", lambda: value("count(up == 1)") == 9)
            wait_for("both end-to-end probes healthy", lambda: value("sum(probe_success)") == 2)
            for metric in ("pg_stat_database_numbackends", "pg_settings_max_connections", "node_cpu_seconds_total",
                           "node_memory_MemAvailable_bytes", 'container_cpu_usage_seconds_total{id!="/"}',
                           'container_memory_working_set_bytes{id!="/"}', 'container_last_seen{id!="/"}'):
                wait_for("metric available: " + metric, lambda metric=metric: bool(query(metric)))
            grafana = base("grafana", 3000)
            auth = {"Authorization": "Basic " + base64.b64encode(b"admin:ci_grafana_only").decode()}
            wait_for("Grafana dashboard automatically provisioned", lambda: request(grafana + "/api/dashboards/uid/multi-ai-studio", headers=auth)[0] == 200)
            wait_for("Grafana Prometheus datasource healthy", lambda: request(grafana + "/api/datasources/uid/studio-prometheus/health", headers=auth)[0] == 200)
            assert request(api + "/stub_status")[0] == request(api + "/metrics")[0] == 404
            room = json.loads(request(api + "/api/conversations", {})[1])["conversation_id"]
            turn_url = api + f"/api/conversations/{room}/messages"
            payload = {"prompt": MARKER, "mode": "single", "provider": "mock"}
            fault("provider_error")
            assert request(turn_url, payload)[0] == 502
            fault("healthy")
            assert request(turn_url, payload)[0] == 200
            wait_for("Mock provider failure and recovery counted", lambda: value('studio_ai_provider_calls_total{provider="mock",outcome="failure"}') >= 1
                     and value('studio_ai_provider_calls_total{provider="mock",outcome="success"}') >= 1)
            request(api + "/api/unknown/" + MARKER + "?token=" + MARKER, headers={"Authorization": "Bearer " + MARKER})
            assert MARKER not in json.dumps(query('{job=~"fastapi|postgres|cadvisor"}'))
            assert room not in json.dumps(query('{job="fastapi"}'))
            print("PASS: private payloads/IDs absent; public metrics blocked; provider recovered", flush=True)

            event_start = len(events())
            stopped = Event()
            with ThreadPoolExecutor(max_workers=4) as pool:
                for _ in range(4):
                    pool.submit(load, stopped)
                try:
                    fault("error")
                    assert request(api + "/api/health")[0] == 500, "Fault harness did not inject 5xx"
                    for name in ("StudioServiceUnavailable", "StudioAPIHighErrorRate"):
                        wait_for(name + " firing delivered", lambda name=name: notification(name, "firing"))
                    fault("healthy")
                    for name in ("StudioServiceUnavailable", "StudioAPIHighErrorRate"):
                        wait_for(name + " recovery delivered", lambda name=name: notification(name, "resolved"))
                    event_start = len(events())
                    fault("slow")
                    wait_for("slow response alert delivered", lambda: notification("StudioAPISlow", "firing"))
                    fault("healthy")
                    wait_for("latency recovery delivered", lambda: notification("StudioAPISlow", "resolved"))
                finally:
                    stopped.set()

            for service, alert in (("backend", "StudioTargetDown"), ("postgres", "StudioPostgresUnavailable"),
                                   ("frontend", "StudioNginxUnavailable")):
                event_start = len(events())
                compose("stop", "--timeout", "2", service)
                wait_for(service + " outage notification delivered", lambda alert=alert: notification(alert, "firing"))
                compose("start", service)
                if service == "frontend":
                    # Docker may allocate a different random published port on start.
                    api = base("frontend", 8080)
                wait_for(service + " recovered", lambda: value("sum(probe_success)") == 2)
                wait_for(service + " recovery notification delivered", lambda alert=alert: notification(alert, "resolved"))
            wait_for("restarted frontend reachable on its current loopback port",
                     lambda: request(api + "/api/health")[0] == 200)
            restored = json.loads(request(api + f"/api/conversations/{room}")[1])
            assert restored["messages"][0]["content"] == MARKER
            assert value('sum(studio_ai_provider_calls_total{provider!="mock"})') == 0
            print("PASS: stored conversation survived restarts; real AI calls = 0", flush=True)
            print("PASS: monitoring fault/recovery integration checks", flush=True)
        except BaseException:
            print(compose("ps", "--all"), flush=True)
            print(compose("logs", "--no-color", "--tail", "15"), flush=True)
            raise
        finally:
            # ONLY this randomly named, newly created test project is removed.
            compose("down", "--volumes", "--remove-orphans", "--timeout", "2")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
