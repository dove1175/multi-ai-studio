"""Local kind cluster: build, deploy, verify, report, clean up (stdlib only).

python -m k8s.studio check | up | verify [--keep] | access | down
Only Mock providers, a generated test DB password and the cluster
"multi-ai-studio" are used. .env, .env.db and ~/.kube/config are never touched.
"""

import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from uuid import uuid4

from loadtest.run import sustained

ROOT = Path(__file__).resolve().parents[1]
HERE = ROOT / "k8s"
LOCAL = HERE / ".local"          # tools + kubeconfig of this cluster, git-ignored
RESULTS = HERE / "results"       # raw evidence, git-ignored
NS = CLUSTER = "multi-ai-studio"
WEB, PROM = "http://127.0.0.1:28080/api", "http://127.0.0.1:29091"
PORTS = (28080, 29091, 23001)
KIND = "v0.33.0"
KUBECTL = "v1.37.0"
NODE_IMAGE = ("kindest/node:v1.37.0@sha256:"
              "a1ed56cfb0e7b93589bdf97c8cd566405a265939e3620fc4f5de89adff580ae5")
MEMORY = {"backend": 512, "postgres": 1024, "frontend": 128, "k6": 256}  # MiB limits
K6_IMAGE = "grafana/k6:1.6.1"
K6_START_LIMIT = 60  # part of, not in addition to, the total run deadline
MANIFESTS = ["10-postgres", "20-backend", "30-frontend", "40-network-policy"]
START = time.monotonic()


class Failed(RuntimeError):
    pass


def say(text):
    print(f"[{time.monotonic() - START:6.0f}s] {text}", flush=True)


def run(args, *, data=None, check=True, timeout=600, cwd=ROOT):
    result = subprocess.run([str(a) for a in args], cwd=cwd, input=data, capture_output=True, timeout=timeout)
    out, err = (s.decode("utf-8", "replace") for s in (result.stdout, result.stderr))
    if check and result.returncode:
        raise Failed(f"{Path(str(args[0])).stem} {args[1] if len(args) > 1 else ''} failed: {(err or out).strip()[-1200:]}")
    return out if check else (result.returncode, out, err)


# --- tools -----------------------------------------------------------------

def download(url, target, digest):
    say(f"download {url}")
    with urlopen(url, timeout=120) as response:
        body = response.read()
    if hashlib.sha256(body).hexdigest() != digest:
        raise Failed(f"Checksum mismatch: {url}")
    temporary = target.with_suffix(".tmp")
    temporary.write_bytes(body)
    temporary.chmod(0o755)
    temporary.replace(target)


def tool(name):
    """Pinned, checksum-verified, project-local binaries. No administrator rights."""
    system = platform.system().lower()
    machine = {"amd64": "amd64", "x86_64": "amd64", "arm64": "arm64", "aarch64": "arm64"}[platform.machine().lower()]
    version = {"kind": KIND, "kubectl": KUBECTL}[name]
    suffix = ".exe" if system == "windows" else ""
    target = LOCAL / f"{name}-{version}{suffix}"
    if not target.exists():
        LOCAL.mkdir(parents=True, exist_ok=True)
        if name == "kind":
            url = f"https://github.com/kubernetes-sigs/kind/releases/download/{version}/kind-{system}-{machine}"
            checksum = url + ".sha256sum"
        else:
            url = f"https://dl.k8s.io/release/{version}/bin/{system}/{machine}/kubectl{suffix}"
            checksum = url + ".sha256"
        with urlopen(checksum, timeout=30) as response:
            digest = response.read().decode().split()[0]
        download(url, target, digest)
    return target


def kind(*args, **kwargs):
    return run([tool("kind"), *args], **kwargs)


def k(*args, **kwargs):
    # Always the dedicated kubeconfig: no other cluster can ever be addressed.
    return run([tool("kubectl"), "--kubeconfig", LOCAL / "kubeconfig", *args], **kwargs)


def kn(*args, **kwargs):
    return k("-n", NS, *args, **kwargs)


def get(*args):
    return json.loads(kn("get", *args, "-o", "json"))


def cluster_exists():
    return CLUSTER in kind("get", "clusters").split()


def preflight(new_cluster=True):
    if shutil.which("docker") is None:
        raise Failed("docker CLI가 없습니다. Docker Desktop을 설치하세요(설치에는 관리자 권한이 필요할 수 있습니다).")
    code, out, err = run(["docker", "info", "--format", "{{json .}}"], check=False, timeout=60)
    info = json.loads(out) if out.strip().startswith("{") else {}
    if code or not info.get("NCPU"):
        raise Failed("Docker 엔진에 연결할 수 없습니다. Docker Desktop을 실행한 뒤 다시 시도하세요.")
    host = {"docker": info["ServerVersion"], "os": info["OperatingSystem"], "cpus": info["NCPU"],
            "memory_gib": round(info["MemTotal"] / 1024**3, 2), "cgroup": info.get("CgroupVersion"),
            "containers_running": info.get("ContainersRunning"), "python": platform.python_version()}
    if host["cgroup"] != "2":
        raise Failed("Kubernetes 1.37에는 cgroup v2가 필요합니다. `wsl --update` 후 Docker Desktop을 재시작하세요.")
    if host["cpus"] < 4 or host["memory_gib"] < 5.5:
        raise Failed(f"Docker 자원이 부족합니다(최소 4 CPU/6 GiB): {host}")
    if new_cluster:
        import socket
        for port in PORTS:
            with socket.socket() as probe:
                if probe.connect_ex(("127.0.0.1", port)) == 0:
                    raise Failed(f"포트 {port}가 이미 사용 중입니다.")
    host["kind"] = kind("version").strip()
    host["kubectl"] = json.loads(run([tool("kubectl"), "version", "--client", "-o", "json"]))["clientVersion"]["gitVersion"]
    return host


