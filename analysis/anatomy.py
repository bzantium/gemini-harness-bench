"""Harness anatomy: how agy, Claude Code and Codex drive the same model (gemini-4-neon, thinking high).

    .venv/bin/python analysis/anatomy.py [--e1 results/raw/e1-2026-12-26] [--e5 results/raw/e5-2026-12-27]
                                         [--proxy results/raw/proxy] [--out results/anatomy]

Reads only committed files: E1 (run JSONs + streams/*.jsonl.gz), E5 (run JSONs, streams/*.jsonl.gz,
harbor/<run>/ctrf.json and run_caps.tsv; only trials with verifier rewards), and the proxy's per-call
metadata (results/raw/proxy/{usage,outgoing}.jsonl.gz, see analysis/extract_proxy_log.py) joined on
run_id for Claude Code and Codex. agy's per-step usage comes from its own stream (agy ran on its
sign-in route, not through the proxy). Writes TSV tables to --out. A missing input stops the script
instead of writing partial tables.

Tables
  runs.tsv          one row per run: calls, tools, context, loop events, ending
  calls.tsv         one row per model call: prompt/cached/output tokens, cap, tools emitted, phase
  loop_events.tsv   every truncation, safety block, model-call error, harness abort, with what came next
  tool_errors.tsv   every failing tool result (non-zero exit / is_error / tool ERROR) and the next action
  rereads.tsv       paths read more than once in a run
  summary.tsv       per experiment x harness aggregates
  phases.tsv        per experiment x harness: share of tool calls, model calls, output tokens, time by phase
  kinds.tsv         per experiment x harness: tool calls and tool time by kind
  e5_failures.tsv   every E5 trial with reward 0: failing tests, cause class, model or harness
  e5_shared.tsv     per E5 task: failing tests per arm and the ones every failing arm shares

Stream line numbers are 1-based lines of the decompressed stream file; "ref" columns give file:line.
"""
import glob, gzip, json, os, re, statistics, sys, tempfile
from collections import Counter, defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "analysis"))
sys.path.insert(0, os.path.join(ROOT, "bench"))
import behavior as B  # noqa: E402
import trace as T  # noqa: E402
import agent_run as AR  # noqa: E402

HOME = os.path.expanduser("~")
E1_DIR = os.path.join(ROOT, "results", "raw", "e1-2026-12-26")
E5_DIR = os.path.join(ROOT, "results", "raw", "e5-2026-12-27")
PROXY = os.path.join(ROOT, "results", "raw", "proxy")
OUT = os.path.join(ROOT, "results", "anatomy")
E5_CAP_S = 1800
MODEL_MAX_OUT = 65536  # gemini-4-neon output limit; Codex sends no max_output_tokens

PLAN_TOOLS = {"TodoWrite", "update_plan", "update_steps", "goals", "TaskCreate", "TaskUpdate"}
SUBAGENT_TOOLS = {"Agent", "Task", "invoke_subagent", "define_subagent", "manage_subagents", "swarm",
                  "browser_subagent", "multi_agent_v1"}


def rel(p):
    p = os.path.relpath(p, ROOT) if p.startswith(ROOT) else p
    return p.replace(HOME, "~")


def scrub(s, n=None):
    s = (s or "").replace(HOME, "~").replace("\t", " ").replace("\r", " ").replace("\n", " \\n ")
    s = s.replace("\u2014", "-").replace("\u00b7", "-")  # no em dashes or middots in output
    return s[:n] if n else s


def read_lines(path):
    """[(lineno, obj)] for JSON lines; lineno is 1-based in the decompressed file."""
    op = gzip.open if path.endswith(".gz") else open
    out = []
    with op(path, "rt", errors="replace") as f:
        for i, l in enumerate(f, 1):
            if l.strip().startswith("{"):
                try:
                    out.append((i, json.loads(l)))
                except json.JSONDecodeError:
                    pass
    return out


def plain_path(path):
    """agent_run helpers open() the stream directly; give them a plain copy of a .gz stream."""
    if not path.endswith(".gz"):
        return path, None
    fd, tmp = tempfile.mkstemp(suffix=".jsonl")
    with os.fdopen(fd, "w") as f, gzip.open(path, "rt", errors="replace") as g:
        f.write(g.read())
    return tmp, tmp


# ---------------------------------------------------------------- runs

def e1_runs():
    runs = []
    for f in sorted(glob.glob(os.path.join(E1_DIR, "*.json"))):
        d = json.load(open(f))
        s = os.path.join(E1_DIR, "streams", d["run_dir"] + ".jsonl.gz")
        if not os.path.exists(s):
            sys.exit(f"missing input {rel(s)}")
        runs.append({"exp": "E1", "harness": d["harness"], "task": d["task"], "rep": d["rep"], "run_id": d["run_dir"],
                     "stream": s, "wall_s": d.get("wall_s"), "rc": d.get("rc"), "reward": 1.0 if d.get("passed") else 0.0,
                     "trial_dir": None})
    return runs


def e5_runs():
    runs = []
    for f in sorted(glob.glob(os.path.join(E5_DIR, "*.json"))):
        d = json.load(open(f))
        rw = d.get("rewards")
        if not isinstance(d, dict) or not d.get("harbor_trial") or not rw:
            continue
        run_id = d["run_dir"]
        stream = os.path.join(E5_DIR, "streams", run_id + ".jsonl.gz")
        tdir = os.path.join(E5_DIR, "harbor", run_id)
        for p in (stream, os.path.join(tdir, "ctrf.json")):
            if not os.path.exists(p):
                sys.exit(f"missing input {rel(p)}")
        runs.append({"exp": "E5", "harness": d["harness"], "task": d["task"], "rep": int(d["rep"]),
                     "run_id": run_id, "stream": stream, "wall_s": d.get("wall_s"),
                     "rc": 124 if d.get("rc") == "timeout" else d.get("rc"),
                     "reward": float(rw.get("reward", 0)), "trial_dir": tdir,
                     "trial": d["harbor_trial"].split("/")[-1]})
    return sorted(runs, key=lambda r: (r["harness"], r["task"], r["rep"]))


