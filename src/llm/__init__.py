import os

from .client import LLMClient


def create_llm_client() -> LLMClient:
    from .ollama import OllamaClient

    ollama = OllamaClient(
        model=os.getenv("OLLAMA_MODEL", "qwen2.5:7b"),
        base_url=os.getenv("OLLAMA_BASE_URL", "http://localhost:11434"),
    )

    from .fallback import FallbackClient

    api_chain: LLMClient = ollama
    anthropic_key = os.getenv("ANTHROPIC_API_KEY", "")
    if anthropic_key:
        from .anthropic import AnthropicClient

        anthropic = AnthropicClient(
            model=os.getenv("ANTHROPIC_MODEL", "claude-haiku-5-5"),
            api_key=anthropic_key,
        )
        api_chain = FallbackClient(primary=anthropic, fallback=ollama)

    if os.getenv("LLM_PROVIDER", "").strip().lower() == "claude-code":
        from .claude_code import ClaudeCodeClient

        claude_code = ClaudeCodeClient(model=os.getenv("CLAUDE_CODE_MODEL", "sonnet"))
        return FallbackClient(primary=claude_code, fallback=api_chain)

    return api_chain