# --- deployment -------------------------------------------------------------

def nginx_config(dns):
    """Derive the cluster config from the one Compose uses; fail if it drifted."""
    text = (ROOT / "frontend/nginx.conf").read_text(encoding="utf-8")
    for old, new in (("resolver 127.0.0.11 valid=5s", f"resolver {dns} valid=5s"),
                     ("server backend:8000 resolve;",
                      f"server backend.{NS}.svc.cluster.local:8000 resolve max_fails=1 fail_timeout=3s;")):
        if text.count(old) != 1:
            raise Failed("frontend/nginx.conf changed; update k8s/studio.py: " + old)
        text = text.replace(old, new)
    return text


def configmap(name, files):
    return {"apiVersion": "v1", "kind": "ConfigMap", "metadata": {"name": name, "namespace": NS}, "data": files}


def apply(document):
    text = document if isinstance(document, str) else json.dumps(document)
    k("apply", "-f", "-", data=text.encode())


def manifest(name, **values):
    text = (HERE / "manifests" / f"{name}.yaml").read_text(encoding="utf-8")
    for key, value in values.items():
        text = text.replace(key, str(value))
    return text


def create_cluster():
    if cluster_exists():
        raise Failed(f"kind 클러스터 '{CLUSTER}'가 이미 있습니다. 먼저 `python -m k8s.studio down`을 실행하세요.")
    say("create kind cluster (1 control-plane, 2 workers)")
    kind("create", "cluster", "--config", HERE / "kind-config.yaml", "--image", NODE_IMAGE,
         "--kubeconfig", LOCAL / "kubeconfig", "--wait", "180s", timeout=1200)


def build_images():
    """Content-addressed tags, so a rebuild always rolls the Deployment."""
    images = {}
    for name, args in {"backend": ["-f", "Dockerfile.backend", "."], "frontend": ["frontend"]}.items():
        tag = f"multi-ai-studio-{name}:k8s-local"
        say(f"build {name} image")
        # A single plain manifest loads reliably with Docker's containerd image store.
        run(["docker", "build", "--provenance=false", "--sbom=false", "-t", tag, *args], timeout=1800)
        digest = run(["docker", "image", "inspect", tag, "--format", "{{.Id}}"]).strip().split(":")[-1][:12]
        images[name] = f"multi-ai-studio-{name}:k8s-{digest}"
        run(["docker", "tag", tag, images[name]])
    archive = LOCAL / "images.tar"
    try:
        say("load images into nodes")
        run(["docker", "save", "-o", archive, *images.values()])
        kind("load", "image-archive", archive, "--name", CLUSTER)
    finally:
        archive.unlink(missing_ok=True)
    return images


def ensure_secret(name, values):
    # Keep the existing one: the PVC was initialised with that password.
    if kn("get", "secret", name, check=False)[0]:
        apply({"apiVersion": "v1", "kind": "Secret", "metadata": {"name": name, "namespace": NS},
               "type": "Opaque", "stringData": values})


def deploy(images):
    apply(manifest("00-config"))
    ensure_secret("studio-db", {"POSTGRES_DB": "studio_k8s", "POSTGRES_USER": "studio_k8s",
                                "POSTGRES_PASSWORD": secrets.token_urlsafe(24)})
    ensure_secret("studio-grafana", {"GF_SECURITY_ADMIN_USER": "admin",
                                     "GF_SECURITY_ADMIN_PASSWORD": secrets.token_urlsafe(18)})
    dns = k("-n", "kube-system", "get", "svc", "kube-dns", "-o", "jsonpath={.spec.clusterIP}").strip()
    nginx = nginx_config(dns)
    apply(configmap("frontend-nginx", {"nginx.conf": nginx}))
    values = {"BACKEND_IMAGE": images["backend"], "FRONTEND_IMAGE": images["frontend"],
              "NGINX_SHA": '"' + hashlib.sha256(nginx.encode()).hexdigest()[:16] + '"'}
    say("deploy PostgreSQL, backend, frontend")
    for name in MANIFESTS:
        apply(manifest(name, **values))
    kn("rollout", "status", "statefulset/postgres", "--timeout=600s", timeout=660)
    for name in ("backend", "frontend"):
        kn("rollout", "status", f"deployment/{name}", "--timeout=300s", timeout=330)
    wait_for("web entry point", lambda: call("/health")[0] == 200, 60)


def deploy_monitoring():
    say("deploy Metrics Server, Prometheus, Grafana")
    apply(manifest("metrics-server"))
    apply(configmap("grafana-dashboards", {"studio-k8s.json": (HERE / "grafana-dashboard.json").read_text(encoding="utf-8")}))
    apply(manifest("60-monitoring"))
    for name in ("prometheus", "postgres-exporter", "grafana"):
        kn("rollout", "status", f"deployment/{name}", "--timeout=600s", timeout=660)
    k("-n", "kube-system", "rollout", "status", "deployment/metrics-server", "--timeout=300s", timeout=330)


def enable_hpa():
    apply(manifest("50-hpa"))

    def active():
        conditions = get("hpa", "backend").get("status", {}).get("conditions", [])
        return any(c["type"] == "ScalingActive" and c["status"] == "True" for c in conditions)
    wait_for("HPA reads CPU metrics", active, 240, 5)