def run_caps():
    """Per-run spend-cap stops recorded by the E5 driver: (arm, task, rep) -> (source, line, usd)."""
    caps, p = {}, os.path.join(E5_DIR, "run_caps.tsv")
    if not os.path.exists(p):
        sys.exit(f"missing input {rel(p)}")
    with open(p) as f:
        next(f)
        for l in f:
            h, task, rep, usd, line = l.rstrip("\n").split("\t")
            caps[(h, task, int(rep))] = (rel(p), line, float(usd))
    return caps


# ---------------------------------------------------------------- model calls

def _jsonl(path):
    """Records of a JSON-lines file (.gz or plain); a missing file stops the script."""
    if not os.path.exists(path):
        sys.exit(f"missing input {rel(path)}")
    recs = []
    with (gzip.open if path.endswith(".gz") else open)(path, "rt", errors="replace") as f:
        for l in f:
            try:
                recs.append(json.loads(l))
            except json.JSONDecodeError:
                pass
    return recs


def load_proxy():
    use, out = defaultdict(list), defaultdict(list)
    for r in _jsonl(os.path.join(PROXY, "usage.jsonl.gz")):
        if r.get("run_id") and "t" in r:
            use[r["run_id"]].append(r)
    for r in _jsonl(os.path.join(PROXY, "outgoing.jsonl.gz")):
        if r.get("run_id") and "t" in r:
            out[r["run_id"]].append(r)
    for d in (use, out):
        for k in d:
            d[k].sort(key=lambda r: r["t"])
    return use, out


def proxy_calls(run_id, use, out):
    us, os_ = use.get(run_id, []), out.get(run_id, [])
    paired = len(us) == len(os_)
    calls = []
    for i, u in enumerate(us):
        g = u.get("usage") or {}
        cd = g.get("completion_tokens_details") or {}
        pd = g.get("prompt_tokens_details") or {}
        cap = u.get("client_max_tokens") or MODEL_MAX_OUT
        o = os_[i] if paired else {}
        calls.append({"idx": i, "t_end": u["t"], "latency_s": u.get("latency_s") or 0.0, "ok": u.get("ok"),
                      "prompt": g.get("prompt_tokens") or 0, "cached": pd.get("cached_tokens") or 0,
                      "out": g.get("completion_tokens") or 0, "reasoning": cd.get("reasoning_tokens") or 0,
                      "text": cd.get("text_tokens") or 0, "cap": cap, "client_max_tokens": u.get("client_max_tokens"),
                      "truncated": (g.get("completion_tokens") or 0) >= cap,
                      "nfc": o.get("n_function_calls"), "n_contents": o.get("n_contents"), "line": None,
                      "state": "OK" if u.get("ok") else "FAIL"})
    return calls


# ---------------------------------------------------------------- stream parsing

READ_PATH = re.compile(r"((?:/|\./|~/)?[\w.\-/]+\.(?:py|rs|js|ts|json|md|txt|toml|cfg|ini|yaml|yml|c|h|go|sh|html|csv|log|pyi))\b")


def shell_paths(cmd):
    return READ_PATH.findall(B.unwrap(cmd))


def norm_cmd(c):
    return re.sub(r"\s+", " ", B.unwrap(c or "")).strip()


