#!/usr/bin/env python3
"""Summarize one StreamScope telemetry JSONL run.

The parsing and analysis functions are intentionally independent of the CLI so
they can be reused by future multi-run experiment tooling.
"""

import json
import math
import sys
from collections import Counter


class TelemetryEvents(list):
    """A list of decoded telemetry events with parse diagnostics."""

    def __init__(self):
        super().__init__()
        self.malformed_lines = 0


def load_events(path):
    """Load JSON-object lines from *path*, ignoring malformed lines safely."""
    events = TelemetryEvents()

    with open(path, "r", encoding="utf-8") as file:
        for line in file:
            line = line.strip()

            if not line:
                continue

            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                events.malformed_lines += 1
                continue

            if isinstance(event, dict):
                events.append(event)
            else:
                events.malformed_lines += 1

    return events


def _number(event, field):
    value = event.get(field)

    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None

    value = float(value)
    return value if math.isfinite(value) else None


def _event_timestamp(event):
    timestamp = _number(event, "timestamp_ms")

    if timestamp is None or timestamp < 0.0:
        return None

    return timestamp


def _completion_status(events):
    terminal_state = None

    for event in events:
        if event.get("event") != "playback_state_changed":
            continue

        state = event.get("state")

        if state in {"Ended", "Error"}:
            terminal_state = state

    if terminal_state == "Ended":
        return "Completed"

    if terminal_state == "Error":
        return "Failed"

    return "Incomplete"


def analyze_run(events):
    """Convert decoded StreamScope telemetry events into run-level metrics."""
    attempts = [
        event
        for event in events
        if event.get("event") == "segment_download_started"
    ]
    completed_downloads = [
        event
        for event in events
        if event.get("event") == "segment_download_completed"
    ]
    retry_events = [
        event
        for event in events
        if event.get("event") == "segment_retry_scheduled"
    ]
    permanent_failures = [
        event
        for event in events
        if event.get("event") == "segment_download_failed"
    ]
    selections = [
        event
        for event in events
        if event.get("event") == "representation_selected"
    ]
    buffer_events = [
        event
        for event in events
        if event.get("event") == "buffer_level"
    ]

    timestamps = [
        timestamp
        for event in events
        if (timestamp := _event_timestamp(event)) is not None
    ]
    throughputs = [
        throughput
        for event in completed_downloads
        if (throughput := _number(event, "throughput_mbps")) is not None
    ]
    heights = [
        int(height)
        for event in selections
        if (height := _number(event, "height")) is not None
    ]
    buffer_levels = [
        level
        for event in buffer_events
        if (level := _number(event, "seconds")) is not None
    ]

    permanently_failed_sequences = {
        event.get("sequence")
        for event in permanent_failures
        if event.get("sequence") is not None
    }
    permanent_failure_count = len(permanently_failed_sequences)

    # A final failure without a sequence is still one permanent segment failure.
    permanent_failure_count += sum(
        1
        for event in permanent_failures
        if event.get("sequence") is None
    )

    quality_switches = sum(
        previous != current
        for previous, current in zip(heights, heights[1:])
    )

    return {
        "status": _completion_status(events),
        # Telemetry timestamps are measured from TelemetryWriter construction.
        "duration_seconds": max(timestamps) / 1000.0 if timestamps else None,
        "event_count": len(events),
        "malformed_lines": getattr(events, "malformed_lines", 0),
        "segment_attempts": len(attempts),
        "successful_downloads": len(completed_downloads),
        # Each retry event follows one failed attempt; each final failure is the
        # final failed attempt for its segment.
        "failed_attempts": len(retry_events) + len(permanent_failures),
        "retries": len(retry_events),
        "permanently_failed_segments": permanent_failure_count,
        "average_throughput_mbps": (
            sum(throughputs) / len(throughputs) if throughputs else None
        ),
        "minimum_throughput_mbps": min(throughputs) if throughputs else None,
        "maximum_throughput_mbps": max(throughputs) if throughputs else None,
        "quality_choices": dict(sorted(Counter(heights).items())),
        "quality_switches": quality_switches,
        "final_selected_quality": heights[-1] if heights else None,
        # Selection events have no presentation duration, so real quality time
        # cannot be reconstructed from today's telemetry.
        "time_at_each_resolution": None,
        # No explicit run-start or stalled events are emitted today.
        "startup_time_seconds": None,
        "stall_count": None,
        "total_stall_duration_seconds": None,
        # These are event-sample statistics, not a time-weighted buffer curve.
        "minimum_observed_buffer_seconds": (
            min(buffer_levels) if buffer_levels else None
        ),
        "average_observed_buffer_seconds": (
            sum(buffer_levels) / len(buffer_levels) if buffer_levels else None
        ),
    }


def _format_number(value, unit=""):
    if value is None:
        return "unavailable"

    return f"{value:.2f}{unit}"


def format_summary(metrics):
    """Return a human-readable summary for metrics returned by analyze_run()."""
    lines = [
        "StreamScope Run Summary",
        "-----------------------",
        f"Status:                {metrics['status']}",
        "Telemetry duration:    "
        f"{_format_number(metrics['duration_seconds'], ' s')}",
        f"Segment attempts:      {metrics['segment_attempts']}",
        f"Successful downloads:  {metrics['successful_downloads']}",
        f"Failed attempts:       {metrics['failed_attempts']}",
        f"Retries:               {metrics['retries']}",
        "Permanent failures:    "
        f"{metrics['permanently_failed_segments']}",
        "Average throughput:    "
        f"{_format_number(metrics['average_throughput_mbps'], ' Mbps')}",
        "Minimum throughput:    "
        f"{_format_number(metrics['minimum_throughput_mbps'], ' Mbps')}",
        "Maximum throughput:    "
        f"{_format_number(metrics['maximum_throughput_mbps'], ' Mbps')}",
        f"Quality switches:      {metrics['quality_switches']}",
        "Final quality:         "
        + (
            f"{metrics['final_selected_quality']}p"
            if metrics["final_selected_quality"] is not None
            else "unavailable"
        ),
        "",
        "Quality usage (selected segments):",
    ]

    if metrics["quality_choices"]:
        lines.extend(
            f"{height}p: {count} selections"
            for height, count in metrics["quality_choices"].items()
        )
    else:
        lines.append("unavailable (no representation_selected events)")

    lines.extend(
        [
            "",
            "Observed buffer samples:",
            "Minimum observed:      "
            f"{_format_number(metrics['minimum_observed_buffer_seconds'], ' s')}",
            "Average observed:      "
            f"{_format_number(metrics['average_observed_buffer_seconds'], ' s')}",
            "",
            "Unavailable with current telemetry:",
            "- Startup time (needs an explicit run_started event).",
            "- Stall count/duration (needs playback Stalled/Playing transitions).",
            "- Time at each resolution (needs presentation duration or playback-time "
            "quality events).",
        ]
    )

    if metrics["malformed_lines"]:
        lines.extend(
            [
                "",
                "Ignored malformed JSON lines: "
                f"{metrics['malformed_lines']}",
            ]
        )

    return "\n".join(lines)


def main():
    if len(sys.argv) != 2:
        print("Usage: python3 analyze_run.py <telemetry.jsonl>")
        return 1

    try:
        events = load_events(sys.argv[1])
    except OSError as error:
        print(f"Unable to read telemetry: {error}", file=sys.stderr)
        return 2

    print(format_summary(analyze_run(events)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