# --- probes and measurements -------------------------------------------------

def wait_for(label, test, seconds, interval=1.0):
    started, last = time.monotonic(), None
    while time.monotonic() - started < seconds:
        try:
            if test():
                return round(time.monotonic() - started, 1)
        except (OSError, Failed, KeyError, ValueError, IndexError) as error:
            last = error
        time.sleep(interval)
    raise Failed(f"Timed out after {seconds}s: {label} {last or ''}")


def call(path, body=None, timeout=10):
    """One request, never retried. Status 0 means the connection itself failed."""
    request = Request(WEB + path, data=None if body is None else json.dumps(body).encode(),
                      headers={"Content-Type": "application/json"})
    try:
        with urlopen(request, timeout=timeout) as response:
            return response.status, json.load(response)
    except HTTPError as error:
        error.read()
        return error.code, None
    except (OSError, ValueError):
        return 0, None


def turn(room, request_id):
    return call(f"/conversations/{room}/messages", {
        "prompt": "쿠버네티스 검증: 계획을 제안하고 검토하세요.", "provider": "mock", "planner_provider": "mock",
        "reviewer_provider": "mock", "mode": "collaboration", "request_id": request_id})


def query(expression):
    with urlopen(PROM + "/api/v1/query?" + urlencode({"query": expression}), timeout=5) as response:
        return json.load(response)["data"]["result"]


def scalar(expression, default=None):
    values = query(expression)
    if len(values) != 1:
        if default is not None:
            return default
        raise Failed("Missing or ambiguous metric: " + expression)
    return float(values[0]["value"][1])


def pods(app="backend"):
    found = []
    for item in get("pods", "-l", f"app={app}")["items"]:
        status = next(iter(item["status"].get("containerStatuses", [])), {})
        found.append({"name": item["metadata"]["name"], "node": item["spec"].get("nodeName"),
                      "ready": bool(status.get("ready")) and "deletionTimestamp" not in item["metadata"],
                      "terminating": "deletionTimestamp" in item["metadata"],
                      "running": "running" in status.get("state", {}),
                      "restarts": status.get("restartCount", 0), "container": status.get("containerID", "").split("//")[-1]})
    return found


def ready(count, app="backend"):
    live = [p for p in pods(app) if not p["terminating"]]
    return len(live) == count and all(p["ready"] for p in live)


def sql(statement):
    command = 'psql -X -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -At'
    return kn("exec", "-i", "postgres-0", "--", "sh", "-c", command, data=statement.encode()).strip()


INTEGRITY = """
SELECT json_build_object(
 'conversations', (SELECT count(*) FROM studio.conversations),
 'completed_turns', (SELECT count(*) FROM studio.conversations WHERE version = 1),
 'unexpected_versions', (SELECT count(*) FROM studio.conversations WHERE version NOT IN (0, 1)),
 'messages', (SELECT count(*) FROM studio.messages),
 'broken_conversations', (SELECT count(*) FROM (
   SELECT c.conversation_id FROM studio.conversations c LEFT JOIN studio.messages m USING (conversation_id)
   GROUP BY c.conversation_id, c.version
   HAVING count(m.message_id) <> 3 * c.version OR coalesce(max(m.ordinal), 0) <> 3 * c.version
     OR count(*) FILTER (WHERE m.role = 'user') <> c.version) broken),
 'executions_completed', (SELECT count(*) FROM studio.executions WHERE state = 'completed'),
 'executions_not_completed', (SELECT count(*) FROM studio.executions WHERE state <> 'completed'),
 'non_mock_messages', (SELECT count(*) FROM studio.messages WHERE role = 'assistant' AND provider_id <> 'mock'),
 'deadlocks', (SELECT deadlocks FROM pg_stat_database WHERE datname = current_database()));
"""


def integrity():
    data = json.loads(sql(INTEGRITY))
    data["consistent"] = (data["broken_conversations"] == data["unexpected_versions"] == data["non_mock_messages"] == 0
                          and data["executions_completed"] == data["completed_turns"])
    return data


class Traffic:
    """Steady writes without retries; later every acknowledged turn must exist."""

    def __init__(self, workers=4):
        self.stop, self.log, self.acknowledged = threading.Event(), [], []
        self.pool = ThreadPoolExecutor(workers)
        self.jobs = [self.pool.submit(self.work) for _ in range(workers)]

    def work(self):
        while not self.stop.is_set():
            status, room = call("/conversations", {})
            self.log.append((time.monotonic(), status))
            if status == 201:
                status, _ = turn(room["conversation_id"], str(uuid4()))
                self.log.append((time.monotonic(), status))
                if status == 200:
                    self.acknowledged.append(room["conversation_id"])
            self.stop.wait(.1)

    def finish(self):
        self.stop.set()
        for job in self.jobs:
            job.result()
        self.pool.shutdown()
        failures = [(moment, status) for moment, status in self.log if status not in (200, 201)]
        counts = {}
        for _, status in failures:
            counts[str(status)] = counts.get(str(status), 0) + 1
        rooms = "','".join(self.acknowledged)  # server-generated UUIDs only
        saved = int(sql(f"SELECT count(*) FROM studio.conversations c WHERE version = 1 AND 3 = (SELECT count(*) FROM "
                        f"studio.messages m WHERE m.conversation_id = c.conversation_id) AND conversation_id IN ('{rooms}');"))
        return {"requests": len(self.log), "failed": len(failures), "failed_by_status": counts,
                "failure_window_s": round(failures[-1][0] - failures[0][0], 1) if failures else 0,
                "acknowledged_turns": len(self.acknowledged), "acknowledged_turns_saved": saved,
                "acknowledged_loss": len(self.acknowledged) - saved}


