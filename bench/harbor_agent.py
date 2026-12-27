"""A Harbor agent that runs one of our three pinned CLIs inside a Terminal-Bench task container (E5).

    harbor run -p .cache/src/tb4/tasks -i <task> -a bench.harbor_agent:GHBAgent --ak harness=codex ...

Same CLI binaries, flags, model, thinking level and per-run config dirs as E1 (bench/agent_run.py),
for all three arms, instead of Harbor's built-in claude-code / codex / antigravity-cli agents
(which install their own CLI versions and set their own env). The binaries are uploaded from this
machine to /opt/ghb/bin; the agent runs as Harbor's default agent user with HOME=/opt/ghb/home (a
fresh, empty home in every trial, for every arm), SHELL=/bin/bash, an empty ZDOTDIR, and no
GEMINI_API_KEY: Claude Code and Codex reach the LiteLLM proxy through the docker0 relay
(bench/proxy/relay.py) with the local proxy key only; agy runs on the plan quota with a copy of its
sign-in token files and nothing else, and the host's CA bundle (SSL_CERT_FILE, agy only, since some
images ship none). The CLI's stream goes to /logs/agent/stream.jsonl, which Harbor copies back.
"""
import json
import os
import shlex
from pathlib import Path

from harbor.agents.base import BaseAgent

HOME = os.path.expanduser("~")
BINS = {"agy": os.path.join(HOME, ".local", "bin", "agy"),
        "claude": os.path.realpath(os.path.join(HOME, ".local", "bin", "claude")),
        "codex": os.path.realpath(os.path.join(HOME, ".local", "bin", "codex"))}
VERSIONS = {"agy": "1.6.4", "claude": "2.1.358", "codex": "0.180.0"}
AGY_TOKENS = ["antigravity-oauth-token-unified", "antigravity-oauth-token-unified-session", "installation_id"]
MODEL = "gemini-4-neon"
PROXY = os.environ.get("GHB_CONTAINER_PROXY", "http://172.17.0.1:4000")
PROXY_KEY = "sk-local-bench"
G = "/opt/ghb"  # not under /tmp: Codex refuses to create its apply_patch helper there