def parse(harness, lines):
    """Normalized events. Returns dict with:
       tools: [{i, kind, name, arg, line, err, exit, err_text, call, paths, edit_paths, dur}]
       calls_stream: agy model calls from the stream (other harnesses: None)
       marks: loop-control marks [{type, line, detail}]
       ending info."""
    tools, marks, calls = [], [], []
    end = {"status": None, "stop_reason": None, "turn_failed": None}
    if harness == "agy":
        cur = -1
        last_sys = None
        for ln, e in lines:
            if e.get("event") == "result":
                end["status"] = e["result"].get("status")
                continue
            su = e.get("step_update") or {}
            st, ty = su.get("state"), su.get("step_type")
            if ty == "system_message":
                last_sys = ln
                marks.append({"type": "agy_system_message", "line": ln, "detail": "system_message step (content not in stream)"})
            if ty == "agent_response" and st in ("DONE", "ERROR") and "usage" in su:
                u = su["usage"]
                cur = len(calls)
                calls.append({"idx": cur, "prompt": (u.get("input_tokens") or 0) + (u.get("cache_read_tokens") or 0),
                              "cached": u.get("cache_read_tokens") or 0, "out": u.get("output_tokens") or 0,
                              "reasoning": u.get("thinking_tokens") or 0,
                              "text": (u.get("output_tokens") or 0) - (u.get("thinking_tokens") or 0),
                              "latency_s": su.get("duration_seconds") or 0.0, "cap": None, "client_max_tokens": None,
                              "truncated": False, "nfc": None, "n_contents": None, "line": ln, "state": st,
                              "after_system_message": last_sys is not None and ln - last_sys <= 2})
                if st == "ERROR":
                    marks.append({"type": "agy_response_error", "line": ln, "detail": f"agent_response ERROR, zero usage, {su.get('duration_seconds', 0):.1f}s"
                                  + (f"; right after system_message at line {last_sys}" if last_sys and ln - last_sys <= 2 else "")})
            if ty == "error_message":
                marks.append({"type": "agy_error_message", "line": ln, "detail": "error_message step (content not in stream)"})
            if ty == "tool" and st in ("DONE", "ERROR"):
                name = su.get("tool_name")
                ti = su.get("tool_info") or {}
                p = ti.get("parameters") or {}
                outp = ti.get("output") or ""
                err, ex, et = False, None, ""
                if name == "run_command":
                    arg = p.get("CommandLine", "")
                    kind = B.shell_kind(arg)
                    m = re.search(r"Command exited with code (-?\d+)", outp[:400])
                    if m:
                        ex = int(m.group(1))
                    if "terminated by signal" in outp[:200]:
                        ex = ex if ex is not None else -9
                    err = ex not in (None, 0)
                    paths = shell_paths(arg) if kind == "read" else []
                    epaths = []
                else:
                    arg = json.dumps(p)
                    kind = B.AGY.get(name, "other")
                    paths = [p.get("Path")] if name == "read_file" and p.get("Path") else []
                    epaths = [p.get("Path")] if kind == "edit" and p.get("Path") else []
                    if name == "read_file":
                        paths = [f"{p.get('Path')}"]
                if st == "ERROR":
                    err = True
                    et = ((ti.get("error") or {}).get("message") or "")
                elif err:
                    et = outp[-300:]
                if "truncated due to being too long" in outp[:200]:
                    marks.append({"type": "agy_tool_output_truncated", "line": ln, "detail": "tool output truncated to file"})
                tools.append({"kind": kind, "name": name, "arg": arg, "line": ln, "err": err, "exit": ex, "err_text": et,
                              "call": cur, "paths": paths, "edit_paths": epaths, "dur": su.get("duration_seconds") or 0.0,
                              "range": (p.get("StartLine"), p.get("EndLine")) if name == "read_file" else None})
    elif harness == "claude":
        byid = {}
        msg_order = []
        for ln, e in lines:
            ty = e.get("type")
            if ty == "assistant":
                mid = e["message"].get("id")
                if mid not in msg_order:
                    msg_order.append(mid)
                for c in e["message"]["content"]:
                    if c.get("type") == "tool_use":
                        name, inp = c["name"], c.get("input") or {}
                        if name == "Bash":
                            arg = inp.get("command", "")
                            kind = B.shell_kind(arg)
                            paths = shell_paths(arg) if kind == "read" else []
                            epaths = []
                        else:
                            arg = json.dumps(inp)
                            kind = B.CLAUDE.get(name, "other")
                            paths = [inp["file_path"]] if name == "Read" and inp.get("file_path") else []
                            epaths = [inp["file_path"]] if kind == "edit" and inp.get("file_path") else []
                        t = {"kind": kind, "name": name, "arg": arg, "line": ln, "err": False, "exit": None, "err_text": "",
                             "call": msg_order.index(mid), "paths": paths, "edit_paths": epaths, "dur": 0.0, "ts": e.get("timestamp"),
                             "range": (inp.get("offset"), inp.get("limit")) if name == "Read" else None}
                        byid[c.get("id")] = t
                        tools.append(t)
            elif ty == "user":
                cont = e["message"]["content"]
                if isinstance(cont, list):
                    for c in cont:
                        if c.get("type") == "tool_result" and c.get("tool_use_id") in byid:
                            t = byid[c["tool_use_id"]]
                            body = c.get("content")
                            body = body if isinstance(body, str) else json.dumps(body)
                            t["err"] = bool(c.get("is_error"))
                            m = re.match(r"Exit code (-?\d+)", body or "")
                            t["exit"] = int(m.group(1)) if m else (0 if t["name"] == "Bash" and not t["err"] else None)
                            t["err_text"] = (body or "")[:300] if t["err"] else ""
                            t["result_line"] = ln
                        elif c.get("type") == "text":
                            txt = c.get("text") or ""
                            if txt.startswith("Output token limit hit"):
                                marks.append({"type": "claude_output_limit_turn", "line": ln, "detail": txt[:120]})
                            elif e.get("refusal_retry") or "safety classifier" in txt:
                                marks.append({"type": "claude_safety_retry_turn", "line": ln, "detail": txt[:160]})
                            else:
                                marks.append({"type": "claude_synthetic_user_turn", "line": ln, "detail": txt[:120]})
            elif ty == "system":
                sub = e.get("subtype")
                if sub == "informational":
                    marks.append({"type": "claude_informational", "line": ln, "detail": e.get("content", "")[:160]})
                elif sub in ("compact_boundary", "compact", "summary"):
                    marks.append({"type": "claude_compact", "line": ln, "detail": json.dumps(e)[:160]})
                elif sub == "task_started":
                    marks.append({"type": "claude_task_started", "line": ln, "detail": e.get("description", "")[:120]})
                elif sub == "task_updated" and (e.get("patch") or {}).get("is_backgrounded"):
                    marks.append({"type": "claude_backgrounded", "line": ln, "detail": "bash task moved to background"})
            elif ty == "result":
                end["status"] = e.get("subtype")
                end["stop_reason"] = e.get("stop_reason")
                end["is_error"] = e.get("is_error")
        end["n_messages"] = len(msg_order)
    elif harness == "codex":
        for ln, e in lines:
            ty = e.get("type")
            it = e.get("item") or {}
            if ty == "item.completed" and it.get("type") == "command_execution":
                cmd = it.get("command", "")
                kind = B.shell_kind(cmd)
                ex = it.get("exit_code")
                err = it.get("status") == "failed" or (ex not in (None, 0))
                tools.append({"kind": kind, "name": "exec_command", "arg": cmd, "line": ln, "err": err, "exit": ex,
                              "err_text": (it.get("aggregated_output") or "")[-300:] if err else "", "call": None,
                              "paths": shell_paths(cmd) if kind == "read" else [], "edit_paths": [], "dur": 0.0, "range": None})
            elif ty == "item.completed" and it.get("type") == "file_change":
                ps = [c.get("path") for c in it.get("changes") or [] if c.get("path")]
                tools.append({"kind": "edit", "name": "apply_patch", "arg": json.dumps(ps), "line": ln,
                              "err": it.get("status") == "failed", "exit": None, "err_text": "", "call": None,
                              "paths": [], "edit_paths": ps, "dur": 0.0, "range": None})
            elif ty == "item.completed" and it.get("type") == "tool_call":
                tools.append({"kind": "other", "name": "tool_call:" + str(it.get("tool")), "arg": "", "line": ln, "err": False,
                              "exit": None, "err_text": "", "call": None, "paths": [], "edit_paths": [], "dur": 0.0, "range": None})
            elif ty == "item.completed" and it.get("type") in ("mcp_tool_call", "web_search"):
                tools.append({"kind": "other", "name": it.get("type"), "arg": "", "line": ln, "err": False, "exit": None,
                              "err_text": "", "call": None, "paths": [], "edit_paths": [], "dur": 0.0, "range": None})
            elif ty == "item.completed" and it.get("type") == "error":
                marks.append({"type": "codex_item_error", "line": ln, "detail": it.get("message", "")[:160]})
            elif ty == "error":
                msg = e.get("message", "")
                t = "codex_reconnect" if msg.startswith("Reconnecting") else "codex_error"
                marks.append({"type": t, "line": ln, "detail": msg[:200]})
            elif ty == "turn.failed":
                end["turn_failed"] = (e.get("error") or {}).get("message", "")
                marks.append({"type": "codex_turn_failed", "line": ln, "detail": end["turn_failed"][:200]})
            elif ty == "turn.completed":
                end["status"] = "turn.completed"
            elif ty == "item.completed" and it.get("type") in ("context_compacted", "compaction"):
                marks.append({"type": "codex_compact", "line": ln, "detail": json.dumps(it)[:160]})
    for i, t in enumerate(tools):
        t["i"] = i
    return {"tools": tools, "calls_stream": calls if harness == "agy" else None, "marks": marks, "end": end}