def distribution(action):
    """API requests per Pod, read from each Pod's own metrics endpoint."""
    def read():
        code = ("from urllib.request import urlopen as u;print(sum(float(l.split()[-1]) for l in "
                "u('http://127.0.0.1:9100/metrics').read().decode().splitlines() "
                "if l.startswith('studio_http_requests_total') and 'route=\"/conversations\"' in l))")
        return {p["name"]: float(kn("exec", p["name"], "-c", "backend", "--", "python", "-c", code)) for p in pods() if p["ready"]}
    before = read()
    action()
    after = read()
    return {name: int(after[name] - before.get(name, 0)) for name in after}


# --- verification phases -----------------------------------------------------

def phase_deploy(report):
    objects = {}
    for item in get("deployment,statefulset,service,configmap,secret,pvc,networkpolicy")["items"]:
        objects.setdefault(item["kind"], []).append(item["metadata"]["name"])
    pvc = get("pvc", "data-postgres-0")
    probes = {}
    for app in ("backend", "frontend", "postgres"):
        item = json.loads(kn("get", "pods", "-l", f"app={app}", "-o", "json"))["items"][0]
        probes[app] = [p for p in ("startupProbe", "readinessProbe", "livenessProbe") if p in item["spec"]["containers"][0]]
    status, _ = call("/health")
    room = call("/conversations", {})[1]["conversation_id"]
    saved = turn(room, str(uuid4()))[0]
    # App Pods must not reach the internet; the frontend must not reach the DB.
    egress = kn("exec", "deploy/backend", "-c", "backend", "--", "python", "-c",
                "import socket\ntry:\n socket.create_connection(('1.1.1.1',443),4);print('open')\nexcept OSError:print('blocked')").strip()
    database = kn("exec", "deploy/frontend", "--", "sh", "-c",
                  "nc -z -w 4 postgres 5432 && echo open || echo blocked").split()[-1]
    report["deploy"] = {"objects": objects, "pvc": {"phase": pvc["status"]["phase"], "class": pvc["spec"]["storageClassName"]},
                        "probes": probes, "health_through_nginx": status, "mock_collaboration": saved,
                        "backend_internet_egress": egress, "frontend_to_db": database,
                        "ok": status == saved == 200 and pvc["status"]["phase"] == "Bound"
                        and egress == database == "blocked" and all(len(p) == 3 for p in probes.values())}


def phase_scale(report):
    kn("scale", "deployment/backend", "--replicas=3")
    seconds = wait_for("3 Ready backends", lambda: ready(3), 180)
    time.sleep(12)  # Nginx refreshes the headless record every 5s

    def requests():
        for _ in range(90):
            if call("/conversations", {})[0] != 201:
                raise Failed("Request failed while Pods were stable")
    spread = distribution(requests)
    # The same request ID, concurrently, across Pods: at most one stored turn.
    room, request_id = call("/conversations", {})[1]["conversation_id"], str(uuid4())
    with ThreadPoolExecutor(6) as pool:
        statuses = sorted(s for s, _ in pool.map(lambda _: turn(room, request_id), range(6)))
    history = call(f"/conversations/{room}")[1]
    report["scale"] = {"seconds_1_to_3_ready": seconds, "nodes": sorted({p["node"] for p in pods()}),
                       "requests_per_pod": spread, "same_request_id_statuses": statuses,
                       "same_request_id_messages": len(history["messages"]),
                       "ok": len(spread) == 3 and min(spread.values()) > 0 and set(statuses) <= {200, 409}
                       and 200 in statuses and len(history["messages"]) == 3 and history["version"] == 1}


def phase_heal(report):
    results = report["heal"] = {}
    # 1. SIGKILL the container process on its node: kubelet restarts it in place.
    victim = next(p for p in pods() if p["ready"])
    traffic = Traffic()
    time.sleep(3)
    pid = json.loads(run(["docker", "exec", victim["node"], "crictl", "inspect", victim["container"]]))["info"]["pid"]
    run(["docker", "exec", victim["node"], "bash", "-c", f"kill -9 {int(pid)}"])

    def restarted():
        now = next(p for p in pods() if p["name"] == victim["name"])
        return now["restarts"] > victim["restarts"] and now["ready"] and ready(3)
    seconds = wait_for("killed container restarted", restarted, 180, .5)
    time.sleep(8)
    results["container_sigkill"] = {"recovery_s": seconds, **traffic.finish()}
    # 2. Force-delete a Pod: the ReplicaSet creates a different one.
    names = {p["name"] for p in pods()}
    victim = next(p for p in pods() if p["ready"])
    traffic = Traffic()
    time.sleep(3)
    kn("delete", "pod", victim["name"], "--grace-period=0", "--force")
    seconds = wait_for("replacement Pod Ready", lambda: ready(3) and {p["name"] for p in pods()} - names, 180, .5)
    time.sleep(8)
    results["pod_force_delete"] = {"recovery_s": seconds, "replacement_created": True, **traffic.finish()}
    # 3. Restart PostgreSQL: data stays on the PVC, backends are not restarted.
    before, restarts = integrity(), sum(p["restarts"] for p in pods())
    uid = get("pod", "postgres-0")["metadata"]["uid"]
    kn("delete", "pod", "postgres-0", "--wait=false")
    wait_for("new postgres-0", lambda: get("pod", "postgres-0")["metadata"]["uid"] != uid and ready(1, "postgres"), 180, .5)
    seconds = wait_for("API recovered after DB restart", lambda: call("/health")[0] == 200 and ready(3), 120)
    after = integrity()
    results["postgres_restart"] = {
        "api_recovery_after_db_ready_s": seconds,
        "data_preserved": all(before[key] == after[key] for key in ("conversations", "messages", "executions_completed")),
        "conversations": after["conversations"], "messages": after["messages"],
        "backend_restarts_caused": sum(p["restarts"] for p in pods()) - restarts}
    results["ok"] = (all(results[key]["acknowledged_loss"] == 0 for key in ("container_sigkill", "pod_force_delete"))
                     and results["postgres_restart"]["data_preserved"]
                     and results["postgres_restart"]["backend_restarts_caused"] == 0)


