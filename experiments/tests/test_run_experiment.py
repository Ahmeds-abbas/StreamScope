import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import run_experiment as experiment
from run_experiment import aggregate_metrics, percentile_95, summarize_numbers
from scenario_runner import NetworkRestoreError


def run(status, exit_code=0, **metrics):
    return {"exit_code": exit_code, "metrics": {"status": status, **metrics}}


class RunExperimentTest(unittest.TestCase):
    def test_numeric_summary(self):
        result = summarize_numbers([1, 2, 3, 4, 5])
        self.assertEqual(result["mean"], 3.0)
        self.assertEqual(result["median"], 3.0)
        self.assertEqual(result["min"], 1.0)
        self.assertEqual(result["max"], 5.0)
        self.assertAlmostEqual(result["p95"], 4.8)

    def test_percentile_is_deterministic_for_single_and_even_samples(self):
        self.assertEqual(percentile_95([7]), 7)
        self.assertAlmostEqual(percentile_95([1, 2, 3, 4]), 3.85)

    def test_empty_and_invalid_metric_lists_are_unavailable(self):
        self.assertIsNone(summarize_numbers([]))
        self.assertIsNone(summarize_numbers([None, float("nan"), float("inf")]))
        self.assertIsNone(percentile_95([]))

    def test_failed_run_is_recorded_but_excluded_from_numeric_aggregate(self):
        aggregate = aggregate_metrics(
            [
                run("Completed", duration_seconds=10.0, retries=1),
                run("Failed", exit_code=1, duration_seconds=999.0, retries=3),
                run("Completed", duration_seconds=20.0, retries=0),
            ],
            runs_requested=3,
        )

        self.assertEqual(aggregate["completed"], 2)
        self.assertEqual(aggregate["failed_or_incomplete"], 1)
        self.assertAlmostEqual(aggregate["completion_rate_percent"], 200 / 3)
        self.assertEqual(aggregate["numeric_metrics"]["duration_seconds"]["mean"], 15.0)
        self.assertEqual(aggregate["numeric_metrics"]["retries"]["mean"], 0.5)

    def test_missing_optional_metrics_stay_unavailable(self):
        aggregate = aggregate_metrics(
            [run("Completed", duration_seconds=5.0, startup_time_seconds=None)],
            runs_requested=1,
        )

        self.assertIsNone(aggregate["numeric_metrics"]["startup_time_seconds"])
        self.assertIsNone(aggregate["numeric_metrics"]["stall_count"])
        self.assertIsNone(aggregate["numeric_metrics"]["average_throughput_mbps"])

    def test_repetitions_write_unique_telemetry_and_saved_aggregate(self):
        with tempfile.TemporaryDirectory() as directory:
            repo_root = Path(directory)
            scenario_path = repo_root / "scenario.json"
            scenario_path.write_text(
                json.dumps({"name": "test-scenario", "steps": []}),
                encoding="utf-8",
            )

            def fake_scenario(_scenario_path, telemetry_path):
                telemetry_path.write_text(
                    '{"event":"playback_state_changed",'
                    '"timestamp_ms":1000,"state":"Ended"}\n',
                    encoding="utf-8",
                )
                return 0, telemetry_path

            fake_module_path = repo_root / "experiments" / "run_experiment.py"
            with patch.object(experiment, "__file__", str(fake_module_path)):
                with patch.object(experiment, "run_scenario", side_effect=fake_scenario):
                    summary, summary_path = experiment.run_experiment(scenario_path, 3)

            paths = [Path(item["telemetry_file"]) for item in summary["runs"]]
            self.assertEqual(len(set(paths)), 3)
            self.assertTrue(all(path.exists() for path in paths))
            self.assertEqual(summary["aggregate"]["completed"], 3)
            self.assertEqual(summary["aggregate"]["numeric_metrics"]["duration_seconds"]["mean"], 1.0)
            self.assertEqual(json.loads(summary_path.read_text())["runs_requested"], 3)

    def test_unverified_network_restoration_stops_future_repetitions(self):
        with tempfile.TemporaryDirectory() as directory:
            repo_root = Path(directory)
            scenario_path = repo_root / "scenario.json"
            scenario_path.write_text(
                json.dumps({"name": "test-scenario", "steps": []}),
                encoding="utf-8",
            )

            fake_module_path = repo_root / "experiments" / "run_experiment.py"
            with patch.object(experiment, "__file__", str(fake_module_path)):
                with patch.object(
                    experiment,
                    "run_scenario",
                    side_effect=NetworkRestoreError("network still limited"),
                ) as mocked_run:
                    summary, _ = experiment.run_experiment(scenario_path, 3)

            self.assertEqual(mocked_run.call_count, 1)
            self.assertEqual(summary["aggregate"]["not_run"], 2)
            self.assertEqual(summary["aggregate"]["failed_or_incomplete"], 1)
            self.assertEqual(summary["runs"][0]["metrics"]["status"], "Incomplete")


if __name__ == "__main__":
    unittest.main()