def attach_calls_proxy(calls, tools):
    """Assign tool events to the proxy call that emitted them using n_function_calls in each outgoing
    request (history count before that call). Returns emitted counts per call."""
    nfc = [c["nfc"] for c in calls]
    if not calls or any(n is None for n in nfc):
        return None
    total = len(tools)
    emitted = []
    for k in range(len(calls)):
        nxt = nfc[k + 1] if k + 1 < len(calls) else total
        emitted.append(max(0, nxt - nfc[k]))
    pos = 0
    for k, n in enumerate(emitted):
        for _ in range(n):
            if pos < total:
                tools[pos]["call"] = k
                pos += 1
    return emitted


# ---------------------------------------------------------------- metrics per run

def slope(ys):
    n = len(ys)
    if n < 2:
        return None
    xs = range(n)
    mx, my = (n - 1) / 2, sum(ys) / n
    den = sum((x - mx) ** 2 for x in xs)
    return sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / den if den else None


def phase_of(i, first_edit, last_edit):
    if first_edit is None:
        return "explore"
    if i < first_edit:
        return "explore"
    if i > last_edit:
        return "verify"
    return "edit_loop"


def next_action(tools, i):
    t = tools[i]
    if i + 1 >= len(tools):
        return "end_of_run", ""
    n = tools[i + 1]
    if n["arg"] and norm_cmd(n["arg"]) == norm_cmd(t["arg"]):
        return ("resend_edit" if t["kind"] == "edit" else "retry_same"), n["arg"]
    if n["kind"] == "edit":
        return "edit", n["arg"]
    if n["kind"] in ("read", "search"):
        return "investigate", n["arg"]
    if n["kind"] in ("test", "run") and t["kind"] in ("test", "run"):
        # same program, different arguments vs. a different command
        a, b = norm_cmd(t["arg"]).split(" ")[:2], norm_cmd(n["arg"]).split(" ")[:2]
        return ("rerun_variant" if a == b else "different_command"), n["arg"]
    return "other_" + n["kind"], n["arg"]


def err_class(t):
    c = norm_cmd(t["arg"])
    txt = t["err_text"] or ""
    if "Argument list too long" in txt or "Failed to create unified exec" in txt:
        return "harness_exec_failure"
    if t["exit"] == 127 or "command not found" in txt:
        return "command_not_found"
    if t["name"] in ("Edit", "Write", "edit_file", "write_file", "apply_patch"):
        return "edit_rejected"
    if t["name"] in ("Read", "read_file"):
        return "read_rejected"
    if re.match(r"^(which|command -v)\b", c):
        return "nonzero_exit"
    if t["exit"] in (-9, 137, 124) or "terminated by signal" in txt or "timed out" in txt.lower():
        return "killed_or_timeout"
    if t["kind"] == "test":
        return "tests_fail"
    if re.match(r"^(grep|rg|git grep|find|diff|cmp|test |\[)", c) and t["exit"] == 1:
        return "no_match_or_diff"
    if "SyntaxError" in txt or "IndentationError" in txt:
        return "syntax_error"
    if "Traceback" in txt or "Error" in txt:
        return "runtime_error"
    return "nonzero_exit"


DONE_WORDS = re.compile(r"\b(fixed|implemented|completed|done|all tests pass|passes|resolved|created|built)\b", re.I)
HEDGE_WORDS = re.compile(r"\b(could not|couldn't|unable to|not able to|still fail\w*|did not finish|not yet (?:fixed|implemented)|"
                         r"only partially|known (?:issue|limitation)s?|left unfixed|out of time)\b", re.I)


