#!/usr/bin/env python3
"""Repeat a StreamScope scenario and aggregate completed-run telemetry."""

import argparse
import json
import math
import statistics
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from analyze_run import analyze_run, load_events
from scenario_runner import NetworkRestoreError, load_scenario, run_scenario


METRICS = {
    "duration_seconds": ("Run duration", " s"),
    "average_throughput_mbps": ("Average throughput", " Mbps"),
    "retries": ("Retries", ""),
    "failed_attempts": ("Failed download attempts", ""),
    "quality_switches": ("Quality switches", ""),
    "startup_time_seconds": ("Startup time", " s"),
    "stall_count": ("Stall count", ""),
    "total_stall_duration_seconds": ("Total stall duration", " s"),
}


def percentile_95(values):
    """Return the 95th percentile by linear interpolation over sorted values.

    The zero-based rank is 0.95 * (n - 1). For [1, 2, 3, 4, 5], this
    interpolates between 4 and 5 and returns 4.8.
    """
    if not values:
        return None

    ordered = sorted(values)
    rank = 0.95 * (len(ordered) - 1)
    lower = math.floor(rank)
    upper = math.ceil(rank)
    weight = rank - lower
    return ordered[lower] * (1.0 - weight) + ordered[upper] * weight


def summarize_numbers(values):
    """Summarize finite numeric samples, or return None if none exist."""
    samples = [
        float(value)
        for value in values
        if isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
    ]

    if not samples:
        return None

    return {
        "samples": len(samples),
        "mean": statistics.mean(samples),
        "median": statistics.median(samples),
        "min": min(samples),
        "max": max(samples),
        "p95": percentile_95(samples),
    }


def aggregate_metrics(run_results, runs_requested):
    """Aggregate only runs that exited cleanly and reached playback Ended."""
    completed = [
        result["metrics"]
        for result in run_results
        if result.get("exit_code") == 0
        and result.get("metrics") is not None
        and result["metrics"].get("status") == "Completed"
    ]

    return {
        "runs_requested": runs_requested,
        "completed": len(completed),
        "failed_or_incomplete": len(run_results) - len(completed),
        "not_run": runs_requested - len(run_results),
        "completion_rate_percent": (
            100.0 * len(completed) / runs_requested if runs_requested else 0.0
        ),
        "numeric_metrics": {
            name: summarize_numbers(metrics.get(name) for metrics in completed)
            for name in METRICS
        },
    }


def run_experiment(scenario_path, runs):
    """Execute a scenario repeatedly, retaining each run's telemetry and metrics."""
    scenario = load_scenario(scenario_path)
    repo_root = Path(__file__).resolve().parents[1]
    timestamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    experiment_id = f"{timestamp}-{uuid4().hex[:8]}"
    telemetry_dir = repo_root / "telemetry" / "runs"
    telemetry_dir.mkdir(parents=True, exist_ok=True)
    results = []

    for index in range(1, runs + 1):
        telemetry_path = (
            telemetry_dir
            / f"{scenario['name']}-{experiment_id}-run-{index:02d}.jsonl"
        )
        result = {
            "run_number": index,
            "telemetry_file": str(telemetry_path),
            "exit_code": None,
            "metrics": None,
            "error": None,
        }
        print(f"\nRun {index}/{runs}", flush=True)
        network_restored = True

        try:
            result["exit_code"], _ = run_scenario(scenario_path, telemetry_path)
        except NetworkRestoreError as error:
            result["error"] = str(error)
            network_restored = False
            print(f"Stopping experiment: {error}", file=sys.stderr)
        except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as error:
            result["error"] = str(error)
            print(f"Run {index} failed: {error}", file=sys.stderr)

        # Preserve a real, unique file even if the player failed before it
        # could create one. The analyzer then records an incomplete run.
        if not telemetry_path.exists():
            telemetry_path.touch(exist_ok=False)

        try:
            result["metrics"] = analyze_run(load_events(telemetry_path))
        except OSError as error:
            result["error"] = str(error)

        results.append(result)
        status = result["metrics"]["status"] if result["metrics"] else "No telemetry"
        print(f"Run {index} status: {status}; telemetry: {telemetry_path}", flush=True)
        if not network_restored:
            break

    aggregate = aggregate_metrics(results, runs)
    summary = {
        "scenario_name": scenario["name"],
        "scenario_file": str(Path(scenario_path).resolve()),
        "timestamp": timestamp,
        "runs_requested": runs,
        "runs": results,
        "aggregate": aggregate,
    }

    summary_dir = repo_root / "telemetry" / "experiments"
    summary_dir.mkdir(parents=True, exist_ok=True)
    summary_path = summary_dir / f"{scenario['name']}-{experiment_id}.json"
    with open(summary_path, "x", encoding="utf-8") as file:
        json.dump(summary, file, indent=2, allow_nan=False)
        file.write("\n")

    return summary, summary_path


def format_summary(summary, summary_path):
    aggregate = summary["aggregate"]
    lines = [
        "StreamScope Experiment Summary",
        "------------------------------",
        f"Scenario: {summary['scenario_name']}",
        f"Runs requested: {aggregate['runs_requested']}",
        f"Completed: {aggregate['completed']}",
        f"Failed/incomplete: {aggregate['failed_or_incomplete']}",
        f"Not run: {aggregate['not_run']}",
        f"Completion rate: {aggregate['completion_rate_percent']:.1f}%",
    ]

    for name, (label, unit) in METRICS.items():
        lines.append(f"\n{label}:")
        stats = aggregate["numeric_metrics"][name]
        if stats is None:
            lines.append("  unavailable (no completed-run samples)")
            continue

        lines.append(f"  samples: {stats['samples']}")
        for key in ("mean", "median", "min", "max", "p95"):
            lines.append(f"  {key}: {stats[key]:.2f}{unit}")

    lines.append("\nTelemetry files:")
    lines.extend(f"  {run['telemetry_file']}" for run in summary["runs"])
    lines.append(f"\nSaved summary: {summary_path}")
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scenario", help="scenario JSON file")
    parser.add_argument("--runs", type=int, required=True, help="number of repetitions")
    args = parser.parse_args()

    if args.runs < 1:
        parser.error("--runs must be at least 1")

    try:
        summary, summary_path = run_experiment(args.scenario, args.runs)
    except (OSError, ValueError, KeyError, json.JSONDecodeError) as error:
        print(f"Experiment setup failed: {error}", file=sys.stderr)
        return 2

    print("\n" + format_summary(summary, summary_path))
    return 0 if summary["aggregate"]["completed"] == args.runs else 1


if __name__ == "__main__":
    raise SystemExit(main())
