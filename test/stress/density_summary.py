"""Print medians only for complete, unique sets of real observations."""
import itertools
import json
import statistics
import sys

with open(sys.argv[1]) as stream:
    header = json.loads(next(stream))
    rows = [json.loads(line) for line in stream]

controls = "workerd_sha256" in header
k, n = ("engine", "count") if controls else ("mode", "workers")
modes = ("workerd", "shared", "native") if controls else ("eager", "lazy", "lazy-idle")
counts = (1, 10, 50, 100)
expected = set(itertools.product(modes, counts, range(5 if controls else 3)))
if len(rows) != len(expected) or {(r[k], r[n], r["trial"]) for r in rows} != expected:
    raise SystemExit("duplicate or missing observations")
print("mode count active_RSS_MiB active_PSS_MiB launch_to_body_ms warm_ms" if controls else
      "mode count active_RSS_MiB active_PSS_MiB boot_ms first_ms warm_ms before_PSS_MiB idle_PSS_MiB resume_ms")
for mode, count in itertools.product(modes, counts):
    group = [r for r in rows if r[k] == mode and r[n] == count]

    def med(fn):
        return f"{statistics.median(fn(row) for row in group):.3f}"

    values = [med(lambda r: r["active"][key] / 1024) for key in ("Rss", "Pss")]
    if controls:
        values.append(med(lambda r: r["launch_to_body_ms"]))
    else:
        values.extend([med(lambda r: r["boot_ms"]), med(lambda r: r["first_ms"])])
    values.append(med(lambda r: statistics.median(r["warm_ms"])))
    if not controls:
        values.extend([med(lambda r: r[stage]["Pss"] / 1024) for stage in ("before", "idle")])
        values.append(med(lambda r: r["resume_ms"]))
    print(mode, count, *values)