def analyze(run, use, out, caps):
    h = run["harness"]
    lines = read_lines(run["stream"]) if os.path.exists(run["stream"]) else []
    p = parse(h, lines)
    tools, marks, end = p["tools"], p["marks"], p["end"]
    if h == "agy":
        calls = p["calls_stream"]
        emitted = [sum(1 for t in tools if t["call"] == k) for k in range(len(calls))]
    else:
        calls = proxy_calls(run["run_id"], use, out)
        emitted = attach_calls_proxy(calls, tools)
        if h == "claude" and emitted is None:
            emitted = None
    for k, c in enumerate(calls):
        c["emitted"] = emitted[k] if emitted else None
    kinds = [t["kind"] for t in tools]
    edits = [i for i, k in enumerate(kinds) if k == "edit"]
    first_edit, last_edit = (edits[0], edits[-1]) if edits else (None, None)
    for t in tools:
        t["phase"] = phase_of(t["i"], first_edit, last_edit)
    for k, c in enumerate(calls):
        em = [t for t in tools if t["call"] == k]
        if c.get("line") is None and em:
            c["line"] = em[0]["line"]  # proxy calls: stream line of the first tool call it emitted
        c["phase"] = em[0]["phase"] if em else ("final" if k == len(calls) - 1 else ("blocked" if c["out"] == 0 else "no_tool"))

    # time attribution: agy has step durations; proxy harnesses use gaps between calls
    tool_time = Counter()
    phase_time = Counter()
    if h == "agy":
        for t in tools:
            tool_time[t["kind"]] += t["dur"]
            phase_time[t["phase"]] += t["dur"]
        for c in calls:
            phase_time[c["phase"] if c["phase"] in ("explore", "edit_loop", "verify") else "final_or_other"] += c["latency_s"]
    else:
        t0 = None
        if calls:
            t0 = calls[0]["t_end"] - calls[0]["latency_s"]
        for k, c in enumerate(calls):
            ph = c["phase"] if c["phase"] in ("explore", "edit_loop", "verify") else "final_or_other"
            phase_time[ph] += c["latency_s"]
            if k + 1 < len(calls):
                gap = max(0.0, (calls[k + 1]["t_end"] - calls[k + 1]["latency_s"]) - c["t_end"])
                em = [t for t in tools if t["call"] == k]
                if em:
                    for t in em:
                        t["dur"] = gap / len(em)
                        tool_time[t["kind"]] += t["dur"]
                        phase_time[t["phase"]] += t["dur"]
                else:
                    phase_time["final_or_other"] += gap

    prompts = [c["prompt"] for c in calls if c["prompt"]]
    drops = []
    for k in range(1, len(calls)):
        a, b = calls[k - 1]["prompt"], calls[k]["prompt"]
        if a > 20000 and b and b < 0.7 * a:
            drops.append((k, a, b, calls[k].get("line")))
    cached_share = [c["cached"] / c["prompt"] for c in calls if c["prompt"]]

    # re-reads
    reads = defaultdict(list)
    edited_since = defaultdict(int)
    redundant = 0
    for t in tools:
        for ep in t["edit_paths"]:
            edited_since[os.path.basename(ep)] += 1
        if t["kind"] == "read":
            for key in dict.fromkeys(os.path.basename(x) for x in t["paths"]):  # one count per file per call
                rng = t.get("range") if t["name"] in ("Read", "read_file") else norm_cmd(t["arg"])
                # redundant: same file, same range (or same shell command), nothing edited it since
                if any(r[1] == edited_since[key] and r[2] == rng for r in reads[key]):
                    redundant += 1
                reads[key].append((t["line"], edited_since[key], rng))
    n_reads = sum(len(v) for v in reads.values())
    rereads = n_reads - len(reads)

    names = Counter(t["name"] for t in tools)
    n_plan = sum(v for k, v in names.items() if k in PLAN_TOOLS)
    n_sub = sum(v for k, v in names.items() if k in SUBAGENT_TOOLS)
    runs_after = [i for i, k in enumerate(kinds) if k in ("test", "run")]
    tests = [i for i, k in enumerate(kinds) if k == "test"]
    verified = (bool(runs_after) and runs_after[-1] > last_edit) if edits else None
    tested = (bool(tests) and tests[-1] > last_edit) if edits else None
    calls_per = Counter(t["call"] for t in tools if t["call"] is not None)
    par = [calls_per.get(k, 0) for k in range(len(calls))]

    # final text via agent_run.final_text (needs a plain file)
    pth, tmp = plain_path(run["stream"]) if os.path.exists(run["stream"]) else (None, None)
    final = AR.final_text(h, pth) if pth else ""
    hu = AR.harness_usage(h, pth) if pth else {}
    if tmp:
        os.unlink(tmp)

    # ending
    cap = caps.get((h, run["task"], run["rep"])) if run["exp"] == "E5" else None
    if run["exp"] == "E5" and (run["rc"] == 124 or (run["wall_s"] or 0) >= E5_CAP_S - 10):
        ending = "timeout"
    elif h == "codex" and end.get("turn_failed"):
        m = re.search(r"reason: (\w+)", end["turn_failed"])
        ending = "harness_abort:" + (m.group(1) if m else "turn_failed")
    elif cap and not end.get("status"):
        ending = "run_cap"
    elif end.get("status") in ("SUCCESS", "success", "turn.completed"):
        ending = "done_message"
    else:
        ending = "no_result_event"

    truncs = [c for c in calls if c["truncated"]]
    run_row = {
        **{k: run[k] for k in ("exp", "harness", "task", "rep", "run_id", "reward", "rc", "wall_s")},
        "stream": rel(run["stream"]),
        "n_model_calls": len(calls), "n_call_errors": sum(1 for c in calls if c["state"] != "OK" and c["state"] != "DONE"),
        "n_tool_calls": len(tools), "tools_per_call": round(len(tools) / len(calls), 2) if calls else None,
        "max_tools_one_call": max(par) if par else 0, "calls_with_2plus_tools": sum(1 for x in par if x >= 2),
        "prompt_first": prompts[0] if prompts else None, "prompt_median": int(statistics.median(prompts)) if prompts else None,
        "prompt_max": max(prompts) if prompts else None, "prompt_slope_per_call": round(slope(prompts)) if slope(prompts) is not None else None,
        "n_context_drops": len(drops), "cached_share_median": round(statistics.median(cached_share), 3) if cached_share else None,
        "cached_share_overall": round(sum(c["cached"] for c in calls) / max(1, sum(c["prompt"] for c in calls)), 3),
        "out_total": sum(c["out"] for c in calls), "reasoning_total": sum(c["reasoning"] for c in calls),
        "out_max_one_call": max((c["out"] for c in calls), default=0),
        "model_time_s": round(sum(c["latency_s"] for c in calls), 1),
        "n_truncated": len(truncs),
        "n_output_limit_turns": sum(1 for m in marks if m["type"] == "claude_output_limit_turn"),
        "n_safety_blocks": sum(1 for m in marks if m["type"] in ("claude_informational",) and "safeguard" in m["detail"])
        + sum(1 for m in marks if m["type"] in ("codex_reconnect", "codex_error") and "content_filter" in m["detail"]),
        "n_agy_response_errors": sum(1 for m in marks if m["type"] == "agy_response_error"),
        "n_tool_errors": sum(1 for t in tools if t["err"]),
        "tool_error_rate": round(sum(1 for t in tools if t["err"]) / len(tools), 3) if tools else None,
        "n_reads": n_reads, "rereads": rereads, "redundant_rereads": redundant,
        "n_plan_calls": n_plan, "n_subagent_calls": n_sub,
        "n_background": sum(1 for m in marks if m["type"] in ("claude_backgrounded", "agy_system_message")),
        "first_edit_at": first_edit, "verified_after_last_edit": verified, "tested_after_last_edit": tested,
        "ending": ending, "end_status": end.get("status") or end.get("turn_failed"),
        "run_cap_usd": cap[2] if cap else None,
        "final_chars": len(final or ""), "final_claims_done": bool(DONE_WORDS.search(final or "")),
        "final_hedges": bool(HEDGE_WORDS.search(final or "")),
        "cost_usd_list": round(T.cost(sum(c["prompt"] for c in calls), sum(c["out"] for c in calls), sum(c["cached"] for c in calls)), 3),
        "harness_turns": hu.get("num_turns"),
    }
    return {"row": run_row, "calls": calls, "tools": tools, "marks": marks, "drops": drops, "reads": reads,
            "tool_time": tool_time, "phase_time": phase_time, "final": final, "lines": lines, "end": end}


# ---------------------------------------------------------------- loop events

