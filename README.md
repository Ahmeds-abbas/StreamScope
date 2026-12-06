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

The adaptive policy reduced playback completion time by approximately 27% relative to fixed 1080p in this experiment, at the cost of lower video quality.

The policy uses an 80% throughput safety factor and starts at the lowest representation when no previous measurement is available.

### Reproduce the comparison

```bash
python3 experiments/compare_runs.py \
    telemetry/abr_3mbps.jsonl \
    telemetry/fixed_1080p_3mbps.jsonl
```

## Scope

These results describe a controlled experiment, not a general benchmark of production streaming services. The project is an ongoing investigation into playback reliability and adaptation trade-offs.
