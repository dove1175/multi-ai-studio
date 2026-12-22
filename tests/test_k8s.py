"""Offline checks for the local Kubernetes manifests and their runner."""

import json
from pathlib import Path
import re
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from k8s import studio

MANIFESTS = {p.stem: p.read_text(encoding="utf-8") for p in (studio.HERE / "manifests").glob("*.yaml")}


class ManifestTests(unittest.TestCase):
    def test_only_mock_providers_and_no_credentials_in_files(self):
        config = MANIFESTS["00-config"]
        for key in ("STUDIO_PROVIDER", "STUDIO_PLANNER_PROVIDER", "STUDIO_REVIEWER_PROVIDER"):
            self.assertIn(f"  {key}: mock\n", config)
        for name, text in MANIFESTS.items():
            self.assertNotIn("API_KEY", text, name)
            self.assertNotIn("kind: Secret", text, name)
            self.assertNotIn("hostPath", text, name)

    def test_proxy_peer_check_requires_headless_frontend(self):
        # LocalOnlyMiddleware compares the peer with the addresses of "frontend".
        service = MANIFESTS["30-frontend"].split("---")[0]
        self.assertIn("  name: frontend\n", service)
        self.assertIn("clusterIP: None", service)

    def test_service_links_cannot_override_postgres_port(self):
        for name in ("10-postgres", "20-backend", "30-frontend"):
            self.assertIn("enableServiceLinks: false", MANIFESTS[name])

    def test_every_app_has_three_probes_and_liveness_ignores_the_database(self):
        for name in ("10-postgres", "20-backend", "30-frontend"):
            for probe in ("startupProbe", "readinessProbe", "livenessProbe"):
                self.assertIn(probe + ":", MANIFESTS[name], name)
        liveness = MANIFESTS["20-backend"].split("livenessProbe:")[1].split("lifecycle:")[0]
        self.assertIn("probe.py, live]", liveness)

    def test_hpa_connection_budget_and_load_test_never_retries(self):
        maximum = int(MANIFESTS["50-hpa"].split("maxReplicas: ")[1].split()[0])
        self.assertLessEqual(maximum * 10, 85)  # pool of 10 per Pod, stop limit 85/100
        self.assertIn("backoffLimit: 0", MANIFESTS["k6-job"])
        self.assertIn("/scripts/scenarios.js", MANIFESTS["k6-job"])

    def test_published_ports_are_loopback_only(self):
        ports = [line for line in (studio.HERE / "kind-config.yaml").read_text().splitlines() if "hostPort" in line]
        self.assertEqual(len(ports), len(studio.PORTS))
        for line, port in zip(ports, studio.PORTS):
            self.assertIn("listenAddress: 127.0.0.1", line)
            self.assertIn(f"hostPort: {port}", line)

    def test_nginx_config_derives_from_compose_without_write_retries(self):
        text = studio.nginx_config("10.96.0.10")
        self.assertIn("resolver 10.96.0.10 valid=5s", text)
        self.assertIn("server backend.multi-ai-studio.svc.cluster.local:8000 resolve", text)
        self.assertNotIn("127.0.0.11", text)
        self.assertNotIn("proxy_next_upstream error", text)
        self.assertGreaterEqual(text.count("proxy_next_upstream off;"), 3)


    def test_every_referenced_configmap_and_secret_is_created(self):
        # A missing "k6-scripts" once kept every k6 Pod in ContainerCreating.
        source = (studio.HERE / "studio.py").read_text(encoding="utf-8")
        created = set(re.findall(r'(?:configmap|ensure_secret)\("([a-z0-9-]+)"', source))
        referenced = set()
        for name, text in MANIFESTS.items():
            created |= set(re.findall(r"kind: ConfigMap\nmetadata:(?:\n  | \{)name: ([a-z0-9-]+)", text))
            referenced |= set(re.findall(r"(?:configMap|configMapRef|secretRef|secretKeyRef): \{name: ([a-z0-9-]+)", text))
        self.assertIn("k6-scripts", referenced)
        self.assertEqual(referenced - created, set())

    def test_prepulled_k6_image_is_the_one_the_job_runs(self):
        self.assertIn(f"image: {studio.K6_IMAGE}\n", MANIFESTS["k6-job"])