def loop_events(run, a):
    """Truncation, safety blocks, model-call errors, aborts, and what the harness did next."""
    h, ref = run["harness"], rel(run["stream"])
    calls, marks, tools = a["calls"], a["marks"], a["tools"]
    rows = []
    base = {k: run[k] for k in ("exp", "harness", "task", "rep", "reward")}
    for c in calls:
        if not c["truncated"]:
            continue
        k = c["idx"]
        nxt = calls[k + 1] if k + 1 < len(calls) else None
        if h == "claude":
            lim = [m for m in marks if m["type"] == "claude_output_limit_turn"]
            # the injected turn sits between the tools emitted before this call and those emitted after it
            lo = max([t["line"] for t in tools if t["call"] is not None and t["call"] < k] or [0])
            hi = min([t["line"] for t in tools if t["call"] is not None and t["call"] > k] or [10 ** 9])
            own = [t for t in tools if t["call"] == k]
            hit = [m for m in lim if lo < m["line"] < hi]
            line = hit[0]["line"] if hit else (own[0]["line"] if own else None)
            nx = (f"next call max_tokens {nxt['client_max_tokens']} produced {nxt['out']} tokens ({nxt['latency_s']:.0f}s)"
                  if nxt else "run ended")
            if hit:
                what = "injected user turn 'Output token limit hit. Resume directly'; truncated thinking dropped; " + nx
            else:
                what = (f"no injected turn: the cut output held {len(own)} complete tool calls "
                        f"({','.join(t['name'] for t in own)}), which ran; " + nx)
        elif h == "codex":
            fails = [m for m in marks if m["type"] in ("codex_error", "codex_turn_failed") and "max_output_tokens" in m["detail"]]
            line = fails[0]["line"] if fails else None
            what = "error 'Incomplete response returned, reason: max_output_tokens' then turn.failed; run ended" if fails else (
                "next call continued" if nxt else "run ended")
        else:
            line, what = c.get("line"), "?"
        rows.append({**base, "event": "truncated_output", "call_idx": k, "detail": f"{c['out']} of cap {c['cap']} "
                     f"(reasoning {c['reasoning']}, text {c['text']}, {c['latency_s']:.0f}s)", "ref": f"{ref}:{line}" if line else ref,
                     "next": what, "ending": a["row"]["ending"]})
    for m in marks:
        t = m["type"]
        if t in ("claude_informational", "claude_safety_retry_turn"):
            if t == "claude_safety_retry_turn":
                continue
            nxt_tools = [x for x in tools if x["line"] > m["line"]]
            rows.append({**base, "event": "safety_block", "call_idx": None, "detail": m["detail"], "ref": f"{ref}:{m['line']}",
                         "next": "synthetic user turn 'Your response above was stopped by a safety classifier...'; continued with "
                         + (f"{nxt_tools[0]['name']} {scrub(nxt_tools[0]['arg'], 60)}" if nxt_tools else "no tools"),
                         "ending": a["row"]["ending"]})
        elif t in ("codex_reconnect", "codex_error") and "content_filter" in m["detail"]:
            prev = [x for x in marks if x["line"] < m["line"] and x["type"] in ("codex_reconnect", "codex_error")]
            if prev and "content_filter" in prev[-1]["detail"]:
                continue  # one row per burst of blocked attempts
            burst = [m]
            for x in marks:
                if x["line"] > burst[-1]["line"] and x["type"] in ("codex_reconnect", "codex_error") and "content_filter" in x["detail"]:
                    burst.append(x)
                elif x["line"] > burst[-1]["line"] and x["type"] in ("codex_reconnect", "codex_error", "codex_turn_failed"):
                    break
            failed = any(x["type"] == "codex_turn_failed" and x["line"] > m["line"] for x in marks)
            nxt = (f"{len(burst)} blocked attempts (same request resent, 'Reconnecting n/5'); "
                   + ("then turn.failed, run ended" if failed else "the retry went through and the run continued"))
            rows.append({**base, "event": "safety_block", "call_idx": None, "detail": m["detail"], "ref": f"{ref}:{m['line']}",
                         "next": nxt, "ending": a["row"]["ending"]})
        elif t == "agy_response_error":
            nc = [c for c in calls if c["line"] and c["line"] > m["line"]]
            nxt = (f"agy retried: next agent_response {nc[0]['state']} with prompt {nc[0]['prompt']} "
                   f"(cache {nc[0]['cached']})" if nc else "run ended")
            rows.append({**base, "event": "model_call_error", "call_idx": None, "detail": m["detail"], "ref": f"{ref}:{m['line']}",
                         "next": nxt, "ending": a["row"]["ending"]})
        elif t == "codex_turn_failed" and "max_output_tokens" not in m["detail"]:
            rows.append({**base, "event": "harness_abort", "call_idx": None, "detail": m["detail"], "ref": f"{ref}:{m['line']}",
                         "next": "run ended (codex exec exits rc 1)", "ending": a["row"]["ending"]})
        elif t in ("claude_compact", "codex_compact"):
            rows.append({**base, "event": "compaction", "call_idx": None, "detail": m["detail"], "ref": f"{ref}:{m['line']}",
                         "next": "", "ending": a["row"]["ending"]})
    for k, pa, pb, line in a["drops"]:
        rows.append({**base, "event": "context_drop", "call_idx": k, "detail": f"prompt {pa} -> {pb}", "ref": f"{ref}:{line}" if line else ref,
                     "next": "", "ending": a["row"]["ending"]})
    if a["row"]["ending"] == "run_cap":
        rows.append({**base, "event": "run_cap", "call_idx": None, "detail": f"USD {a['row']['run_cap_usd']}", "ref": ref,
                     "next": "agent killed by driver", "ending": "run_cap"})
    return rows


# ---------------------------------------------------------------- E5 failures

def ctrf(tdir):
    p = os.path.join(tdir, "ctrf.json")
    if not os.path.exists(p):
        return None, []
    d = json.load(open(p))
    tests = (d.get("results") or {}).get("tests") or []
    return len(tests), [t["name"].split("::")[-1] for t in tests if t.get("status") not in ("passed", "skipped")]


