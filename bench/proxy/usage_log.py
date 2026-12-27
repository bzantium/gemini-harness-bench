"""LiteLLM callback: one JSON line per model call with usage, cost and request shape.

Writes to $USAGE_LOG (default .cache/proxy/usage.jsonl). Records only counts and settings,
never message text, headers other than x-run-id, or keys.
"""
import json, os, time

from litellm.integrations.custom_logger import CustomLogger

PATH = os.environ.get("USAGE_LOG", os.path.join(os.path.dirname(__file__), "..", "..", ".cache", "proxy", "usage.jsonl"))


def _shape(kwargs):
    lp = kwargs.get("litellm_params") or {}
    psr = (lp.get("proxy_server_request") or {})
    headers = psr.get("headers") or {}
    body = psr.get("body") or {}
    opt = kwargs.get("optional_params") or {}
    return {
        "run_id": headers.get("x-run-id"),
        "route": psr.get("url", "").split("?")[0].rsplit("/", 2)[-2:] if psr.get("url") else None,
        "client_model": body.get("model"),
        "n_tools": len(body.get("tools") or []),
        "tool_names": [t.get("name") or (t.get("function") or {}).get("name") or t.get("type") for t in (body.get("tools") or [])],
        "n_messages": len(body.get("messages") or body.get("input") or []) if isinstance(body.get("messages") or body.get("input"), list) else None,
        "client_thinking": body.get("thinking"),
        "client_output_config": body.get("output_config"),
        "client_reasoning": body.get("reasoning") or body.get("reasoning_effort"),
        "client_max_tokens": body.get("max_tokens") or body.get("max_output_tokens"),
        "sent_thinking": opt.get("thinking") or opt.get("thinkingConfig") or opt.get("reasoning_effort"),
        # native Gemini bodies (agy through the passthrough)
        "gen_thinking": (body.get("generationConfig") or {}).get("thinkingConfig"),
        "gen_temperature": (body.get("generationConfig") or {}).get("temperature"),
        "n_function_decls": sum(len(t.get("functionDeclarations") or t.get("function_declarations") or []) for t in (body.get("tools") or []) if isinstance(t, dict)),
        "function_names": [f.get("name") for t in (body.get("tools") or []) if isinstance(t, dict) for f in (t.get("functionDeclarations") or t.get("function_declarations") or [])],
        "system_chars": len(json.dumps(body.get("systemInstruction") or body.get("system_instruction") or body.get("system") or body.get("instructions") or "")),
    }


OUT_PATH = os.environ.get("OUTGOING_LOG", os.path.join(os.path.dirname(PATH), "outgoing.jsonl"))


def _outgoing(body):
    """Shape of the request LiteLLM actually sends to Gemini: settings and counts, never text."""
    if not isinstance(body, dict):
        return {"type": type(body).__name__}
    contents = body.get("contents") or []
    parts = [p for c in contents if isinstance(c, dict) for p in (c.get("parts") or []) if isinstance(p, dict)]
    model_turns = [c for c in contents if isinstance(c, dict) and c.get("role") == "model"]
    fcs = [p for p in parts if "functionCall" in p or "function_call" in p]
    tools = body.get("tools") or []
    return {
        "generationConfig": body.get("generationConfig") or body.get("generation_config"),
        "n_contents": len(contents),
        "n_model_turns": len(model_turns),
        "n_function_calls": len(fcs),
        "n_function_calls_with_signature": sum(1 for p in fcs if p.get("thoughtSignature") or p.get("thought_signature")),
        "n_parts_with_signature": sum(1 for p in parts if p.get("thoughtSignature") or p.get("thought_signature")),
        "n_thought_parts": sum(1 for p in parts if p.get("thought")),
        "n_function_decls": sum(len(t.get("functionDeclarations") or t.get("function_declarations") or []) for t in tools if isinstance(t, dict)),
        "system_chars": len(json.dumps(body.get("systemInstruction") or body.get("system_instruction") or "")),
        "toolConfig": body.get("toolConfig"),
    }


BODY_DIR = os.environ.get("BODY_DIR")  # capture proxy only (port 4001): full request bodies, local, gitignored


def _dump_body(run_id, call_id, body):
    if not BODY_DIR or not run_id:
        return
    d = os.path.join(BODY_DIR, run_id)
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, f"{time.time():.3f}-{call_id}.json"), "w") as f:
        json.dump(body, f, default=str)


class UsageLogger(CustomLogger):
    def log_pre_api_call(self, model, messages, kwargs):
        try:
            add = kwargs.get("additional_args") or {}
            lp = kwargs.get("litellm_params") or {}
            headers = ((lp.get("proxy_server_request") or {}).get("headers") or {})
            rec = {"t": time.time(), "run_id": headers.get("x-run-id"), "model": model,
                   "call_id": kwargs.get("litellm_call_id"), **_outgoing(add.get("complete_input_dict"))}
            _dump_body(headers.get("x-run-id"), kwargs.get("litellm_call_id"), add.get("complete_input_dict"))
        except Exception as e:
            rec = {"t": time.time(), "err": repr(e)[:200]}
        os.makedirs(os.path.dirname(OUT_PATH), exist_ok=True)
        with open(OUT_PATH, "a") as f:
            f.write(json.dumps(rec, default=str) + "\n")

    def _write(self, kwargs, response_obj, start, end, ok, err=None):
        rec = {"t": time.time(), "ok": ok, "latency_s": round((end - start).total_seconds(), 3), **_shape(kwargs)}
        try:
            u = getattr(response_obj, "usage", None) or (response_obj or {}).get("usage")
            if u is not None and not isinstance(u, dict):
                u = u.model_dump() if hasattr(u, "model_dump") else dict(u)
            rec["usage"] = u
        except Exception as e:  # keep logging even if the shape is new
            rec["usage_err"] = repr(e)[:200]
        rec["cost_usd"] = kwargs.get("response_cost")
        if err:
            rec["error"] = str(err)[:500]
        os.makedirs(os.path.dirname(PATH), exist_ok=True)
        with open(PATH, "a") as f:
            f.write(json.dumps(rec, default=str) + "\n")

    async def async_log_success_event(self, kwargs, response_obj, start_time, end_time):
        self._write(kwargs, response_obj, start_time, end_time, True)

    async def async_log_failure_event(self, kwargs, response_obj, start_time, end_time):
        self._write(kwargs, response_obj, start_time, end_time, False, kwargs.get("exception"))


logger = UsageLogger()
