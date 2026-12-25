from abc import ABC, abstractmethod
import inspect
import json
import os
from typing import Callable, get_args, get_origin

from dotenv import load_dotenv
from google import genai
from google.genai import types

from src.retry import call_with_retry

load_dotenv()


def _python_type_to_json(annotation) -> str:
    origin = get_origin(annotation)
    if origin is not None:
        args = [a for a in get_args(annotation) if a is not type(None)]
        if args:
            annotation = args[0]

    return {
        str: "string",
        int: "integer",
        float: "number",
        bool: "boolean",
    }.get(annotation, "string")


def _parse_arg_docs(docstring: str) -> dict[str, str]:
    """Extract parameter descriptions from Google-style Args: docstring blocks."""
    docs: dict[str, str] = {}
    in_args = False
    current_param: str | None = None

    for raw_line in docstring.splitlines():
        stripped = raw_line.strip()
        if stripped == "Args:":
            in_args = True
            continue
        if not in_args:
            continue
        if not stripped:
            current_param = None
            continue
        if ":" in stripped and not raw_line.startswith(" " * 12):
            name, desc = stripped.split(":", 1)
            candidate = name.strip()
            if candidate.isidentifier():
                current_param = candidate
                docs[current_param] = desc.strip()
                continue
        if current_param:
            docs[current_param] = f"{docs[current_param]} {stripped}".strip()
    return docs


def _function_to_openai_tool(func: Callable) -> dict:
    """Convert a Python callable into an OpenAI-compatible tool schema."""
    full_doc = inspect.getdoc(func) or ""
    summary = full_doc.split("Args:")[0].strip() or func.__name__
    arg_docs = _parse_arg_docs(full_doc)

    sig = inspect.signature(func)
    properties: dict[str, dict] = {}
    required: list[str] = []

    for name, param in sig.parameters.items():
        properties[name] = {
            "type": _python_type_to_json(param.annotation),
            "description": arg_docs.get(name, f"Parameter {name}"),
        }
        if param.default is inspect.Parameter.empty:
            required.append(name)

    return {
        "type": "function",
        "function": {
            "name": func.__name__,
            "description": summary,
            "parameters": {
                "type": "object",
                "properties": properties,
                "required": required,
            },
        },
    }


class BaseLLMProvider(ABC):
    """Common interface for all LLM providers."""

    label: str = "unknown"

    @abstractmethod
    def send_message(self, user_message: str) -> str:
        """Send a user turn and return the assistant's final text reply."""

    def seed_history(self, history: list[dict]) -> None:
        """Synchronize plain-text conversation history when switching providers."""


class GeminiProvider(BaseLLMProvider):
    """Google Gemini provider using automatic function calling."""

    def __init__(
        self,
        model: str,
        system_instruction: str,
        tools: list[Callable],
        temperature: float = 0.0,
        api_key: str | None = None,
    ) -> None:
        key = api_key or os.getenv("GEMINI_API_KEY")
        if not key:
            raise ValueError("GEMINI_API_KEY is not set in .env")

        self.label = f"gemini:{model}"
        self._model = model
        self._client = genai.Client(api_key=key)
        self._config = types.GenerateContentConfig(
            system_instruction=system_instruction,
            tools=tools,
            temperature=temperature,
        )
        self._chat = self._client.chats.create(model=self._model, config=self._config)

    def seed_history(self, history: list[dict]) -> None:
        gemini_history = [
            types.Content(
                role="model" if msg["role"] == "assistant" else "user",
                parts=[types.Part.from_text(text=msg["content"])],
            )
            for msg in history
        ]
        self._chat = self._client.chats.create(
            model=self._model,
            config=self._config,
            history=gemini_history,
        )

    def send_message(self, user_message: str) -> str:
        response = call_with_retry(lambda: self._chat.send_message(user_message))
        return response.text or "No text response returned by the model."


class OpenAICompatibleProvider(BaseLLMProvider):
    """Manual agent-loop provider for Ollama, Groq, OpenRouter, DeepSeek, or OpenAI."""

    def __init__(
        self,
        model: str,
        base_url: str,
        api_key: str,
        system_instruction: str,
        tools: list[Callable],
        temperature: float = 0.0,
        max_tool_steps: int = 5,
    ) -> None:
        try:
            from openai import OpenAI
        except ImportError as exc:
            raise ImportError(
                "The 'openai' package is required for openai_compatible providers. "
                "Install it with: pip install openai"
            ) from exc

        self.label = f"openai_compatible:{model}"
        self._model = model
        self._system_instruction = system_instruction
        self._temperature = temperature
        self._max_tool_steps = max_tool_steps
        self._client = OpenAI(api_key=api_key, base_url=base_url)
        self._tool_map = {fn.__name__: fn for fn in tools}
        self._tool_schemas = [_function_to_openai_tool(fn) for fn in tools]
        self._messages: list[dict] = [
            {"role": "system", "content": self._system_instruction}
        ]

    def seed_history(self, history: list[dict]) -> None:
        self._messages = [
            {"role": "system", "content": self._system_instruction},
            *history,
        ]

    def send_message(self, user_message: str) -> str:
        self._messages.append({"role": "user", "content": user_message})

        for _ in range(self._max_tool_steps):
            request_kwargs: dict = {
                "model": self._model,
                "messages": self._messages,
                "temperature": self._temperature,
            }
            if self._tool_schemas:
                request_kwargs["tools"] = self._tool_schemas

            response = call_with_retry(
                lambda: self._client.chat.completions.create(**request_kwargs)
            )
            message = response.choices[0].message

            if not message.tool_calls:
                reply = message.content or "No text response returned by the model."
                self._messages.append({"role": "assistant", "content": reply})
                return reply

            self._messages.append(
                {
                    "role": "assistant",
                    "content": message.content or "",
                    "tool_calls": [
                        {
                            "id": tc.id,
                            "type": "function",
                            "function": {
                                "name": tc.function.name,
                                "arguments": tc.function.arguments or "{}",
                            },
                        }
                        for tc in message.tool_calls
                    ],
                }
            )

            for tc in message.tool_calls:
                fn_name = tc.function.name
                tool_fn = self._tool_map.get(fn_name)
                if tool_fn is None:
                    result = {"error": f"Unknown tool '{fn_name}'."}
                else:
                    try:
                        args = json.loads(tc.function.arguments or "{}")
                        result = tool_fn(**args)
                    except Exception as exc:
                        result = {"error": f"Tool '{fn_name}' failed: {exc}"}

                self._messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": tc.id,
                        "content": json.dumps(result, default=str),
                    }
                )

        fallback_note = (
            "Reached maximum tool execution steps before generating a final answer."
        )
        self._messages.append({"role": "assistant", "content": fallback_note})
        return fallback_note