class K6WatchdogTests(unittest.TestCase):
    """Drives studio.k6 with a fake cluster and clock; no Docker needed."""
    SUMMARY = json.dumps({"metrics": {name: {"values": values} for name, values in {
        "http_reqs": {"count": 40, "rate": 4}, "http_req_failed": {"rate": 0}, "server_errors": {"rate": 0},
        "invalid_responses": {"rate": 0}, "iterations": {"count": 10},
        "http_req_duration": {"avg": 1, "p(95)": 2, "p(99)": 3}}.items()}})

    def drive(self, starts_at, ends_at=None, limits=(), seconds=10, **options):
        clock, applied, calls = [0.0], [], []

        def get(kind, *_):
            if kind == "job":
                over = ends_at is not None and clock[0] >= ends_at
                return {"status": {"conditions": [{"type": "Complete", "status": "True"}] if over else []}}
            if kind == "hpa":
                return {"status": {"desiredReplicas": 4, "currentMetrics": [{"resource": {"current": {"averageUtilization": 130}}}]}}
            return {"items": [{"involvedObject": {"name": "k6-x"}, "reason": "FailedMount", "message": "configmap not found"}]}

        def pods(app="backend"):
            up = starts_at is not None and clock[0] >= starts_at
            if app == "k6":
                return [{"name": "k6-x", "node": "w", "running": up, "ready": up}]
            return [{"name": "b", "node": "w", "ready": True}] * (4 if up and clock[0] > starts_at + 20 else 2)

        def kn(*args, **_):
            calls.append(args)
            return (0, self.SUMMARY, "") if args[0] == "logs" else ""
        turns = iter([0, 10])
        timer = SimpleNamespace(monotonic=lambda: clock[0], sleep=lambda s: clock.__setitem__(0, clock[0] + s))
        with tempfile.TemporaryDirectory() as folder, patch.multiple(
                studio, get=get, pods=pods, kn=kn, apply=lambda d: applied.append(d), time=timer, say=lambda _: None,
                run=lambda args, **_: calls.append(tuple(args)), overloads=lambda: list(limits),
                integrity=lambda: {"completed_turns": next(turns), "deadlocks": 0, "consistent": True}):
            result, timeline = studio.k6(Path(folder), "case", 10, seconds, **options)
        return result, timeline, applied, calls, clock[0]

    def test_script_and_image_are_ready_before_the_job_is_created(self):
        result, _, applied, calls, _ = self.drive(starts_at=3, ends_at=18)
        self.assertEqual(applied[0]["metadata"]["name"], "k6-scripts")
        self.assertIn("export default function", applied[0]["data"]["scenarios.js"])
        self.assertIn("kind: Job", applied[1])
        self.assertIn("crictl pull " + studio.K6_IMAGE, next(c for c in calls if c[0] == "docker")[-1])
        self.assertTrue(studio.healthy(result))
        self.assertEqual(result["start_delay_s"], 3)

    def test_pod_that_never_starts_reports_the_real_cause(self):
        result, _, _, calls, elapsed = self.drive(starts_at=None)
        self.assertEqual(result["status"], "aborted")
        self.assertIn("FailedMount: configmap not found", result["reason"])
        self.assertLess(elapsed, 10 + 90)
        self.assertEqual(calls[-1][:3], ("delete", "job", "k6"))

    def test_total_deadline_and_overload_stop_are_unchanged(self):
        result, _, applied, _, elapsed = self.drive(starts_at=30)
        self.assertEqual(result["reason"], "Safety stop: deadline")
        self.assertTrue(100 < elapsed < 104)  # seconds + 90, start-up included
        self.assertIn("activeDeadlineSeconds: 100", applied[1])
        result, _, _, _, elapsed = self.drive(starts_at=0, limits=["b: CPU >95% limit"], seconds=60)
        self.assertIn("CPU >95% limit", result["reason"])
        self.assertLess(elapsed, 18)

    def test_hpa_samples_record_metric_and_desired_replicas(self):
        _, timeline, _, _, _ = self.drive(starts_at=3, ends_at=40, seconds=30, watch_hpa=True)
        self.assertEqual((timeline[0]["cpu_pct"], timeline[0]["desired"]), (130, 4))
        self.assertEqual((timeline[0]["load"], timeline[-1]["load"], timeline[-1]["ready"]), (False, True, 4))


