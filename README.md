# StreamScope

A playback reliability lab for studying adaptive video streaming under constrained network conditions.

## Why I built it

I wanted to understand what happens between requesting a video stream and actually playing it, especially when network capacity is insufficient to sustain the highest available quality.

Rather than building another video player interface, I focused on playback behaviour, measurement and reproducible experiments.

## Technical approach

- HLS video representations generated with FFmpeg.
- C++ playback experiments using GStreamer.
- Throughput-based adaptive bitrate selection.
- Controlled bandwidth constraints using Linux traffic control.
- Telemetry analysis to compare playback policies.

## Tier 1 results

StreamScope was evaluated under a controlled 3 Mbps loopback bandwidth limit.

| Policy | Final segment download | Playback end | Quality selection |
|---|---:|---:|---|
| Throughput ABR | 18.16 s | 63.69 s | 14×360p, 1×720p |
| Fixed 1080p | 87.12 s | 87.45 s | 15×1080p |

The adaptive policy reduced elapsed playback completion time by approximately 27% (23.76 s) relative to fixed 1080p in this experiment, at the cost of lower video quality.

### Interpreting the metrics

- **Final segment download:** timestamp of the last completed segment download in the telemetry log.
- **Playback end:** timestamp of the last transition to the `Ended` playback state. Download completion alone does not mean playback has finished.
- **Quality selection:** number of representation-selection events at each resolution, rather than time spent at that resolution.

The comparison measures completion time and selected quality; it does not independently quantify startup delay or rebuffering duration.

The policy uses an 80% throughput safety factor and starts at the lowest representation when no previous measurement is available.

### Reproduce the comparison from recorded telemetry

From the repository root, use Python 3 to summarize the recorded JSONL logs. The script also reports segment counts and mean measured segment throughput; it uses only the Python standard library.

```bash
python3 experiments/compare_runs.py \
    telemetry/abr_3mbps.jsonl \
    telemetry/fixed_1080p_3mbps.jsonl
```

This command analyzes existing runs; it does not rerun playback or configure the network bandwidth limit.

## Scope

These results describe a controlled experiment, not a general benchmark of production streaming services. The project is an ongoing investigation into playback reliability and adaptation trade-offs.
