"""Summarize a GalNet map snapshot, without recording any ship details."""
import json
import math
import statistics
import sys
import urllib.error
import urllib.request


def describe(frame):
    perf = (frame or {}).get("performance")
    if not perf:
        return "No map telemetry yet."
    if not perf.get("count"):
        return "No timings. Turn on Debug logging for GalNet Bridge under Settings, Extensions."
    lines = [f"Map callbacks over the last minute: {perf['meanMs']:.4f} ms mean, "
             f"{perf['p99UpperMs']:.4f} ms p99 upper bound, {perf['maxMs']:.4f} ms peak"]
    for section, survey in perf["sections"].items():
        lines.append(f"{section:10} {survey['rows']:5} rows in {survey['seconds']:.2f} game seconds, "
                     f"largest batch {survey['maxBatch']}")
    for key in ("contactFrames", "withBatch", "withoutBatch"):
        group = perf[key]
        lines.append(f"{key:14} {group['over33ms']}/{group['frames']} UI intervals over 33.33 ms, "
                     f"peak {group['maxMs']:.2f} ms")
    queries = perf.get("queries", {})
    if not queries:
        return "\n".join(lines + ["Query comparison inactive."])
    lines.append("Longest UI interval around each trial (ms). Includes unrelated work.")
    for name in ("control", "visible", "bulk"):
        trials = queries.get(name)
        if not trials:
            continue
        gaps = sorted(max(t[1:]) for t in trials)
        count = statistics.median(t[0] for t in trials)
        p95 = gaps[math.ceil(len(gaps) * .95) - 1]
        lines.append(f"{name:10} {len(gaps):2} trials, {count:g} median matches, "
                     f"{statistics.median(gaps):.2f} median, {p95:.2f} p95")
    if queries.get("bulk"):
        rows = statistics.median(t[0] for t in queries["bulk"])
        lines.append(f"Sending all matches at 30 rows per 100 ms would take at least "
                     f"{math.ceil(rows / 30) / 10:.1f} game seconds.")
    return "\n".join(lines)


if __name__ == "__main__":
    try:
        with urllib.request.urlopen("http://127.0.0.1:8474/map/live", timeout=3) as response:
            print(describe(json.load(response)))
    except (urllib.error.URLError, TimeoutError, ValueError) as error:
        sys.exit(f"Map telemetry unavailable ({error}).")
