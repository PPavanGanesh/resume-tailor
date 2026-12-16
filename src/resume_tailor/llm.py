"""Model providers.

``claude`` (default) uses the Anthropic SDK with structured outputs.
``openai`` talks to any OpenAI-compatible endpoint (OpenAI, Ollama, vLLM, LM Studio)
and needs ``pip install resume-tailor[openai]``.
"""

from __future__ import annotations

import os
from typing import Protocol, TypeVar

from pydantic import BaseModel

T = TypeVar("T", bound=BaseModel)

DEFAULT_CLAUDE_MODEL = "claude-opus-5-5"


class LLMError(RuntimeError):
    pass


class Provider(Protocol):
    name: str

    def structured(self, system: str, user: str, schema: type[T]) -> T: ...


class ClaudeProvider:
    name = "claude"

    def __init__(self, model: str | None = None, effort: str = "high"):
        import anthropic

        self.anthropic = anthropic
        self.client = anthropic.Anthropic()
        self.model = model or os.environ.get("RESUME_TAILOR_MODEL", DEFAULT_CLAUDE_MODEL)
        self.effort = effort

    def structured(self, system: str, user: str, schema: type[T]) -> T:
        a = self.anthropic
        try:
            # Server-side fallbacks retry on another model if a safety classifier
            # declines a (benign) request, instead of failing the run.
            resp = self.client.beta.messages.parse(
                model=self.model,
                max_tokens=16000,
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
                thinking={"type": "adaptive"},
                output_config={"effort": self.effort},
                system=system,
                messages=[{"role": "user", "content": user}],
                output_format=schema,
            )
        except a.AuthenticationError as e:
            raise LLMError("Anthropic credentials not found. Run `ant auth login` or set "
                           "ANTHROPIC_API_KEY, or use --offline.") from e
        except a.RateLimitError as e:
            raise LLMError("Rate limited by the Anthropic API; try again shortly.") from e
        except a.APIStatusError as e:
            raise LLMError(f"Anthropic API error {e.status_code}: {e.message}") from e
        except a.APIConnectionError as e:
            raise LLMError("Could not reach the Anthropic API.") from e
        if resp.stop_reason == "refusal":
            raise LLMError("The model declined this request.")
        if resp.stop_reason == "max_tokens" or resp.parsed_output is None:
            raise LLMError("The model response was cut off or did not match the schema.")
        return resp.parsed_output


class OpenAICompatProvider:
    name = "openai"

    def __init__(self, model: str | None = None, base_url: str | None = None):
        try:
            import openai
        except ImportError as e:  # pragma: no cover
            raise LLMError("Install the extra: pip install 'resume-tailor[openai]'") from e
        self.client = openai.OpenAI(base_url=base_url or os.environ.get("OPENAI_BASE_URL"),
                                    api_key=os.environ.get("OPENAI_API_KEY", "not-needed"))
        self.model = model or os.environ.get("RESUME_TAILOR_MODEL", "gpt-4o-mini")

    def structured(self, system: str, user: str, schema: type[T]) -> T:
        resp = self.client.chat.completions.parse(
            model=self.model,
            messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
            response_format=schema,
        )
        out = resp.choices[0].message.parsed
        if out is None:
            raise LLMError("Model did not return output matching the schema.")
        return out


def get_provider(name: str, model: str | None = None, base_url: str | None = None) -> Provider:
    if name == "claude":
        return ClaudeProvider(model)
    if name == "openai":
        return OpenAICompatProvider(model, base_url)
    raise LLMError(f"unknown provider {name!r}")