def phase_monitoring(report):
    wait_for("Prometheus targets", lambda: scalar('count(up{job="fastapi"} == 1)') >= 1 and scalar("pg_up") == 1
             and scalar('min(up{job="cadvisor"})') == 1 and query('container_memory_working_set_bytes{container="backend"}'), 120, 3)
    data = json.loads(kn("get", "secret", "studio-grafana", "-o", "json"))["data"]
    import base64
    token = base64.b64encode(b":".join(base64.b64decode(data[key]) for key in ("GF_SECURITY_ADMIN_USER", "GF_SECURITY_ADMIN_PASSWORD"))).decode()

    def grafana(path):
        with urlopen(Request("http://127.0.0.1:23001" + path, headers={"Authorization": "Basic " + token}), timeout=10) as response:
            return json.load(response)
    dashboard = grafana("/api/dashboards/uid/studio-k8s")["dashboard"]
    proxied = grafana("/api/datasources/proxy/uid/studio-prometheus/api/v1/query?" + urlencode({"query": "pg_up"}))
    top = kn("top", "pods", "--no-headers", check=False)
    report["monitoring"] = {
        "targets": {f'{t["metric"]["job"]}': 0 for t in query("up")}, "grafana_dashboard": dashboard["title"],
        "grafana_panels": len(dashboard["panels"]), "grafana_reads_prometheus": proxied["data"]["result"][0]["value"][1] == "1",
        "kubectl_top": top[1].strip().splitlines(), "ok": top[0] == 0 and len(dashboard["panels"]) > 0}
    for target in query("up"):
        report["monitoring"]["targets"][target["metric"]["job"]] += int(float(target["value"][1]))


def overloads():
    """Same stop limits as loadtest/run.py, measured per Pod from Prometheus."""
    found = []
    if scalar("pg_up") != 1 or scalar('min(up{job="cadvisor"})') != 1 or scalar('count(up{job="fastapi"} == 1)', 0) < 1:
        raise Failed("Monitoring target or PostgreSQL unavailable")
    if scalar("sum(pg_stat_database_numbackends)") / scalar("max(pg_settings_max_connections)") > .85:
        found.append("PostgreSQL connections >85%")
    cpu = [(r["metric"]["pod"], float(r["value"][1]) / 2) for r in query('rate(process_cpu_seconds_total{job="fastapi"}[20s])')]
    limits = {"postgres": 2, "frontend": 1, "k6": 1}
    cpu += [(r["metric"]["pod"], float(r["value"][1]) / limits[r["metric"]["container"]]) for r in
            query('sum by (pod, container) (rate(container_cpu_usage_seconds_total{container=~"postgres|frontend|k6"}[30s]))')]
    found += [pod + ": CPU >95% limit" for pod, ratio in cpu if ratio > .95]
    for r in query('max by (pod, container) (container_memory_working_set_bytes{container=~"backend|postgres|frontend|k6"})'):
        if float(r["value"][1]) / (MEMORY[r["metric"]["container"]] * 1024**2) > .90:
            found.append(r["metric"]["pod"] + ": memory >90% limit")
    return found


def parse_summary(log):
    """k6 prints other lines around the handleSummary JSON; take the JSON object."""
    for match in re.finditer(r"^\{", log, re.M):
        try:
            value, _ = json.JSONDecoder().raw_decode(log[match.start():])
        except ValueError:
            continue
        if isinstance(value, dict) and "metrics" in value:
            return value
    raise Failed("k6 summary not found")


def prepare_k6():
    """Do slow or failure-prone setup before any run deadline starts counting."""
    apply(configmap("k6-scripts", {"scenarios.js": (ROOT / "loadtest/scenarios.js").read_text(encoding="utf-8")}))
    for node in sorted({p["node"] for p in pods("frontend") + pods() if p["node"]}):
        run(["docker", "exec", node, "bash", "-c",
             f"crictl inspecti {K6_IMAGE} >/dev/null 2>&1 || crictl pull {K6_IMAGE}"])


def start_problem():
    """Why the k6 Pod is not running (missing volume, image, scheduling...)."""
    events = [e for e in get("events", "--field-selector", "type=Warning")["items"]
              if e["involvedObject"]["name"].startswith("k6-")]
    events.sort(key=lambda e: e.get("lastTimestamp") or e.get("eventTime") or "")
    return f'{events[-1]["reason"]}: {events[-1]["message"]}' if events else "no warning event"


