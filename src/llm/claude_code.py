import json
import os
import subprocess
import tempfile

from .client import LLMClient

# Credentials that would make `claude -p` bill the API instead of the subscription:
# in print mode an API key always wins over the claude.ai login.
_API_CREDENTIALS = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")
_TIMEOUT_SECONDS = 300


class ClaudeCodeClient(LLMClient):
    """Runs Claude Code headless on the user's own subscription.

    --safe-mode keeps the subscription login while skipping the user's CLAUDE.md,
    hooks, skills and MCP servers (--bare would skip them too but forces API billing).
    No tools: the bot does the research, the model only writes the analysis.
    """

    def __init__(self, model: str, binary: str = "claude"):
        self.model = model
        self._binary = binary

    def complete(self, system: str, user: str) -> str:
        env = {k: v for k, v in os.environ.items() if k not in _API_CREDENTIALS}
        with tempfile.TemporaryDirectory() as workdir:
            system_file = os.path.join(workdir, "system.txt")
            with open(system_file, "w") as f:
                f.write(system)
            cmd = [
                self._binary, "-p", "Analise a vaga abaixo seguindo as instruções do sistema.",
                "--model", self.model,
                "--system-prompt-file", system_file,
                "--tools", "",
                "--safe-mode",
                "--no-session-persistence",
                "--output-format", "json",
            ]  # fmt: skip
            try:
                proc = subprocess.run(
                    cmd,
                    input=user,
                    capture_output=True,
                    text=True,
                    env=env,
                    cwd=workdir,
                    timeout=_TIMEOUT_SECONDS,
                )
            except subprocess.TimeoutExpired as e:
                raise RuntimeError(f"Claude Code timed out after {_TIMEOUT_SECONDS}s") from e
        try:
            payload = json.loads(proc.stdout)
        except ValueError as e:
            raise RuntimeError(
                f"Claude Code returned non-JSON output (exit {proc.returncode}):"
                f" {proc.stdout[:200]!r} {proc.stderr[:200]!r}"
            ) from e
        result = payload.get("result") or ""
        # Auth and rate-limit failures come back as is_error with subtype "success".
        if payload.get("is_error") or not result:
            raise RuntimeError(f"Claude Code returned an error: {result[:200] or payload}")
        return result