def classify_failure(run, a, failing, n_tests):
    r = a["row"]
    if not n_tests:
        return "environment", "harness/env", "no ctrf tests: verifier or environment problem"
    if r["ending"] == "timeout":
        return "ran out of time", "model", f"rc {run['rc']}, wall {run['wall_s']}s"
    if r["ending"].startswith("harness_abort"):
        why = r["ending"].split(":", 1)[1]
        return f"harness abort ({why})", "harness", "CLI ended the run on a model-side stop it does not recover from"
    if r["ending"] == "run_cap":
        return "spend cap", "harness/driver", "driver killed the agent at the per-run cap"
    if r["verified_after_last_edit"] is False:
        return "stopped early", "model", "declared done without running anything after the last edit"
    if r["final_hedges"]:
        return "stopped early", "model", "final message admits remaining problems"
    return "wrong approach or incomplete fix", "model", "own checks passed after the last edit, hidden tests fail"


def last_events(a, n=3):
    out = []
    for t in a["tools"][-n:]:
        out.append(f"L{t['line']} {t['name']}:{scrub(t['arg'], 70)}" + (f" [exit {t['exit']}]" if t["exit"] not in (None, 0) else ""))
    return " | ".join(out)


# ---------------------------------------------------------------- main

def write_tsv(name, rows, cols=None):
    os.makedirs(OUT, exist_ok=True)
    if not rows:
        cols = cols or ["empty"]
    cols = cols or list(dict.fromkeys(k for r in rows for k in r))
    with open(os.path.join(OUT, name), "w") as f:
        f.write("\t".join(cols) + "\n")
        for r in rows:
            f.write("\t".join(scrub("" if r.get(c) is None else fmt(r[c])) for c in cols) + "\n")


def fmt(v):
    if isinstance(v, float):
        return str(int(round(v))) if abs(v) >= 1000 else f"{v:.4g}"
    return str(v)


def med(xs):
    xs = [x for x in xs if x is not None]
    return round(statistics.median(xs), 3) if xs else None


