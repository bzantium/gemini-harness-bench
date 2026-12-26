"""Summarize one run: proxy usage and cost, plus the tool calls in the harness's own stream.

    python analysis/trace.py results/probe/raw/<run>.json [--stream ~/.cache/ghb-runs/<run>/stream.jsonl]

Cost uses the Gemini API list price for gemini-4-neon (USD per 1M tokens): input 3.00,
output (thinking included) 15.00, cached input 0.15. Proxy runs use the proxy's per-call usage;
agy plan runs use the usage in agy's result event.
"""
import json, os, sys
from collections import Counter

PRICE = {"in": 3.00, "out": 15.00, "cached": 0.15}


def cost(inp, out, cached):
    return ((inp - cached) * PRICE["in"] + cached * PRICE["cached"] + out * PRICE["out"]) / 1e6


def proxy_totals(calls):
    t = Counter()
    for c in calls:
        if c.get("kind") == "outgoing":  # request-shape records, not model calls
            continue
        u = c.get("usage") or {}
        t["calls"] += 1
        t["errors"] += 0 if c.get("ok") else 1
        t["in"] += u.get("prompt_tokens") or 0
        t["out"] += u.get("completion_tokens") or 0
        t["reasoning"] += (u.get("completion_tokens_details") or {}).get("reasoning_tokens") or 0
        t["cached"] += (u.get("prompt_tokens_details") or {}).get("cached_tokens") or 0
    t = dict(t)
    t["cost_usd"] = round(cost(t.get("in", 0), t.get("out", 0), t.get("cached", 0)), 4)
    return t


def tools_claude(lines):
    out = []
    for e in lines:
        if e.get("type") == "assistant":
            for c in e["message"]["content"]:
                if c["type"] == "tool_use":
                    out.append((c["name"], json.dumps(c["input"])[:120]))
    return out


def tools_codex(lines):
    out = []
    for e in lines:
        if e.get("type") == "item.completed":
            it = e.get("item", {})
            ty = it.get("type") or it.get("item_type")
            if ty in ("command_execution", "file_change", "mcp_tool_call", "web_search"):
                out.append((ty, json.dumps(it.get("command") or it.get("changes") or it)[:120]))
    return out


def tools_agy(lines):
    out = []
    for e in lines:
        su = e.get("step_update") or {}
        if su.get("step_type") == "tool" and su.get("state") == "DONE":
            ti = su.get("tool_info") or {}
            out.append((su.get("tool_name"), json.dumps(ti.get("parameters"))[:120]))
    return out


def main(path, stream=None):
    d = json.load(open(path))
    stream = stream or os.path.join(os.path.expanduser("~"), ".cache", "ghb-runs", d["run_dir"], "stream.jsonl")
    lines = []
    if os.path.exists(stream):
        for l in open(stream, errors="replace"):
            try:
                lines.append(json.loads(l))
            except json.JSONDecodeError:
                pass
    tools = {"claude": tools_claude, "codex": tools_codex, "agy": tools_agy}[d["harness"]](lines)
    print(f"{d['run_dir']}: passed={d['passed']} rc={d['rc']} wall={d['wall_s']}s")
    if d.get("proxy_calls"):
        print("proxy:", proxy_totals(d["proxy_calls"]))
    print(f"tool calls: {len(tools)}", dict(Counter(n for n, _ in tools)))
    for n, a in tools:
        print("  ", n, a)
    return lines


if __name__ == "__main__":
    args = sys.argv[1:]
    s = args[args.index("--stream") + 1] if "--stream" in args else None
    main(args[0], s)