def k6(folder, label, vus, seconds, watch_hpa=False):
    """One k6 Job under the watchdog. A stop is recorded and never retried."""
    kn("delete", "job", "k6", "--ignore-not-found", "--wait=true")
    prepare_k6()
    say(f"k6 {label}: {vus} VU, {seconds}s")
    before, started = integrity(), time.monotonic()
    apply(manifest("k6-job", K6_DEADLINE=seconds + 90, K6_RUN=label, K6_VUS=vus, K6_DURATION=f"{seconds}s"))
    previous, timeline, reason, load_start = {}, [], None, None
    while True:
        job = get("job", "k6").get("status", {})
        done = {c["type"] for c in job.get("conditions", []) if c["status"] == "True"} & {"Complete", "Failed"}
        sample = {"t": round(time.monotonic() - started, 1), "ready": sum(p["ready"] for p in pods())}
        if done:
            break
        if load_start is None and any(p["running"] for p in pods("k6")):
            load_start = sample["t"]
        sample["load"] = load_start is not None
        if watch_hpa:
            status = get("hpa", "backend").get("status", {})
            metrics = [m["resource"]["current"].get("averageUtilization") for m in status.get("currentMetrics") or [] if "resource" in m]
            sample.update(cpu_pct=metrics[0] if metrics else None, desired=status.get("desiredReplicas"))
        try:
            limits = overloads()
        except (OSError, Failed, KeyError, ValueError) as error:
            limits = ["Monitoring unavailable: " + str(error)[:120]]
        previous, exceeded = sustained(previous, limits, time.monotonic())
        sample["limits"] = limits
        timeline.append(sample)
        if load_start is None and sample["t"] > K6_START_LIMIT:
            reason = f"k6 did not start within {K6_START_LIMIT}s: {start_problem()}"
            break
        if exceeded or time.monotonic() - started > seconds + 90:
            reason = "Safety stop: " + (", ".join(exceeded) or "deadline")
            break
        time.sleep(1.5)
    pod = pods("k6")
    log = kn("logs", pod[0]["name"], check=False)[1] if pod else ""
    (folder / f"{label}.log").write_text(log, encoding="utf-8")
    (folder / f"{label}-timeline.json").write_text(json.dumps(timeline), encoding="utf-8")
    result = {"label": label, "vus": vus, "seconds": seconds, "status": "aborted" if reason else "completed",
              "start_delay_s": load_start,
              "ready_min": min((s["ready"] for s in timeline), default=0), "ready_max": max((s["ready"] for s in timeline), default=0),
              "scale_events": [s for i, s in enumerate(timeline) if i == 0 or s["ready"] != timeline[i - 1]["ready"]]}
    if reason:
        result["reason"] = reason
        kn("delete", "job", "k6", "--wait=true")
        return result, timeline
    if "Failed" in done:
        result.update(status="aborted", reason="k6 threshold or Job failure; see log")
        if '"metrics"' not in log:  # stopped before k6 could write its summary
            return result, timeline
    summary = parse_summary(log)
    values = {name: metric["values"] for name, metric in summary["metrics"].items()}
    duration = values["http_req_duration"]
    time.sleep(2)
    after = integrity()
    # Every finished iteration contains exactly one answered collaboration turn.
    turns = int(values["iterations"]["count"])
    stored = after["completed_turns"] - before["completed_turns"]
    result.update(
        requests=values["http_reqs"]["count"], rps=round(values["http_reqs"]["rate"], 1),
        avg_ms=round(duration["avg"], 1), p95_ms=round(duration["p(95)"], 1), p99_ms=round(duration["p(99)"], 1),
        http_error_rate=values["http_req_failed"]["rate"], rate_5xx=values["server_errors"]["rate"],
        invalid_rate=values["invalid_responses"]["rate"], k6_finished_iterations=turns, db_new_turns=stored,
        # Requests cut off when k6 ends may be stored without a client answer, never the reverse.
        acknowledged_loss=max(0, turns - stored), integrity=after,
        deadlocks=after["deadlocks"] - before["deadlocks"])
    return result, timeline


def healthy(result):
    return (result["status"] == "completed" and result["acknowledged_loss"] == 0 and result["integrity"]["consistent"]
            and result["deadlocks"] == 0)


def phase_load(report, folder, seconds):
    runs = report["load"] = {"runs": []}
    for replicas in (1, 3):
        kn("scale", "deployment/backend", f"--replicas={replicas}")
        wait_for(f"{replicas} backends", lambda: ready(replicas) and len(pods()) == replicas, 240)
        time.sleep(12)
        warmup, _ = k6(folder, f"fixed-{replicas}-warmup", 10, 10)
        if warmup["status"] != "completed":
            raise Failed("Warm-up stopped: " + warmup["reason"])
        for vus in (10, 50):
            result, _ = k6(folder, f"fixed-{replicas}-vu{vus}", vus, seconds)
            result["replicas"] = replicas
            runs["runs"].append(result)
            if result["status"] != "completed":
                runs["ok"] = False
                return  # never escalate after a stop
    runs["ok"] = all(healthy(r) for r in runs["runs"])


