"""Redact the local home directory from run records before they are committed.

Plain text and whole JSON lines are easy: replace the home path with "~". agy's streams are not:
it streams its answer as many small `*_delta` events, so a path like /home/<user>/.cache/... can be
split across several JSON lines and no single line contains it. `redact_stream` joins the deltas of
each step, finds the home path in the joined text, and cuts it out of the pieces it spans, so the
stream keeps one JSON object per line and every line number stays where it was.

    python analysis/redact.py FILE...      # rewrite .jsonl.gz / .jsonl / .tsv files in place
"""
import gzip, io, json, os, re, sys

HOME = os.path.expanduser("~")
# A home path cut off by a truncation (e.g. "rootdir: /home/" plus part of the user name) is still a
# home path: the parent dir followed by a non-empty prefix of the user name, then a non-word char or
# the end of the text. Other users' paths (/home/runner, /home/user) are left alone.
_USER = os.path.basename(HOME)
PARTIAL = re.compile(re.escape(os.path.dirname(HOME)) + "/(?:"
                     + "|".join(re.escape(_USER[:k]) for k in range(len(_USER), 0, -1)) + r")(?![\w.-])")
# Claude Code names its project and tmp folders after the path with "/" and "." turned into "-"
# ("-home-<user>--cache-ghb-runs-..."): the same home path in another spelling.
SLUG = HOME.replace("/", "-")


def redact_text(s):
    s = s.replace(HOME, "~").replace(SLUG, "-~")
    return PARTIAL.sub("~", s)


def _delta_fields(obj, path=()):
    """(path, value) of every string field whose key ends in _delta."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            if isinstance(v, str) and k.endswith("_delta"):
                yield path + (k,), v
            elif isinstance(v, (dict, list)):
                yield from _delta_fields(v, path + (k,))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield from _delta_fields(v, path + (i,))


def _set(obj, path, value):
    for k in path[:-1]:
        obj = obj[k]
    obj[path[-1]] = value


def _step_key(obj, path):
    su = obj.get("step_update") if isinstance(obj, dict) else None
    if isinstance(su, dict):
        return (su.get("conversation_id"), su.get("step_index"), path[-1])
    return (None, None, path[-1])


def redact_stream(lines):
    """lines: list of str (one JSON object or other text per line). Returns (new_lines, n_changed)."""
    objs = []
    for l in lines:
        try:
            objs.append(json.loads(l) if l.lstrip().startswith("{") else None)
        except json.JSONDecodeError:
            objs.append(None)
    # 1) deltas: group by step and field, join, cut the home path out of the pieces it spans
    groups = {}
    for i, o in enumerate(objs):
        if o is None:
            continue
        for path, v in _delta_fields(o):
            groups.setdefault(_step_key(o, path), []).append((i, path, v))
    touched = set()
    for pieces in groups.values():
        text = "".join(v for _, _, v in pieces)
        spans = [(m.start(), m.end(), "-~" if m.group(0) == SLUG else "~")
                 for m in re.finditer(re.escape(HOME) + "|" + re.escape(SLUG), text)]
        if not spans:
            continue
        new = [list(v) for _, _, v in pieces]  # per piece, list of chars
        starts, pos = [], 0
        for _, _, v in pieces:
            starts.append(pos)
            pos += len(v)
        for s, e, rep in spans:
            first = True
            for k, (_, _, v) in enumerate(pieces):
                a, b = starts[k], starts[k] + len(v)
                lo, hi = max(a, s), min(b, e)
                if lo >= hi:
                    continue
                for j in range(lo - a, hi - a):
                    new[k][j] = ""
                if first:
                    new[k][lo - a] = rep
                    first = False
        for k, (i, path, v) in enumerate(pieces):
            nv = "".join(new[k])
            if nv != v:
                _set(objs[i], path, nv)
                touched.add(i)
    out, n = [], 0
    for i, l in enumerate(lines):
        o = objs[i]
        if o is not None and i in touched:
            nl = json.dumps(o, ensure_ascii=False, separators=(",", ":"))
        else:
            nl = l
        # 2) whole lines: any home path left in a single line
        nl2 = redact_text(nl)
        if nl2 != l:
            n += 1
        out.append(nl2)
    return out, n


def redact_file(path):
    if path.endswith(".gz"):
        with gzip.open(path, "rt", encoding="utf-8", errors="surrogateescape", newline="") as f:
            raw = f.read()
    else:
        raw = open(path, encoding="utf-8", errors="surrogateescape", newline="").read()
    lines = raw.split("\n")
    new, n = redact_stream(lines) if ".jsonl" in path else ([redact_text(l) for l in lines], None)
    if n is None:
        n = sum(a != b for a, b in zip(lines, new))
    if not n:
        return 0
    data = "\n".join(new).encode("utf-8", errors="surrogateescape")
    if path.endswith(".gz"):
        buf = io.BytesIO()
        with gzip.GzipFile(fileobj=buf, mode="wb", mtime=0, filename="") as g:
            g.write(data)
        data = buf.getvalue()
    with open(path, "wb") as f:
        f.write(data)
    return n


def contains_home(path):
    op = gzip.open if path.endswith(".gz") else open
    with op(path, "rt", errors="replace") as f:
        raw = f.read()
    if HOME in raw or SLUG in raw or PARTIAL.search(raw):
        return True
    # joined deltas
    lines = raw.split("\n")
    groups = {}
    for l in lines:
        if not l.lstrip().startswith("{"):
            continue
        try:
            o = json.loads(l)
        except json.JSONDecodeError:
            continue
        for p, v in _delta_fields(o):
            groups.setdefault(_step_key(o, p), []).append(v)
    return any(HOME in "".join(v) or SLUG in "".join(v) for v in groups.values())


if __name__ == "__main__":
    total = 0
    for p in sys.argv[1:]:
        n = redact_file(p)
        if n:
            print(f"{p}: {n} lines")
            total += 1
    print(f"rewrote {total} files")