class FallbackProvider(BaseLLMProvider):
    """Wraps a primary provider and automatically fails over on errors."""

    def __init__(
        self,
        primary: BaseLLMProvider,
        fallback: BaseLLMProvider | None = None,
    ) -> None:
        self._primary = primary
        self._fallback = fallback
        self._history: list[dict] = []
        self._primary_stale = False
        self.active_label = primary.label
        self.label = (
            f"{primary.label} (fallback: {fallback.label})"
            if fallback
            else primary.label
        )

    def seed_history(self, history: list[dict]) -> None:
        self._history = [
            {"role": msg["role"], "content": msg["content"]}
            for msg in history
            if msg.get("role") in ("user", "assistant")
        ]
        if self._history:
            self._primary.seed_history(self._history)
        self._primary_stale = False

    def send_message(self, user_message: str) -> str:
        try:
            if self._primary_stale:
                self._primary.seed_history(self._history)
                self._primary_stale = False

            reply = self._primary.send_message(user_message)
            self.active_label = self._primary.label
        except Exception as exc:
            if self._fallback is None:
                raise

            print(
                f"  [FALLBACK] Primary ({self._primary.label}) failed: {exc}. "
                f"Switching to {self._fallback.label}..."
            )
            self._fallback.seed_history(self._history)
            reply = self._fallback.send_message(user_message)
            self._primary_stale = True
            self.active_label = self._fallback.label

        self._history.append({"role": "user", "content": user_message})
        self._history.append({"role": "assistant", "content": reply})
        return reply


def _build_single_provider(
    provider_name: str,
    model: str,
    base_url: str,
    api_key: str,
    system_instruction: str,
    tools: list[Callable],
    temperature: float,
) -> BaseLLMProvider:
    clean_provider = provider_name.strip().lower()
    if clean_provider == "gemini":
        return GeminiProvider(
            model=model,
            system_instruction=system_instruction,
            tools=tools,
            temperature=temperature,
            api_key=api_key or None,
        )
    if clean_provider == "openai_compatible":
        if not base_url:
            raise ValueError("LLM_BASE_URL is required for openai_compatible provider.")
        return OpenAICompatibleProvider(
            model=model,
            base_url=base_url,
            api_key=api_key or "ollama",
            system_instruction=system_instruction,
            tools=tools,
            temperature=temperature,
        )
    raise ValueError(f"Unsupported LLM provider: '{provider_name}'")


def create_provider(
    system_instruction: str,
    tools: list[Callable],
    temperature: float = 0.0,
) -> FallbackProvider:
    """Factory that reads .env and wires primary + optional fallback provider."""
    primary_name = os.getenv("LLM_PROVIDER", "gemini")
    primary_model = os.getenv("LLM_MODEL", "gemini-3.5-flash-lite")
    primary_base_url = os.getenv("LLM_BASE_URL", "")
    primary_api_key = os.getenv("LLM_API_KEY", "")

    primary = _build_single_provider(
        provider_name=primary_name,
        model=primary_model,
        base_url=primary_base_url,
        api_key=primary_api_key,
        system_instruction=system_instruction,
        tools=tools,
        temperature=temperature,
    )

    fallback: BaseLLMProvider | None = None
    fb_name = os.getenv("FALLBACK_LLM_PROVIDER", "").strip()
    fb_model = os.getenv("FALLBACK_LLM_MODEL", "").strip()
    fb_base_url = os.getenv("FALLBACK_LLM_BASE_URL", "").strip()
    fb_api_key = os.getenv("FALLBACK_LLM_API_KEY", "ollama").strip()

    if fb_name and fb_model:
        try:
            fallback = _build_single_provider(
                provider_name=fb_name,
                model=fb_model,
                base_url=fb_base_url,
                api_key=fb_api_key,
                system_instruction=system_instruction,
                tools=tools,
                temperature=temperature,
            )
        except Exception as exc:
            print(f"  [WARN] Fallback provider disabled ({exc}). Continuing with primary.")

    return FallbackProvider(primary=primary, fallback=fallback)
