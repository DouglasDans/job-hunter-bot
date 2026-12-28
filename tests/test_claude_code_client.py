import json
import subprocess
from types import SimpleNamespace

import pytest

from src.llm.claude_code import ClaudeCodeClient


def _run_returning(stdout: str, returncode: int = 0, calls: list | None = None):
    def run(cmd, **kwargs):
        if calls is not None:
            calls.append((cmd, kwargs))
        return SimpleNamespace(stdout=stdout, stderr="", returncode=returncode)

    return run


def _ok(result: str = "match_score: 7.0\n\n## Red Flags") -> str:
    return json.dumps({"type": "result", "subtype": "success", "is_error": False, "result": result})


def test_complete_returns_result_text(monkeypatch):
    monkeypatch.setattr(subprocess, "run", _run_returning(_ok("resposta")))
    assert ClaudeCodeClient(model="sonnet").complete("sys", "user") == "resposta"


def test_complete_runs_isolated_headless_sonnet(monkeypatch):
    calls: list = []
    monkeypatch.setattr(subprocess, "run", _run_returning(_ok(), calls=calls))
    ClaudeCodeClient(model="sonnet").complete("sys", "user prompt")
    cmd, kwargs = calls[0]
    assert cmd[:2] == ["claude", "-p"]
    assert cmd[cmd.index("--model") + 1] == "sonnet"
    assert cmd[cmd.index("--tools") + 1] == ""
    for flag in ("--safe-mode", "--no-session-persistence", "--system-prompt-file"):
        assert flag in cmd
    assert cmd[cmd.index("--output-format") + 1] == "json"
    assert kwargs["input"] == "user prompt"


def test_complete_writes_system_prompt_to_file(monkeypatch):
    seen = {}

    def run(cmd, **kwargs):
        with open(cmd[cmd.index("--system-prompt-file") + 1]) as f:
            seen["system"] = f.read()
        return SimpleNamespace(stdout=_ok(), stderr="", returncode=0)

    monkeypatch.setattr(subprocess, "run", run)
    ClaudeCodeClient(model="sonnet").complete("regras do system", "user")
    assert seen["system"] == "regras do system"


def test_complete_drops_api_key_so_subscription_is_used(monkeypatch):
    calls: list = []
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "tok-test")
    monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", "oauth-test")
    monkeypatch.setattr(subprocess, "run", _run_returning(_ok(), calls=calls))
    ClaudeCodeClient(model="sonnet").complete("sys", "user")
    env = calls[0][1]["env"]
    assert "ANTHROPIC_API_KEY" not in env
    assert "ANTHROPIC_AUTH_TOKEN" not in env
    assert env["CLAUDE_CODE_OAUTH_TOKEN"] == "oauth-test"


def test_complete_raises_when_result_is_error(monkeypatch):
    out = json.dumps({"subtype": "success", "is_error": True, "result": "Not logged in"})
    monkeypatch.setattr(subprocess, "run", _run_returning(out))
    with pytest.raises(RuntimeError, match="Not logged in"):
        ClaudeCodeClient(model="sonnet").complete("sys", "user")


def test_complete_raises_on_non_json_output(monkeypatch):
    monkeypatch.setattr(subprocess, "run", _run_returning("boom", returncode=1))
    with pytest.raises(RuntimeError):
        ClaudeCodeClient(model="sonnet").complete("sys", "user")


def test_complete_raises_on_empty_result(monkeypatch):
    monkeypatch.setattr(subprocess, "run", _run_returning(_ok("")))
    with pytest.raises(RuntimeError):
        ClaudeCodeClient(model="sonnet").complete("sys", "user")


def test_complete_raises_on_timeout(monkeypatch):
    def run(cmd, **kwargs):
        raise subprocess.TimeoutExpired(cmd, kwargs["timeout"])

    monkeypatch.setattr(subprocess, "run", run)
    with pytest.raises(RuntimeError, match="timed out"):
        ClaudeCodeClient(model="sonnet").complete("sys", "user")


def test_create_llm_client_uses_claude_code_with_api_fallback(monkeypatch):
    from src.llm import create_llm_client
    from src.llm.fallback import FallbackClient

    monkeypatch.setenv("LLM_PROVIDER", "claude-code")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    monkeypatch.delenv("CLAUDE_CODE_MODEL", raising=False)
    client = create_llm_client()
    assert isinstance(client._primary, ClaudeCodeClient)
    assert client._primary.model == "sonnet"
    assert isinstance(client._fallback, FallbackClient)
    assert client._fallback._primary.model == "claude-haiku-5-5"


def test_create_llm_client_claude_code_without_api_key_falls_back_to_ollama(monkeypatch):
    from src.llm import create_llm_client
    from src.llm.ollama import OllamaClient

    monkeypatch.setenv("LLM_PROVIDER", "claude-code")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    client = create_llm_client()
    assert isinstance(client._primary, ClaudeCodeClient)
    assert isinstance(client._fallback, OllamaClient)
