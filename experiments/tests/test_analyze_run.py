import tempfile
import unittest
from pathlib import Path

from analyze_run import TelemetryEvents, analyze_run, load_events


def events_from(*items):
    events = TelemetryEvents()
    events.extend(items)
    return events


class AnalyzeRunTest(unittest.TestCase):
    def test_successful_run_reports_download_and_quality_metrics(self):
        metrics = analyze_run(
            events_from(
                {"event": "playback_state_changed", "timestamp_ms": 0, "state": "Buffering"},
                {"event": "representation_selected", "timestamp_ms": 10, "height": 360},
                {"event": "segment_download_started", "timestamp_ms": 10, "sequence": 0, "attempt": 1},
                {"event": "segment_download_completed", "timestamp_ms": 20, "sequence": 0, "throughput_mbps": 2.0},
                {"event": "representation_selected", "timestamp_ms": 30, "height": 720},
                {"event": "segment_download_started", "timestamp_ms": 30, "sequence": 1, "attempt": 1},
                {"event": "segment_download_completed", "timestamp_ms": 40, "sequence": 1, "throughput_mbps": 4.0},
                {"event": "buffer_level", "timestamp_ms": 45, "seconds": 1.5},
                {"event": "buffer_level", "timestamp_ms": 50, "seconds": 2.5},
                {"event": "playback_state_changed", "timestamp_ms": 5000, "state": "Ended"},
            )
        )

        self.assertEqual(metrics["status"], "Completed")
        self.assertEqual(metrics["segment_attempts"], 2)
        self.assertEqual(metrics["successful_downloads"], 2)
        self.assertEqual(metrics["failed_attempts"], 0)
        self.assertEqual(metrics["quality_choices"], {360: 1, 720: 1})
        self.assertEqual(metrics["quality_switches"], 1)
        self.assertEqual(metrics["final_selected_quality"], 720)
        self.assertEqual(metrics["average_throughput_mbps"], 3.0)
        self.assertEqual(metrics["duration_seconds"], 5.0)
        self.assertEqual(metrics["minimum_observed_buffer_seconds"], 1.5)
        self.assertEqual(metrics["average_observed_buffer_seconds"], 2.0)

    def test_retry_is_a_failed_attempt_but_not_permanent_failure(self):
        metrics = analyze_run(
            events_from(
                {"event": "segment_download_started", "timestamp_ms": 0, "sequence": 3, "attempt": 1},
                {"event": "segment_retry_scheduled", "timestamp_ms": 5, "sequence": 3, "failed_attempt": 1, "next_attempt": 2},
                {"event": "segment_download_started", "timestamp_ms": 255, "sequence": 3, "attempt": 2},
                {"event": "segment_download_completed", "timestamp_ms": 260, "sequence": 3, "throughput_mbps": 5.0},
                {"event": "playback_state_changed", "timestamp_ms": 1000, "state": "Ended"},
            )
        )

        self.assertEqual(metrics["segment_attempts"], 2)
        self.assertEqual(metrics["successful_downloads"], 1)
        self.assertEqual(metrics["failed_attempts"], 1)
        self.assertEqual(metrics["retries"], 1)
        self.assertEqual(metrics["permanently_failed_segments"], 0)

    def test_permanent_failure_is_counted_once(self):
        metrics = analyze_run(
            events_from(
                {"event": "segment_download_started", "timestamp_ms": 0, "sequence": 9, "attempt": 1},
                {"event": "segment_download_failed", "timestamp_ms": 5, "sequence": 9, "attempts": 1, "http_status": 404},
                {"event": "playback_state_changed", "timestamp_ms": 6, "state": "Error"},
            )
        )

        self.assertEqual(metrics["status"], "Failed")
        self.assertEqual(metrics["failed_attempts"], 1)
        self.assertEqual(metrics["permanently_failed_segments"], 1)
        self.assertEqual(metrics["retries"], 0)

    def test_incomplete_run_is_not_reported_as_completed(self):
        metrics = analyze_run(
            events_from(
                {"event": "playback_state_changed", "timestamp_ms": 100, "state": "Buffering"}
            )
        )

        self.assertEqual(metrics["status"], "Incomplete")
        self.assertEqual(metrics["duration_seconds"], 0.1)

    def test_loader_ignores_malformed_and_non_object_lines(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "run.jsonl"
            path.write_text(
                '{"event":"buffer_level","timestamp_ms":0,"seconds":1.0}\n'
                'not json\n'
                '[]\n',
                encoding="utf-8",
            )

            events = load_events(path)

        self.assertEqual(len(events), 1)
        self.assertEqual(events.malformed_lines, 2)
        self.assertEqual(analyze_run(events)["malformed_lines"], 2)


if __name__ == "__main__":
    unittest.main()
