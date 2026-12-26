"""Smallest native and OpenAI-compatible calls to gemini-4-neon; prints usage only (never the key).

Run: eval "$(grep -E '^export GEMINI_API_KEY=' ~/.zshrc)"; python3 results/probe/api_smoke.py
"""
import json, os, sys, time, urllib.request, urllib.error

KEY = os.environ["GEMINI_API_KEY"]
BASE = "https://generativelanguage.googleapis.com/v1beta"
MODEL = sys.argv[1] if len(sys.argv) > 1 else "gemini-4-neon"


def post(url, body, headers):
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers={"content-type": "application/json", **headers})
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return r.status, json.loads(r.read()), time.time() - t0
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()[:600], time.time() - t0


out = {}
for level in ["low", "high"]:
    s, d, dt = post(f"{BASE}/models/{MODEL}:generateContent",
                    {"contents": [{"role": "user", "parts": [{"text": "Reply with exactly: pong"}]}],
                     "generationConfig": {"thinkingConfig": {"thinkingLevel": level}}},
                    {"x-goog-api-key": KEY})
    out[f"native-{level}"] = {"status": s, "s": round(dt, 2),
                              "text": d["candidates"][0]["content"]["parts"][-1].get("text") if s == 200 else d,
                              "usage": d.get("usageMetadata") if s == 200 else None,
                              "modelVersion": d.get("modelVersion") if s == 200 else None}

# OpenAI-compatible chat completions with a tool, reasoning_effort high
tools = [{"type": "function", "function": {"name": "read_file", "description": "Read a file",
          "parameters": {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}}}]
s, d, dt = post(f"{BASE}/openai/chat/completions",
                {"model": MODEL, "reasoning_effort": "high", "tools": tools,
                 "messages": [{"role": "user", "content": "Read the file README.md using the tool."}]},
                {"authorization": f"Bearer {KEY}"})
out["openai-chat-tool"] = {"status": s, "s": round(dt, 2),
                           "msg": d["choices"][0]["message"] if s == 200 else d,
                           "usage": d.get("usage") if s == 200 else None}
# OpenAI Responses API (Codex wire_api = "responses")
s, d, dt = post(f"{BASE}/openai/responses",
                {"model": MODEL, "input": "Reply with exactly: pong"},
                {"authorization": f"Bearer {KEY}"})
out["openai-responses"] = {"status": s, "s": round(dt, 2), "body": d if s != 200 else {"output": d.get("output"), "usage": d.get("usage")}}
print(json.dumps(out, indent=1))