def phase_hpa(report, folder, seconds):
    enable_hpa()
    wait_for("HPA minimum (2 idle Pods)", lambda: ready(2) and len(pods()) == 2, 420, 3)
    # Fixed 1-replica runs must not leave stale CPU samples that trigger scaling.
    result, timeline = k6(folder, "hpa-vu50", 50, seconds, watch_hpa=True)
    # Counted from the moment k6 runs, not from Job creation.
    first = next((round(s["t"] - result["start_delay_s"], 1) for s in timeline if s["load"] and s["ready"] > 2), None)
    peak = max((s["cpu_pct"] for s in timeline if s.get("cpu_pct") is not None), default=None)
    say("load finished; waiting for scale-in")
    try:
        if first is None:
            raise Failed("never scaled out")
        down = wait_for("scale-in to 2", lambda: ready(2) and len([p for p in pods() if not p["terminating"]]) == 2, 420, 3)
    except Failed:
        down = None
    events = [e["message"] for e in get("events", "--field-selector", "involvedObject.name=backend,reason=SuccessfulRescale")["items"]]
    report["hpa"] = {**result, "first_extra_ready_s": first, "peak_cpu_pct": peak, "scale_in_s": down, "events": events,
                     "ok": healthy(result) and first is not None and down is not None}


def phase_regression(report, folder):
    tests = {}
    for name in ("tests.run_offline", "loadtest.check_postgres_regressions"):
        say("regression " + name)
        code, out, err = run([sys.executable, "-B", "-m", name], check=False, timeout=900)
        (folder / (name + ".log")).write_text(out + err, encoding="utf-8")
        text = out + err
        count = re.findall(r"Ran (\d+) tests?", text)
        skipped = re.findall(r"skipped=(\d+)", text)
        tests[name] = {"exit": code, "ran": int(count[-1]) if count else None, "skipped": int(skipped[-1]) if skipped else 0}
    report["regression"] = {**tests, "ok": all(t["exit"] == 0 and t["ran"] for t in tests.values())}


def seen(value, unit):
    return "관측되지 않음" if value is None else f"{value}{unit}"