class RunnerTests(unittest.TestCase):
    def test_kubectl_always_uses_the_dedicated_kubeconfig(self):
        with patch("k8s.studio.tool", return_value="kubectl"), patch("k8s.studio.run", return_value="") as run:
            studio.kn("get", "pods")
        self.assertEqual(run.call_args.args[0][1:3], ["--kubeconfig", studio.LOCAL / "kubeconfig"])

    def test_summary_is_found_between_other_log_lines(self):
        log = 'level=info msg="x {"\n{\n "metrics": {"http_reqs": {}},\n "root_group": {}\n}level=warning\n'
        self.assertIn("http_reqs", studio.parse_summary(log)["metrics"])
        with self.assertRaises(studio.Failed):
            studio.parse_summary("aborted before summary")

    def test_checksum_mismatch_is_never_installed(self):
        with tempfile.TemporaryDirectory() as folder, patch("k8s.studio.say"), patch("k8s.studio.urlopen") as opened:
            opened.return_value.__enter__.return_value.read.return_value = b"tampered"
            target = Path(folder) / "kind"
            with self.assertRaises(studio.Failed):
                studio.download("https://example.invalid/kind", target, "0" * 64)
            self.assertFalse(target.exists())

    def verify(self, create=lambda: None, **patches):
        with tempfile.TemporaryDirectory() as folder, patch.multiple(
                studio, RESULTS=Path(folder) / "results", HERE=Path(folder), say=lambda _: None,
                preflight=lambda: {"cpus": 8}, cluster_exists=lambda: False, diagnostics=lambda _: None,
                build_images=lambda: {}, create_cluster=create, deploy=lambda _: None,
                deploy_monitoring=lambda: None, **patches), patch.object(studio, "down") as down:
            code = studio.verify(SimpleNamespace(keep=False, duration=30, hpa_duration=60))
            report = json.loads(next((Path(folder) / "results").glob("*/report.json")).read_text(encoding="utf-8"))
            return code, report, down.call_count, (Path(folder) / "RESULTS.md").read_text(encoding="utf-8")

    def test_failed_phase_is_reported_not_hidden_and_cluster_is_removed(self):
        def passed(name):
            return lambda report, *_: report.update({name: {"ok": True}})

        def broken(report, *_):
            raise studio.Failed("HPA has no metrics")
        code, report, removed, text = self.verify(
            **{f"phase_{n}": passed(n) for n in ("deploy", "scale", "heal", "monitoring", "load", "regression")},
            phase_hpa=broken)
        self.assertEqual((code, removed), (1, 1))
        self.assertFalse(report["hpa"]["ok"])
        self.assertIn("실패/미충족", text)
        self.assertIn("HPA has no metrics", text)

    def test_cluster_creation_failure_still_cleans_up_and_marks_phases_not_run(self):
        def create():
            raise studio.Failed("no nodes")
        code, report, removed, text = self.verify(
            create=create, phase_regression=lambda report, _: report.update(regression={"ok": True}))
        self.assertEqual((code, removed), (1, 1))
        self.assertIn("no nodes", report["error"])
        self.assertIn("미실행", text)


if __name__ == "__main__":
    unittest.main()
