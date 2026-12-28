"""Redacted extracts from the request-capture probe (one mi_replace_pad run per harness).

Reads the full request bodies in .cache/proxy/bodies (gitignored: Claude Code and Codex from the
capture proxy's BODY_DIR, agy from the raw HTTP tap of its /gemini route) and writes only what the
anatomy analysis needs to results/anatomy/capture/:
  - surface.tsv: system prompt size, tool count, tool schema size, generation config, per harness
  - tools.tsv: every declared tool with its schema size and parameter names
  - sections.tsv: the system prompt's section headings (themes), not its text
  - first_turn.tsv: the parts of the first user turn (wrappers the harness adds around the task)
  - tool_results.tsv: how tool output is sent back (part type, wrapper keys, size, first 240 chars)
Home paths become ~, the probe workspace becomes <ws>. Fails if a key-like string shows up.

    .venv/bin/python analysis/capture_extract.py
"""
import csv, glob, json, os, re, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
B = os.path.join(ROOT, ".cache", "proxy", "bodies")
OUT = os.path.join(ROOT, "results", "anatomy", "capture")
HOME = os.path.expanduser("~")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from redact import redact_text  # noqa: E402
KEYLIKE = re.compile(r"AIza[0-9A-Za-z_\-]{20,}|sk-(?!local-bench)[A-Za-z0-9]{20,}|ya29\.[0-9A-Za-z_\-]+")


def scrub(s):
    """Home path out, also when a truncation cut it short (see analysis/redact.py)."""
    return redact_text(s)


def agy_bodies():
    raw = b"".join(open(f, "rb").read() for f in sorted(glob.glob(os.path.join(B, "agy-tap", "*.bin"))))
    out, i = [], 0
    while True:
        m = re.search(rb"POST (\S+) HTTP/1.1\r\n", raw[i:])
        if not m:
            return out
        s = i + m.start()
        he = raw.index(b"\r\n\r\n", s)
        n = int(re.search(rb"(?i)content-length: (\d+)", raw[s:he]).group(1))
        out.append(json.loads(raw[he + 4:he + 4 + n]))
        i = he + 4 + n


def bodies(arm):
    if arm == "agy":
        return agy_bodies()
    d = glob.glob(os.path.join(B, f"capture-{arm}-*"))[0]
    return [json.load(open(f)) for f in sorted(glob.glob(os.path.join(d, "*.json")))]


def g(b, *names):
    for n in names:
        if n in b:
            return b[n]
    return None


def write(name, rows, cols):
    with open(os.path.join(OUT, name), "w", newline="") as f:
        w = csv.writer(f, delimiter="\t", lineterminator="\n")
        w.writerow(cols)
        for r in rows:
            w.writerow([scrub(str(r.get(c, ""))).replace("\t", " ").replace("\n", "\\n") for c in cols])


def main():
    os.makedirs(OUT, exist_ok=True)
    surface, tools, sections, first, results = [], [], [], [], []
    for arm in ["agy", "claude", "codex"]:
        bs = bodies(arm)
        b0 = bs[0]
        si = g(b0, "systemInstruction", "system_instruction") or {}
        st = "".join(p.get("text", "") for p in si.get("parts", []))
        decls = [f for t in (b0.get("tools") or []) for f in (g(t, "functionDeclarations", "function_declarations") or [])]
        surface.append({"harness": arm, "n_requests": len(bs), "system_chars": len(st),
                        "n_tools": len(decls), "tool_schema_chars": sum(len(json.dumps(f)) for f in decls),
                        "first_turn_chars": len(json.dumps(b0["contents"][0])),
                        "generationConfig": json.dumps(g(b0, "generationConfig", "generation_config")),
                        "toolConfig": json.dumps(b0.get("toolConfig"))})
        for f in decls:
            params = (f.get("parameters") or f.get("parametersJsonSchema") or {}).get("properties") or {}
            tools.append({"harness": arm, "tool": f["name"], "schema_chars": len(json.dumps(f)),
                          "description_chars": len(f.get("description", "")), "params": ",".join(params)})
        for line in st.splitlines():
            if re.match(r"^\s*(#{1,4} |<[a-z_]+>$|[A-Z][A-Za-z /&-]{3,60}:$)", line):
                sections.append({"harness": arm, "heading": line.strip()[:100]})
        for k, p in enumerate(b0["contents"][0].get("parts", [])):
            t = p.get("text", "")
            first.append({"harness": arm, "part": k, "chars": len(t), "starts": t[:160]})
        seen = set()
        for b in bs:
            for c in b["contents"]:
                for p in c.get("parts", []):
                    fr = g(p, "functionResponse", "function_response")
                    if not fr:
                        continue
                    key = json.dumps(fr, sort_keys=True)[:400]
                    if key in seen:
                        continue
                    seen.add(key)
                    resp = fr.get("response")
                    text = json.dumps(resp) if not isinstance(resp, str) else resp
                    results.append({"harness": arm, "tool": fr.get("name"),
                                    "response_keys": ",".join(resp) if isinstance(resp, dict) else type(resp).__name__,
                                    "chars": len(text), "starts": text[:240]})
    write("surface.tsv", surface, list(surface[0]))
    write("tools.tsv", tools, ["harness", "tool", "schema_chars", "description_chars", "params"])
    write("sections.tsv", sections, ["harness", "heading"])
    write("first_turn.tsv", first, ["harness", "part", "chars", "starts"])
    write("tool_results.tsv", results, ["harness", "tool", "response_keys", "chars", "starts"])
    for f in glob.glob(os.path.join(OUT, "*.tsv")):
        if KEYLIKE.search(open(f).read()):
            os.remove(f)
            raise SystemExit(f"key-like string in {f}; removed")
    print("wrote", OUT)


if __name__ == "__main__":
    main()
