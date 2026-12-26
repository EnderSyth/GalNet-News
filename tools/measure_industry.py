"""Compare native bridge and industrial survey costs from GalNet debug logs."""
import argparse
import json
from pathlib import Path


def summary(path):
    groups = {}
    with path.open(encoding="utf-8", errors="replace") as stream:
        for line in stream:
            _, match, data = line.partition("Bridge {")
            if not match:
                continue
            try:
                row = json.loads("{" + data)
            except json.JSONDecodeError:
                continue  # The log may still be in use.
            if not row.get("count") or "stages" not in row:
                continue
            survey = row.get("resourceSurvey", {})
            key = survey.get("state", "older bridge")
            groups.setdefault(key, []).append(row)
    for state, windows in groups.items():
        frames = sum(w["count"] for w in windows)
        mean = sum(w["meanMs"] * w["count"] for w in windows) / frames
        yield (f"{path.name}, resources {state}, {len(windows)} windows, {frames:,} frames. "
               f"Bridge mean {mean:.4f} ms/frame, highest window p99 bound "
               f"{max(w['p99UpperMs'] for w in windows):.3f} ms, "
               f"{sum(w['overOneMs'] for w in windows)} frames above 1 ms.")
        for stage, label in (("resources", "Resource polling"), ("factory", "Factory forwarding")):
            costs = [w["stages"][stage] for w in windows if stage in w["stages"]]
            calls = sum(c["count"] for c in costs)
            if calls:
                total = sum(c["count"] * c["meanMs"] for c in costs)
                peak = max(c["maxMs"] for c in costs)
                yield (f"  {label} {calls:,} calls, mean {total/calls:.4f} ms, peak {peak:.4f} ms, "
                       f"about {total/frames*1000:.2f} microseconds/frame.")
        latest = windows[-1]
        if survey := latest.get("resourceSurvey"):
            yield (f"  Last resource counters for this setting {survey['complete']} complete, "
                   f"{survey['aborted']} aborted, {survey['sampled']:,} station samples.")
            if "lastSites" in survey:
                yield (f"  Latest complete resource survey {survey['lastSites']:,} sites "
                       f"in {survey['gameSeconds']:.1f} game seconds. "
                       f"Latest pass received {survey['received']:,}, counted {survey['counted']:,}, "
                       f"pending {survey['pending']:,}, skipped {survey['skipped']:,}.")
                if survey.get("lastFailure"):
                    yield f"  Last resource failure was {survey['lastFailure']}."
                if survey["skipped"]:
                    yield (f"  Invalid sites {survey['invalidSite']}, code mismatches {survey['codeMismatch']}, "
                           f"operator changes {survey['ownerChanged']}, invalid rates {survey['badRates']}.")
        if survey := latest.get("factorySurvey"):
            yield (f"  Last factory counters {survey['complete']} complete, "
                   f"{survey['lastRows']:,} rows in {survey['gameSeconds']:.1f} game seconds in the last sweep.")
    if not groups:
        yield f"{path.name} has no usable Bridge records. Enable debug logging and run for at least a minute."


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("logs", type=Path, nargs="+", help="Copies of galnet_bridge.log from comparable runs")
    for path in parser.parse_args().logs:
        for line in summary(path):
            print(line)
    print("Stage totals use rounded log entries. Timings exclude Mission Director work, rendering and the companion.")
    print("Use separate runs. A window spanning a setting change uses the final setting. Counters reset on load.")