def write_report(folder, report):
    (folder / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    names = {"deploy": "기본 배포·프로브·PVC·네트워크 차단", "scale": "수평 확장 1→3·요청 분산·멱등성", "heal": "강제 종료 후 자동 복구",
             "monitoring": "Metrics Server·Prometheus·Grafana", "load": "k6 고정 1/3 Pod", "hpa": "HPA 자동 확장·축소", "regression": "회귀 테스트"}
    lines = ["# Kubernetes 검증 결과", "", f"`python -m k8s.studio verify`가 실행 `{folder.name}`의 측정값으로 자동 생성한 문서입니다.", "",
             "환경: " + ", ".join(f"{key}={value}" for key, value in report.get("host", {}).items()), "", "|단계|결과|", "|---|---|"]
    for key, label in names.items():
        phase = report.get(key)
        lines.append(f"|{label}|{'미실행' if phase is None else '통과' if phase.get('ok') else '실패/미충족'}|")
    if report.get("error"):
        lines += ["", "중단 원인: `" + report["error"].replace("`", "'").replace("\n", " ")[:600] + "`"]
    for key, label in names.items():
        if report.get(key, {}).get("error"):
            lines += ["", f"{label} 오류: `" + " ".join(report[key]["error"].replace("`", "'").split()) + "`"]
    heal = report.get("heal", {})
    if heal:
        lines += ["", "## 자동 복구", "", "|시나리오|복구 시간|요청/실패|응답 확인된 저장의 유실|", "|---|---:|---:|---:|"]
        for key, label in (("container_sigkill", "컨테이너 SIGKILL"), ("pod_force_delete", "Pod 강제 삭제")):
            if key in heal:
                h = heal[key]
                lines.append(f"|{label}|{h['recovery_s']}s|{h['requests']}/{h['failed']} {h['failed_by_status'] or ''}|{h['acknowledged_loss']}/{h['acknowledged_turns']}|")
        if "postgres_restart" in heal:
            h = heal["postgres_restart"]
            lines.append(f"\nPostgreSQL Pod 재생성: PVC 데이터 유지 {h['data_preserved']} (대화 {h['conversations']}, 메시지 {h['messages']}), 백엔드 재시작 유발 {h['backend_restarts_caused']}회.")
    measured = report.get("load", {}).get("runs", []) + ([report["hpa"]] if "label" in report.get("hpa", {}) else [])
    if measured:
        lines += ["", "## k6", "", "|실행|Ready Pod|VU|초|상태|RPS|평균 ms|p95|p99|HTTP 오류|5xx|유실|교착|", "|---|---|---:|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
        for r in measured:
            cells = [r["label"], f"{r['ready_min']}~{r['ready_max']}", r["vus"], r["seconds"], r["status"]]
            cells += [r.get(key, "-") for key in ("rps", "avg_ms", "p95_ms", "p99_ms")]
            cells += [f"{r[key]:.2%}" if key in r else "-" for key in ("http_error_rate", "rate_5xx")]
            cells += [r.get("acknowledged_loss", "-"), r.get("deadlocks", "-")]
            lines.append("|" + "|".join(map(str, cells)) + "|")
        for r in measured:
            if r.get("reason"):
                lines += ["", f"{r['label']} 중단: {r['reason']}"]
    if "label" in report.get("hpa", {}):
        h = report["hpa"]
        lines += ["", f"HPA: 최고 CPU 사용률 {seen(h['peak_cpu_pct'], '%')} (목표 60%), 부하 시작 후 추가 Pod Ready까지 {seen(h['first_extra_ready_s'], 's')}, 부하 종료 후 2개로 축소까지 {seen(h['scale_in_s'], 's')}. 이벤트: " + (" / ".join(h["events"]) or "없음")]
    if "regression" in report:
        lines += ["", "회귀: " + ", ".join(f"`{key}` 실행 {t['ran']} / 제외 {t['skipped']} / 종료 코드 {t['exit']}" for key, t in report["regression"].items() if key != "ok")]
    lines += ["", "각 조건 1회 측정이며 Mock AI·단일 PC 기준입니다. 실제 AI 지연이나 운영 처리량을 뜻하지 않습니다.", ""]
    (HERE / "RESULTS.md").write_text("\n".join(lines), encoding="utf-8")


def diagnostics(folder):
    for name, args in {"pods": ["get", "pods", "-o", "wide"], "describe": ["describe", "pods"],
                       "events": ["get", "events", "--sort-by=.lastTimestamp"], "hpa": ["describe", "hpa"],
                       "backend": ["logs", "-l", "app=backend", "--tail=80", "--prefix", "--all-containers"],
                       "frontend": ["logs", "-l", "app=frontend", "--tail=80", "--prefix"],
                       "postgres": ["logs", "-l", "app=postgres", "--tail=80"]}.items():
        try:
            _, out, err = kn(*args, check=False, timeout=60)
            (folder / f"final-{name}.txt").write_text(out + err, encoding="utf-8")
        except (OSError, Failed, subprocess.SubprocessError):
            pass


def down(images=True):
    """Delete only this cluster and only images tagged by this tool."""
    if cluster_exists():
        kind("delete", "cluster", "--name", CLUSTER, "--kubeconfig", LOCAL / "kubeconfig")
    (LOCAL / "kubeconfig").unlink(missing_ok=True)
    if images:
        tags = run(["docker", "images", "--format", "{{.Repository}}:{{.Tag}}"]).split()
        mine = [t for t in tags if re.fullmatch(r"multi-ai-studio-(backend|frontend):k8s-[0-9a-z]+", t)]
        if mine:
            run(["docker", "rmi", *mine], check=False)
    say("removed kind cluster, its volumes and k8s-* image tags")


def verify(args):
    host = preflight()
    if cluster_exists():
        raise Failed("기존 클러스터가 있습니다. `python -m k8s.studio down` 후 다시 실행하세요.")
    folder = RESULTS / time.strftime("%Y%m%d-%H%M%S")
    folder.mkdir(parents=True)
    report = {"host": host}
    try:
        create_cluster()
        deploy(build_images())
        for name, function, extra in (  # must-have features first
                ("deploy", phase_deploy, ()), ("scale", phase_scale, ()), ("heal", phase_heal, ()),
                ("monitoring", phase_monitoring, ()), ("load", phase_load, (folder, args.duration)),
                ("hpa", phase_hpa, (folder, args.hpa_duration))):
            say("verify " + name)
            try:
                if name == "monitoring":
                    deploy_monitoring()
                function(report, *extra)
            except (Failed, OSError, LookupError, ValueError, TypeError, subprocess.SubprocessError) as error:
                # Keep partial evidence, mark the phase failed, still test independent phases.
                report.setdefault(name, {}).update(ok=False, error=f"{type(error).__name__}: {error}"[:800])
                diagnostics(folder)
            write_report(folder, report)
            say(f"{name}: {'PASS' if report[name].get('ok') else 'NOT MET ' + report[name].get('error', '')}")
    except BaseException as error:
        report["error"] = f"{type(error).__name__}: {error}"
        say("STOPPED " + report["error"])
        if not isinstance(error, (Exception, KeyboardInterrupt)):
            raise
    finally:
        diagnostics(folder)
        write_report(folder, report)
        if args.keep:
            say("cluster kept; remove it later with: python -m k8s.studio down")
        else:
            down()
    if not isinstance(report.get("error"), str) or not report["error"].startswith("KeyboardInterrupt"):
        phase_regression(report, folder)
        write_report(folder, report)
    say(f"report: {HERE / 'RESULTS.md'}  raw: {folder}")
    done = [report.get(name, {}).get("ok") for name in ("deploy", "scale", "heal", "monitoring", "load", "hpa", "regression")]
    return 0 if all(done) and "error" not in report else 1


def access():
    import base64
    data = json.loads(kn("get", "secret", "studio-grafana", "-o", "json"))["data"]
    print("Web        http://127.0.0.1:28080\nPrometheus http://127.0.0.1:29091\n"
          "Grafana    http://127.0.0.1:23001  admin / " + base64.b64decode(data["GF_SECURITY_ADMIN_PASSWORD"]).decode() + "  (이 클러스터 전용 임시 비밀번호)")
    print(f'kubectl    "{tool("kubectl")}" --kubeconfig "{LOCAL / "kubeconfig"}" -n {NS} get pods')


def main():
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(errors="replace")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=["check", "up", "verify", "access", "down"])
    parser.add_argument("--keep", action="store_true", help="verify: keep the cluster for inspection")
    parser.add_argument("--duration", type=int, default=30, help="seconds per fixed k6 run")
    parser.add_argument("--hpa-duration", type=int, default=150)
    args = parser.parse_args()
    if min(args.duration, args.hpa_duration) < 10:
        parser.error("durations must be at least 10 seconds")
    try:
        if args.command == "check":
            print(json.dumps(preflight(new_cluster=False), ensure_ascii=False, indent=2))
        elif args.command == "up":
            exists = cluster_exists()
            preflight(new_cluster=not exists)
            if not exists:
                create_cluster()
            deploy(build_images())
            deploy_monitoring()
            enable_hpa()
            access()
        elif args.command == "verify":
            return verify(args)
        elif args.command == "access":
            access()
        else:
            down()
    except (Failed, OSError, subprocess.SubprocessError) as error:
        print(f"오류: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
