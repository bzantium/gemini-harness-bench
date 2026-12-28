"""Commit the proxy's per-call metadata for the runs in results/raw, so the analysis needs no .cache.

    python analysis/extract_proxy_log.py            # reads .cache/proxy/{usage,outgoing}.jsonl

The LiteLLM logger (bench/proxy/usage_log.py) writes one metadata record per model call: token
counts, latency, the client's output cap, tool counts and generation settings. It never logs request
or response bodies or keys. This keeps the records whose run_id belongs to a run in results/raw and
writes them, home path redacted, to results/raw/proxy/{usage,outgoing}.jsonl.gz (sorted, mtime 0, so
a rerun gives the same bytes). agy is not in them: it ran on its sign-in route, not through the proxy.
"""
import glob, gzip, io, json, os, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "analysis"))
from redact import redact_text  # noqa: E402

SRC = os.path.join(ROOT, ".cache", "proxy")
OUT = os.path.join(ROOT, "results", "raw", "proxy")


def run_ids():
    ids = set()
    for f in glob.glob(os.path.join(ROOT, "results", "raw", "*", "*.json")):
        try:
            d = json.load(open(f))
        except (OSError, ValueError):
            continue
        if isinstance(d, dict) and d.get("run_dir"):
            ids.add(d["run_dir"])
    return ids


def main():
    ids = run_ids()
    os.makedirs(OUT, exist_ok=True)
    for name in ("usage", "outgoing"):
        src = os.path.join(SRC, f"{name}.jsonl")
        if not os.path.exists(src):
            sys.exit(f"missing {os.path.relpath(src, ROOT)}: this step needs the original proxy log")
        recs = []
        for l in open(src, errors="replace"):
            try:
                r = json.loads(l)
            except json.JSONDecodeError:
                continue
            if r.get("run_id") in ids:
                recs.append(r)
        recs.sort(key=lambda r: (r["run_id"], r.get("t", 0)))
        buf = io.BytesIO()
        with gzip.GzipFile(fileobj=buf, mode="wb", mtime=0, filename="") as g:
            for r in recs:
                g.write((redact_text(json.dumps(r, sort_keys=True)) + "\n").encode())
        with open(os.path.join(OUT, f"{name}.jsonl.gz"), "wb") as f:
            f.write(buf.getvalue())
        print(f"{name}: {len(recs)} records for {len({r['run_id'] for r in recs})} runs")


if __name__ == "__main__":
    main()