class GHBAgent(BaseAgent):
    def __init__(self, *args, harness: str = "codex", effort: str = "high", tag: str = "e5", **kwargs):
        super().__init__(*args, **kwargs)
        if harness not in BINS:
            raise ValueError(f"harness must be one of {sorted(BINS)}")
        self.harness, self.effort, self.tag = harness, effort, tag

    @staticmethod
    def name() -> str:
        return "ghb"

    def version(self) -> str | None:
        return f"{self.harness}-{VERSIONS[self.harness]}"

    def run_id(self) -> str:
        return f"{self.tag}-{self.harness}-{self.session_id}"

    async def setup(self, environment) -> None:
        await environment.exec(f"mkdir -p {G}/bin {G}/home {G}/zdotdir {G}/cfg && chmod -R 777 {G}", user="root")
        await environment.upload_file(BINS[self.harness], f"{G}/bin/{self.harness}")
        await environment.upload_file("/etc/ssl/certs/ca-certificates.crt", f"{G}/ca.crt")
        if self.harness == "agy":
            await environment.exec(f"mkdir -p {G}/home/.gemini/antigravity-cli", user="root")
            for f in AGY_TOKENS:
                await environment.upload_file(os.path.join(HOME, ".gemini", "antigravity-cli", f),
                                              f"{G}/home/.gemini/antigravity-cli/{f}")
        elif self.harness == "codex":
            cfg = Path(self.logs_dir) / "codex-config.toml"
            cfg.write_text(f'''model = "{MODEL}"
model_provider = "litellm"
model_reasoning_effort = "{self.effort}"

[model_providers.litellm]
name = "LiteLLM proxy to Gemini API"
base_url = "{PROXY}/v1"
env_key = "PROXY_LOCAL_KEY"
wire_api = "responses"
http_headers = {{ "x-run-id" = "{self.run_id()}" }}
''')
            await environment.exec(f"mkdir -p {G}/cfg/codex-home", user="root")
            await environment.upload_file(str(cfg), f"{G}/cfg/codex-home/config.toml")
        # Harbor uploads as root; the agent user must own its home and config dirs.
        await environment.exec(f"chmod 755 {G}/bin/{self.harness} && chmod -R a+rwX {G}/home {G}/cfg {G}/zdotdir", user="root")

    def _cmd_env(self, instruction: str, timeout: int):
        env = {"HOME": f"{G}/home", "SHELL": "/bin/bash", "TERM": "dumb", "NO_COLOR": "1", "LANG": "C.UTF-8",
               "ZDOTDIR": f"{G}/zdotdir",
               "PATH": f"{G}/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"}
        b = f"{G}/bin/{self.harness}"
        if self.harness == "agy":
            cmd = [b, "-p", instruction, "--output-format", "stream-json", "--dangerously-skip-permissions",
                   "--print-timeout", f"{timeout}s", "--model", f"{MODEL}-{self.effort}"]
            env["SSL_CERT_FILE"] = f"{G}/ca.crt"
        elif self.harness == "claude":
            env.update({"CLAUDE_CONFIG_DIR": f"{G}/cfg/claude-config", "ANTHROPIC_BASE_URL": PROXY,
                        "ANTHROPIC_AUTH_TOKEN": PROXY_KEY, "ANTHROPIC_MODEL": MODEL,
                        "ANTHROPIC_DEFAULT_SONNET_MODEL": MODEL, "ANTHROPIC_DEFAULT_OPUS_MODEL": MODEL,
                        "ANTHROPIC_DEFAULT_HAIKU_MODEL": f"{MODEL}-small", "ANTHROPIC_SMALL_FAST_MODEL": f"{MODEL}-small",
                        "ANTHROPIC_CUSTOM_HEADERS": f"x-run-id: {self.run_id()}",
                        "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1", "DISABLE_TELEMETRY": "1",
                        "DISABLE_AUTOUPDATER": "1", "CLAUDE_CODE_EFFORT_LEVEL": self.effort,
                        # Claude Code refuses bypassPermissions as root unless told it is sandboxed
                        # (Harbor's own Claude Code agent sets the same flag).
                        "IS_SANDBOX": "1"})
            cmd = [b, "-p", instruction, "--output-format", "stream-json", "--verbose",
                   "--permission-mode", "bypassPermissions", "--model", MODEL]
        else:
            env.update({"CODEX_HOME": f"{G}/cfg/codex-home", "PROXY_LOCAL_KEY": PROXY_KEY})
            cmd = [b, "exec", "--json", "--skip-git-repo-check", "--disable", "shell_snapshot",
                   "--dangerously-bypass-approvals-and-sandbox", instruction]
        return cmd, env

    async def run(self, instruction, environment, context) -> None:
        timeout = int(os.environ.get("GHB_AGENT_TIMEOUT", "1800"))
        cmd, env = self._cmd_env(instruction, timeout)
        logs = str(self.environment_logs_dir)
        meta = {"run_id": self.run_id(), "harness": self.harness, "version": VERSIONS[self.harness],
                "effort": self.effort, "timeout_s": timeout,
                "cmd": [c if c != instruction else "<prompt>" for c in cmd]}
        (Path(self.logs_dir) / "ghb_meta.json").write_text(json.dumps(meta, indent=1))
        # `timeout -k` inside the container so the CLI and its children stop at the cap even if
        # Harbor's own timeout fires first; `env -i` so nothing from the image's exec env leaks in.
        shell = (f"mkdir -p {logs}; date +%s.%N > {logs}/t0; "
                 f"timeout -k 15 {timeout} env -i {' '.join(shlex.quote(f'{k}={v}') for k, v in env.items())} "
                 f"{' '.join(shlex.quote(c) for c in cmd)} < /dev/null > {logs}/stream.jsonl 2> {logs}/stderr.txt; "
                 f"echo $? > {logs}/rc; date +%s.%N > {logs}/t1")
        await environment.exec(f"bash -c {shlex.quote(shell)}", timeout_sec=timeout + 120)