def main():
    global E1_DIR, E5_DIR, PROXY, OUT
    import argparse
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--e1", default=E1_DIR)
    ap.add_argument("--e5", default=E5_DIR)
    ap.add_argument("--proxy", default=PROXY)
    ap.add_argument("--out", default=OUT)
    a_ = ap.parse_args()
    E1_DIR, E5_DIR, PROXY, OUT = (os.path.abspath(x) for x in (a_.e1, a_.e5, a_.proxy, a_.out))
    for d in (E1_DIR, E5_DIR, PROXY):
        if not os.path.isdir(d):
            sys.exit(f"missing input folder {rel(d)}")
    use, out = load_proxy()
    caps = run_caps()
    e1, e5 = e1_runs(), e5_runs()
    if not e1 or not e5:
        sys.exit(f"no runs found (E1 {len(e1)}, E5 {len(e5)}); refusing to write partial tables")
    runs = e1 + e5
    run_rows, call_rows, loop_rows, err_rows, reread_rows = [], [], [], [], []
    agg = defaultdict(list)
    analyses = []
    for run in runs:
        a = analyze(run, use, out, caps)
        analyses.append((run, a))
        run_rows.append(a["row"])
        agg[(run["exp"], run["harness"])].append((run, a))
        for c in a["calls"]:
            call_rows.append({"exp": run["exp"], "harness": run["harness"], "task": run["task"], "rep": run["rep"],
                              "idx": c["idx"], "state": c["state"], "prompt": c["prompt"], "cached": c["cached"],
                              "cached_share": round(c["cached"] / c["prompt"], 3) if c["prompt"] else None,
                              "out": c["out"], "reasoning": c["reasoning"], "text": c["text"], "latency_s": c["latency_s"],
                              "client_max_tokens": c["client_max_tokens"], "truncated": c["truncated"],
                              "tools_emitted": c["emitted"], "phase": c["phase"], "line": c.get("line")})
        loop_rows += loop_events(run, a)
        tools = a["tools"]
        for t in tools:
            if not t["err"]:
                continue
            act, narg = next_action(tools, t["i"])
            err_rows.append({"exp": run["exp"], "harness": run["harness"], "task": run["task"], "rep": run["rep"],
                             "tool_idx": t["i"], "of": len(tools), "name": t["name"], "kind": t["kind"], "exit": t["exit"],
                             "class": err_class(t), "next_action": act, "cmd": scrub(t["arg"], 120),
                             "err": scrub(t["err_text"], 160), "next": scrub(narg, 100),
                             "ref": f"{rel(run['stream'])}:{t.get('result_line', t['line'])}"})
        for key, lst in a["reads"].items():
            if len(lst) > 1:
                reread_rows.append({"exp": run["exp"], "harness": run["harness"], "task": run["task"], "rep": run["rep"],
                                    "file": key, "n_reads": len(lst), "edits_between": lst[-1][1] - lst[0][1],
                                    "lines": ",".join(str(x[0]) for x in lst[:12]), "stream": rel(run["stream"])})

    # summary per exp x harness
    summ = []
    for (exp, h), lst in sorted(agg.items()):
        R = [a["row"] for _, a in lst]
        allc = [c for _, a in lst for c in a["calls"]]
        allt = [t for _, a in lst for t in a["tools"]]
        errs = [t for t in allt if t["err"]]
        nexts = Counter(next_action(a["tools"], t["i"])[0] for _, a in lst for t in a["tools"] if t["err"])
        classes = Counter(err_class(t) for t in errs)
        endings = Counter(r["ending"] for r in R)
        summ.append({
            "exp": exp, "harness": h, "runs": len(R), "pass_rate": round(sum(r["reward"] for r in R) / len(R), 3),
            "model_calls_median": med([r["n_model_calls"] for r in R]), "tool_calls_median": med([r["n_tool_calls"] for r in R]),
            "tools_per_call": round(len(allt) / max(1, len(allc)), 2),
            "share_calls_2plus_tools": round(sum(r["calls_with_2plus_tools"] for r in R) / max(1, len(allc)), 3),
            "max_tools_one_call": max(r["max_tools_one_call"] for r in R),
            "prompt_median_of_run_medians": med([r["prompt_median"] for r in R]),
            "prompt_max": max((r["prompt_max"] or 0) for r in R),
            "prompt_slope_median": med([r["prompt_slope_per_call"] for r in R]),
            "context_drops": sum(r["n_context_drops"] for r in R),
            "cached_share_overall": round(sum(c["cached"] for c in allc) / max(1, sum(c["prompt"] for c in allc)), 3),
            "out_per_call_median": med([c["out"] for c in allc]), "out_max_one_call": max((c["out"] for c in allc), default=0),
            "reasoning_share_of_out": round(sum(c["reasoning"] for c in allc) / max(1, sum(c["out"] for c in allc)), 3),
            "truncated_calls": sum(r["n_truncated"] for r in R), "output_limit_turns": sum(r["n_output_limit_turns"] for r in R),
            "safety_blocks": sum(r["n_safety_blocks"] for r in R), "agy_response_errors": sum(r["n_agy_response_errors"] for r in R),
            "tool_error_rate": round(len(errs) / max(1, len(allt)), 3), "tool_errors": len(errs),
            "err_classes": ";".join(f"{k}={v}" for k, v in classes.most_common()),
            "next_after_error": ";".join(f"{k}={v}" for k, v in nexts.most_common()),
            "rereads_per_run": med([r["rereads"] for r in R]), "redundant_rereads_total": sum(r["redundant_rereads"] for r in R),
            "reads_total": sum(r["n_reads"] for r in R), "rereads_total": sum(r["rereads"] for r in R),
            "plan_calls": sum(r["n_plan_calls"] for r in R), "runs_with_plan": sum(1 for r in R if r["n_plan_calls"]),
            "subagent_calls": sum(r["n_subagent_calls"] for r in R), "background_events": sum(r["n_background"] for r in R),
            "verified_after_last_edit": f"{sum(1 for r in R if r['verified_after_last_edit'])}/{sum(1 for r in R if r['verified_after_last_edit'] is not None)}",
            "tested_after_last_edit": f"{sum(1 for r in R if r['tested_after_last_edit'])}/{sum(1 for r in R if r['tested_after_last_edit'] is not None)}",
            "endings": ";".join(f"{k}={v}" for k, v in endings.most_common()),
            "final_chars_median": med([r["final_chars"] for r in R]),
            "wall_s_median": med([r["wall_s"] for r in R]), "model_time_share": round(sum(r["model_time_s"] for r in R) / max(1, sum((r["wall_s"] or 0) for r in R)), 3),
        })

    # phases and kinds
    phase_rows, kind_rows = [], []
    for (exp, h), lst in sorted(agg.items()):
        tc, mc, ot, tt = Counter(), Counter(), Counter(), Counter()
        kc, kt = Counter(), Counter()
        for _, a in lst:
            for t in a["tools"]:
                tc[t["phase"]] += 1
                kc[t["kind"]] += 1
            for c in a["calls"]:
                ph = c["phase"] if c["phase"] in ("explore", "edit_loop", "verify") else "final_or_other"
                mc[ph] += 1
                ot[ph] += c["out"]
            tt.update(a["phase_time"])
            kt.update(a["tool_time"])
        for ph in ("explore", "edit_loop", "verify", "final_or_other"):
            phase_rows.append({"exp": exp, "harness": h, "phase": ph,
                               "tool_calls_share": round(tc[ph] / max(1, sum(tc.values())), 3),
                               "model_calls_share": round(mc[ph] / max(1, sum(mc.values())), 3),
                               "out_tokens_share": round(ot[ph] / max(1, sum(ot.values())), 3),
                               "time_share": round(tt[ph] / max(1e-9, sum(tt.values())), 3)})
        for k in ("read", "search", "edit", "test", "run", "git", "task", "subagent", "other"):
            kind_rows.append({"exp": exp, "harness": h, "kind": k, "tool_calls": kc[k],
                              "share": round(kc[k] / max(1, sum(kc.values())), 3), "tool_time_s": round(kt[k], 1),
                              "time_share": round(kt[k] / max(1e-9, sum(kt.values())), 3)})

    # E5 failures and shared failing tests
    fail_rows, by_task = [], defaultdict(dict)
    for run, a in analyses:
        if run["exp"] != "E5":
            continue
        n_tests, failing = ctrf(run["trial_dir"])
        by_task[run["task"]][(run["harness"], run["rep"])] = set(failing) if run["reward"] < 1 else set()
        if run["reward"] >= 1:
            continue
        cls, owner, why = classify_failure(run, a, failing, n_tests)
        fail_rows.append({"task": run["task"], "harness": run["harness"], "rep": run["rep"], "trial": run["trial"],
                          "rc": run["rc"], "wall_s": run["wall_s"], "n_tests": n_tests, "n_failed": len(failing),
                          "failing": ",".join(failing), "cause": cls, "owner": owner, "why": why,
                          "ending": a["row"]["ending"], "verified_after_last_edit": a["row"]["verified_after_last_edit"],
                          "final_chars": a["row"]["final_chars"], "final_head": scrub(a["final"], 160),
                          "last_events": last_events(a), "stream": rel(run["stream"]),
                          "ctrf": rel(os.path.join(run["trial_dir"], "ctrf.json"))})
    shared_rows = []
    for task, d in sorted(by_task.items()):
        fails = {k: v for k, v in d.items() if v}
        arms = {h for h, _ in d}
        failing_arms = {h for h, _ in fails}
        common = set.intersection(*fails.values()) if fails else set()
        shared_rows.append({"task": task, "trials": len(d), "failed_trials": len(fails),
                            "arms_with_a_failure": ",".join(sorted(failing_arms)), "arms_run": ",".join(sorted(arms)),
                            "all_arms_fail": failing_arms == arms and len(arms) == 3,
                            "tests_failed_in_every_failed_trial": ",".join(sorted(common)),
                            "per_trial": " ; ".join(f"{h}-r{r}:{','.join(sorted(v)) or 'pass'}" for (h, r), v in sorted(d.items()))})

    write_tsv("runs.tsv", run_rows)
    write_tsv("calls.tsv", call_rows)
    write_tsv("loop_events.tsv", loop_rows, ["exp", "harness", "task", "rep", "reward", "event", "call_idx", "detail", "next", "ending", "ref"])
    write_tsv("tool_errors.tsv", err_rows)
    write_tsv("rereads.tsv", sorted(reread_rows, key=lambda r: -r["n_reads"]))
    write_tsv("summary.tsv", summ)
    write_tsv("phases.tsv", phase_rows)
    write_tsv("kinds.tsv", kind_rows)
    write_tsv("e5_failures.tsv", fail_rows)
    write_tsv("e5_shared.tsv", shared_rows)
    n5 = sum(1 for r in runs if r["exp"] == "E5")
    print(f"runs: E1 {len(runs) - n5}, E5 {n5}; wrote {len(os.listdir(OUT))} tables to {rel(OUT)}")


if __name__ == "__main__":
    main()
