"""Model providers.

``claude-code`` runs the Claude Code CLI headless (``claude -p``), so a Claude Pro/Max
subscription covers it and no API key is needed.
``claude`` uses the Anthropic API through the SDK with structured outputs.
``auto`` (default) picks ``claude`` when an API key is set, otherwise ``claude-code``.
``openai`` talks to any OpenAI-compatible endpoint (OpenAI, Ollama, vLLM, LM Studio)
and needs ``pip install resume-tailor[openai]``.
"""

from __future__ import annotations

import json
import re
import os
import shutil
import subprocess
import tempfile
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
            raise LLMError("Anthropic credentials not found. Run `ant auth login` or set ANTHROPIC_API_KEY, "
                           "use --provider claude-code to go through your Claude subscription, "
                           "or use --offline.") from e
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


class ClaudeCodeProvider:
    """Runs each request through `claude -p` with --json-schema.

    Uses whatever Claude Code is logged in with (a Claude subscription or an API key).
    Each call runs in an empty temporary folder with file, shell and web tools removed,
    so it only ever sees the text we pass in.
    """
    name = "claude-code"
    _NO_TOOLS = "Bash,Edit,Write,Read,Glob,Grep,WebFetch,WebSearch,NotebookEdit,Agent,Task,TodoWrite"

    def __init__(self, model: str | None = None, effort: str | None = None, timeout: int = 900):
        self.bin = shutil.which("claude")
        if not self.bin:
            raise LLMError("Claude Code CLI not found. Install it (https://claude.com/claude-code) and run "
                           "`claude` once to log in, or set ANTHROPIC_API_KEY, or use --offline.")
        self.model = model or os.environ.get("RESUME_TAILOR_MODEL")
        self.effort = effort or os.environ.get("RESUME_TAILOR_EFFORT")
        self.timeout = timeout

    def structured(self, system: str, user: str, schema: type[T]) -> T:
        js = schema.model_json_schema()
        cmd = [self.bin, "-p", "--output-format", "json", "--json-schema", json.dumps(js),
               "--system-prompt", system + "\n\nAnswer only from the text in the user message. Do not use tools.",
               "--disallowedTools", self._NO_TOOLS, "--strict-mcp-config", "--no-session-persistence"]
        if self.model:
            cmd += ["--model", self.model]
        if self.effort:
            cmd += ["--effort", self.effort]
        with tempfile.TemporaryDirectory(prefix="resume-tailor-") as tmp:
            try:
                r = subprocess.run(cmd, input=user, capture_output=True, text=True, cwd=tmp,
                                   timeout=self.timeout)
            except subprocess.TimeoutExpired as e:
                raise LLMError(f"claude -p timed out after {self.timeout}s") from e
        try:
            out = json.loads(r.stdout)
        except json.JSONDecodeError as e:
            msg = (r.stderr or r.stdout).strip()[-500:]
            raise LLMError(f"claude -p failed (exit {r.returncode}): {msg}") from e
        if isinstance(out, list):                      # some versions print an event list
            out = next((x for x in reversed(out) if isinstance(x, dict) and x.get("type") == "result"), {})
        if out.get("is_error"):
            raise LLMError(f"Claude Code error: {str(out.get('result', ''))[:500]} "
                           "(run `claude` once to check you are logged in)")
        data = out.get("structured_output")
        if data is None:                               # fall back to JSON in the text result
            text = str(out.get("result", ""))
            m = re.search(r"\{.*\}", text, re.S)
            if not m:
                raise LLMError("Claude Code returned no structured output.")
            data = json.loads(m.group(0))
        return schema.model_validate(data)


def has_api_key() -> bool:
    return bool(os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"))


def get_provider(name: str, model: str | None = None, base_url: str | None = None) -> Provider:
    if name == "auto":
        if has_api_key() or not shutil.which("claude"):
            name = "claude"
        else:
            name = "claude-code"
    if name == "claude-code":
        return ClaudeCodeProvider(model)
    if name == "claude":
        return ClaudeProvider(model)
    if name == "openai":
        return OpenAICompatProvider(model, base_url)
    raise LLMError(f"unknown provider {name!r}")
