"""Offline checks: safety policy and Grafana ratio/status regressions."""

import json
import tempfile
from pathlib import Path
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from loadtest.run import bytes_value, sustained, validate_config, stop_k6, sample_resources

ROOT = Path(__file__).resolve().parents[1]


class LoadTestSafetyTests(unittest.TestCase):
    def test_config_requires_mock_internal_network_and_disposable_db(self):
        config = {"name": "studio-loadtest", "networks": {"loadtest": {"internal": True}},
                  "services": {"backend": {"environment": {"POSTGRES_HOST": "postgres",
                      "POSTGRES_DB": "studio_loadtest", "STUDIO_PROVIDER": "mock",
                      "STUDIO_PLANNER_PROVIDER": "mock", "STUDIO_REVIEWER_PROVIDER": "mock"}},
                               "postgres": {}}}
        with patch("loadtest.run.compose", return_value=SimpleNamespace(stdout=json.dumps(config))):
            validate_config()
        for key, value in (("POSTGRES_HOST", "production"), ("STUDIO_PROVIDER", "gemini"), ("GEMINI_API_KEY", "test")):
            changed = json.loads(json.dumps(config))
            changed["services"]["backend"]["environment"][key] = value
            with patch("loadtest.run.compose", return_value=SimpleNamespace(stdout=json.dumps(changed))):
                with self.assertRaises(AssertionError):
                    validate_config()
        config["services"]["postgres"]["volumes"] = [{"type": "volume", "source": "production"}]
        with patch("loadtest.run.compose", return_value=SimpleNamespace(stdout=json.dumps(config))):
            with self.assertRaises(AssertionError):
                validate_config()

    def test_backend_cannot_join_external_monitoring_network(self):
        config={"name":"studio-loadtest","networks":{"loadtest":{"internal":True},"observability":{}},
          "services":{"backend":{"networks":{"loadtest":{},"observability":{}},"environment":{
          "POSTGRES_HOST":"postgres","POSTGRES_DB":"studio_loadtest","STUDIO_PROVIDER":"mock",
          "STUDIO_PLANNER_PROVIDER":"mock","STUDIO_REVIEWER_PROVIDER":"mock"}},"postgres":{}}}
        with patch("loadtest.run.compose",return_value=SimpleNamespace(stdout=json.dumps(config))):
            with self.assertRaises(AssertionError):validate_config()

    def test_stop_targets_only_fixed_name_and_test_project_label(self):
        with patch("loadtest.run.command", side_effect=[SimpleNamespace(stdout="test-id\n"), SimpleNamespace()]) as run:
            stop_k6()
        self.assertIn("label=com.docker.compose.project=studio-loadtest", run.call_args_list[0].args[0])
        self.assertEqual(run.call_args_list[1].args[0], ["docker", "stop", "-t", "2", "test-id"])

    def test_resource_metrics_use_lf_even_on_windows(self):
        services=['backend','postgres','frontend','prometheus','postgres-exporter','resources']
        containers=[{"ID":str(i),"Service":s,"State":"running"} for i,s in enumerate(services)]
        stats="\n".join(json.dumps({"ID":str(i),"MemUsage":"1MiB / 64MiB","CPUPerc":"1%","MemPerc":"1%"}) for i in range(len(services)))
        with tempfile.TemporaryDirectory() as folder, patch("loadtest.run.RESULTS",Path(folder)), \
             patch("loadtest.run.compose",return_value=SimpleNamespace(stdout=json.dumps(containers))), \
             patch("loadtest.run.command",return_value=SimpleNamespace(stdout=stats)):
            sample_resources()
            data=(Path(folder)/"resources.prom").read_bytes()
            self.assertNotIn(b"\r",data)
            self.assertIn(b"studio_loadtest_cpu_ratio",data)

    def test_memory_units(self):
        self.assertEqual(bytes_value("1 GiB"), 1024**3)
        self.assertEqual(bytes_value("512 MiB"), 512 * 1024**2)
        self.assertEqual(bytes_value("58.62MiB "), 58.62 * 1024**2)

    def test_overload_requires_same_limit_sustained_and_recovers(self):
        state, exceeded = sustained({}, ["cpu"], 100)
        self.assertFalse(exceeded)
        state, exceeded = sustained(state, ["cpu"], 114)
        self.assertFalse(exceeded)
        _, exceeded = sustained(state, ["cpu"], 115)
        self.assertEqual(exceeded, ["cpu"])
        state, exceeded = sustained(state, ["memory"], 116)
        self.assertFalse(exceeded)
        self.assertEqual(state, {"memory": 116})
        self.assertEqual(sustained(state, [], 117), ({}, []))

    def test_grafana_status_zero_is_red_one_is_green(self):
        dashboard = json.loads((ROOT / "monitoring/grafana/dashboards/studio.json").read_text(encoding="utf-8"))
        for panel in dashboard["panels"][:2]:
            defaults = panel["fieldConfig"]["defaults"]
            values = defaults["mappings"][0]["options"]
            self.assertEqual(values["0"]["color"], "red")
            self.assertEqual(values["1"]["color"], "green")
            self.assertEqual(defaults["thresholds"]["steps"][0]["color"], "red")

    def test_5xx_ratio_not_scaled_twice_or_auto_ranged(self):
        dashboard = json.loads((ROOT / "monitoring/grafana/dashboards/studio.json").read_text(encoding="utf-8"))
        panel = next(p for p in dashboard["panels"] if p["id"] == 5)
        defaults = panel["fieldConfig"]["defaults"]
        self.assertEqual((defaults["unit"], defaults["min"], defaults["max"]), ("percentunit", 0, 1))
        self.assertNotIn("100", panel["targets"][0]["expr"])
