from anthropic import Anthropic

from .client import LLMClient

# Haiku 5.5 thinks adaptively by default and thinking counts toward max_tokens,
# so the limit leaves headroom above the ~8k the enrichment answer needs.
_MAX_TOKENS = 16000
# Low effort keeps cost and runtime close to Haiku 4.5, which ran without thinking.
_EFFORT = "low"


class AnthropicClient(LLMClient):
    def __init__(self, model: str, api_key: str):
        self.model = model
        self._client = Anthropic(api_key=api_key)

    def complete(self, system: str, user: str) -> str:
        message = self._client.messages.create(
            model=self.model,
            max_tokens=_MAX_TOKENS,
            output_config={"effort": _EFFORT},
            system=system,
            messages=[{"role": "user", "content": user}],
        )
        # A response may start with thinking blocks: pick the text blocks by type.
        text = "".join(block.text for block in message.content if block.type == "text")
        if message.stop_reason == "refusal" or not text:
            # Raising lets FallbackClient hand the job to the local model.
            raise RuntimeError(
                f"Anthropic returned no usable text (stop_reason={message.stop_reason})"
            )
        return text
