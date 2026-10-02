import json
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from uuid import uuid4


class NetworkRestoreError(RuntimeError):
    """The loopback bandwidth limit may still be active."""


def load_scenario(path):
    with open(path, "r") as file:
        return json.load(file)


def apply_bandwidth(bandwidth_mbps):
    command = [
        "sudo",
        "tc",
        "qdisc",
        "replace",
        "dev",
        "lo",
        "root",
        "tbf",
        "rate",
        f"{bandwidth_mbps}mbit",
        "burst",
        "128kb",
        "latency",
        "400ms",
    ]

    subprocess.run(command, check=True)


def clear_bandwidth():
    try:
        subprocess.run(
            [
                "sudo",
                "tc",
                "qdisc",
                "del",
                "dev",
                "lo",
                "root",
            ],
            check=False,
        )

        # A failed deletion is harmless when no root qdisc was installed.
        # Verify our tbf limit is gone before another run can start.
        result = subprocess.run(
            ["tc", "qdisc", "show", "dev", "lo"],
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError as error:
        raise NetworkRestoreError(
            "Could not verify loopback bandwidth restoration"
        ) from error

    if result.returncode != 0 or any(
        line.startswith("qdisc tbf ") for line in result.stdout.splitlines()
    ):
        raise NetworkRestoreError("Could not verify loopback bandwidth restoration")


def start_player(repo_root, telemetry_path):
    player_path = (
        repo_root
        / "build"
        / "player"
        / "streamscope_player"
    )

    command = [
        str(player_path),
        "http://127.0.0.1:8000/master.m3u8",
        "--mode",
        "abr",
        "--telemetry",
        str(telemetry_path),
    ]

    return subprocess.Popen(
        command,
        cwd=repo_root,
    )


def run_scenario(scenario_path, telemetry_path=None):
    """Run one scenario and return its exit code and telemetry path."""
    scenario = load_scenario(scenario_path)
    repo_root = Path(__file__).resolve().parents[1]
    if telemetry_path is None:
        timestamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        telemetry_path = (
            repo_root
            / "telemetry"
            / "runs"
            / f"{scenario['name']}-{timestamp}-{uuid4().hex[:8]}.jsonl"
        )
    else:
        telemetry_path = Path(telemetry_path)

    telemetry_path.parent.mkdir(parents=True, exist_ok=True)
    if telemetry_path.exists():
        raise FileExistsError(f"Telemetry file already exists: {telemetry_path}")

    print(f"Scenario: {scenario['name']}")
    print(
        f"Telemetry: {telemetry_path}"
    )

    # Ask for sudo authentication before timing begins.
    subprocess.run(["sudo", "-v"], check=True)

    player = None

    try:
        player = start_player(repo_root, telemetry_path)

        for index, step in enumerate(scenario["steps"]):
            bandwidth = step["bandwidth_mbps"]
            duration = step["duration_seconds"]

            print(
                f"Step {index}: "
                f"{bandwidth} Mbps "
                f"for {duration} seconds"
            )

            apply_bandwidth(bandwidth)

            step_end = time.monotonic() + duration

            while time.monotonic() < step_end:
                return_code = player.poll()

                if return_code is not None:
                    print(
                        f"StreamScope exited early "
                        f"with code {return_code}"
                    )
                    return return_code, telemetry_path

                time.sleep(0.25)

        print("Waiting for StreamScope to finish...")

        return_code = player.wait()

        print(
            f"StreamScope exited with code "
            f"{return_code}"
        )

        return return_code, telemetry_path

    finally:
        print("Restoring normal network...")
        try:
            clear_bandwidth()
        finally:
            if player is not None and player.poll() is None:
                print("Stopping StreamScope...")
                player.terminate()
                player.wait()


def main():
    if len(sys.argv) != 2:
        print("Usage: python3 scenario_runner.py <scenario.json>")
        return 1

    return_code, _ = run_scenario(sys.argv[1])
    return return_code


if __name__ == "__main__":
    raise SystemExit(main())
