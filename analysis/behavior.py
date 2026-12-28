"""Behavior traces: each CLI's stream -> one list of tool events in common kinds, plus run metrics.

Common kinds (archive/research-post/plan.md, "Metrics"): read, search, edit, test, run, git, task, subagent, other.
Shell commands are classified by what they do, so `cat` through a shell tool and agy's `read_file`
both count as a read.
"""
import gzip, json, os, re

TEST = re.compile(r"\b(pytest|unittest)\b")
EDIT = re.compile(r"(apply_patch\s*<<|\*\*\* Begin Patch|\bsed -i\b|\bperl -pi\b|>\s*[\w./-]+\.py\b|write_text\(|open\([^)]*['\"]w['\"]|cat\s*>|tee\s+[\w./-]+\.py)")
READ = re.compile(r"^\s*(cat|sed -n|head|tail|nl|less|bat|awk)\b")
SEARCH = re.compile(r"^\s*(grep|rg|find|ls|tree|fd|git grep)\b")
GIT = re.compile(r"^\s*git\b")


def unwrap(cmd):
    """Strip the `/usr/bin/zsh -lc '...'` wrapper Codex puts around commands."""
    m = re.match(r"^\S*(?:zsh|bash|sh) -l?c (['\"])(.*)\1$", cmd.strip(), re.S)
    return m.group(2) if m else cmd


def shell_kind(cmd):
    c = unwrap(cmd)
    if EDIT.search(c):
        return "edit"
    if TEST.search(c):
        return "test"
    if READ.match(c):
        return "read"
    if SEARCH.match(c):
        return "search"
    if GIT.match(c):
        return "git"
    return "run"


def load(path):
    op = gzip.open if path.endswith(".gz") else open
    out = []
    with op(path, "rt", errors="replace") as f:
        for l in f:
            if l.strip().startswith("{"):
                try:
                    out.append(json.loads(l))
                except json.JSONDecodeError:
                    pass
    return out


AGY = {"read_file": "read", "edit_file": "edit", "write_file": "edit", "manage_task": "task", "update_steps": "task",
       "schedule": "task", "invoke_subagent": "subagent", "define_subagent": "subagent", "manage_subagents": "subagent",
       "swarm": "subagent", "search_web": "other", "send_message": "other", "ask_question": "other", "run_workflow": "other"}
CLAUDE = {"Read": "read", "Edit": "edit", "Write": "edit", "MultiEdit": "edit", "NotebookEdit": "edit", "Grep": "search",
          "Glob": "search", "Agent": "subagent", "Task": "subagent", "TodoWrite": "task", "ToolSearch": "other"}


def events(harness, lines):
    """[(kind, tool_name, command_or_path)] in order."""
    ev = []
    for e in lines:
        if harness == "agy":
            su = e.get("step_update") or {}
            if su.get("step_type") == "tool" and su.get("state") == "DONE":
                name = su.get("tool_name")
                params = (su.get("tool_info") or {}).get("parameters") or {}
                if name == "run_command":
                    cmd = params.get("CommandLine", "")
                    ev.append((shell_kind(cmd), name, cmd))
                else:
                    ev.append((AGY.get(name, "other"), name, json.dumps(params)[:200]))
        elif harness == "claude" and e.get("type") == "assistant":
            for c in e["message"]["content"]:
                if c.get("type") == "tool_use":
                    if c["name"] == "Bash":
                        cmd = c["input"].get("command", "")
                        ev.append((shell_kind(cmd), "Bash", cmd))
                    else:
                        ev.append((CLAUDE.get(c["name"], "other"), c["name"], json.dumps(c["input"])[:200]))
        elif harness == "codex" and e.get("type") == "item.completed":
            it = e.get("item") or {}
            if it.get("type") == "command_execution":
                ev.append((shell_kind(it.get("command", "")), "exec_command", it.get("command", "")))
            elif it.get("type") == "file_change":
                ev.append(("edit", "apply_patch", json.dumps(it.get("changes"))[:200]))
            elif it.get("type") in ("mcp_tool_call", "web_search"):
                ev.append(("other", it.get("type"), ""))
    return ev


def metrics(harness, lines, run_dir_name="", home="~"):
    ev = events(harness, lines)
    kinds = [k for k, _, _ in ev]
    edits = [i for i, k in enumerate(kinds) if k == "edit"]
    tests = [i for i, k in enumerate(kinds) if k == "test"]
    first_edit = edits[0] if edits else None
    m = {"tool_calls": len(ev)}
    for k in ("read", "search", "edit", "test", "run", "git", "task", "subagent", "other"):
        m[f"n_{k}"] = kinds.count(k)
    m["looks_before_first_edit"] = sum(1 for k in kinds[:first_edit] if k in ("read", "search")) if edits else None
    m["first_edit_at"] = first_edit
    m["tested_after_last_edit"] = (bool(tests) and tests[-1] > edits[-1]) if edits else None
    runs = [i for i, k in enumerate(kinds) if k in ("test", "run")]
    m["verified_after_last_edit"] = (bool(runs) and runs[-1] > edits[-1]) if edits else None
    # commands that look outside the workspace (home folder listings, other repos)
    outside = 0
    for k, n, c in ev:
        s = unwrap(c)
        if re.search(r"(^|\s)(/home/\w+|~)(/[^\s]*)?", s) and run_dir_name not in s:
            outside += 1
    m["outside_workspace_cmds"] = outside
    return m, ev
