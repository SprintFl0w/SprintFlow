"""LLM provider clients for the Sprinty agent.

Two wire protocols are supported through one normalized interface:

- **OpenAI-compatible** ``POST {base}/chat/completions`` — OpenAI itself plus
  every compatible server (Groq, DeepSeek, Together, vLLM, LM Studio, Ollama's
  OpenAI shim, …).
- **Anthropic** ``POST {base}/v1/messages`` — Claude models.

The loop in ``agent.py`` speaks a small neutral dialect:

    LLMMessage  = {"role": "user"|"assistant"|"system"|"tool", "content": str,
                   "tool_calls": [LLMToolCall] | None, "tool_call_id": str|None}
    LLMToolCall = {"id": str, "name": str, "arguments": dict}

Providers translate to/from their native shapes here so the agent loop stays
protocol-agnostic. Only ``httpx`` is used (already a project dependency) —
no new SDKs.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from typing import Any

import httpx

from app.domain.bots.agent.config import AgentConfig

logger = logging.getLogger(__name__)

#: Any 4xx/5xx from a provider endpoint is an LLMError (body clipped into it).
_HTTP_ERROR_STATUS_MIN = 400


#: ``httpx.Timeout`` honoring ``SPRINTY_LLM_TIMEOUT_S`` — ``0`` (the default)
#: means **no timeout at all**: local vLLM endpoints with big prompts, long
#: generations and queue backlogs are allowed to take as long as they need.
def request_timeout(config: AgentConfig) -> httpx.Timeout:
    """HTTP timeout for one LLM request (None = unlimited)."""
    if config.llm_timeout_s > 0:
        return httpx.Timeout(config.llm_timeout_s)
    return httpx.Timeout(None)


@dataclass(slots=True)
class LLMToolCall:
    """One tool invocation requested by the model."""

    id: str
    name: str
    arguments: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class LLMResponse:
    """Normalized provider response."""

    content: str = ""
    tool_calls: list[LLMToolCall] = field(default_factory=list)

    @property
    def wants_tools(self) -> bool:
        return bool(self.tool_calls)


class LLMError(RuntimeError):
    """Raised when the provider call fails or returns an unusable body."""


class BaseLLMClient:
    """Shared behaviour: POST JSON, raise descriptive errors."""

    def __init__(self, config: AgentConfig) -> None:
        self.config = config

    async def complete(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
    ) -> LLMResponse:
        raise NotImplementedError

    async def _post_json(self, url: str, headers: dict[str, str], payload: dict[str, Any]) -> dict[str, Any]:
        try:
            async with httpx.AsyncClient(timeout=request_timeout(self.config)) as client:
                response = await client.post(url, headers=headers, json=payload)
        except httpx.HTTPError as exc:
            msg = f"LLM request failed: {exc}"
            raise LLMError(msg) from exc

        if response.status_code >= _HTTP_ERROR_STATUS_MIN:
            body = response.text[:500]
            msg = f"LLM provider returned {response.status_code}: {body}"
            raise LLMError(msg)
        try:
            data: dict[str, Any] = response.json()
        except ValueError as exc:
            msg = "LLM provider returned non-JSON body"
            raise LLMError(msg) from exc
        return data

    @staticmethod
    def _parse_arguments(raw: Any) -> dict[str, Any]:
        """Model tool arguments arrive as JSON strings (OpenAI) or dicts."""
        if raw is None or raw == "":
            return {}
        if isinstance(raw, dict):
            return raw
        if isinstance(raw, str):
            try:
                parsed = json.loads(raw)
            except ValueError:
                return {"_raw": raw}
            return parsed if isinstance(parsed, dict) else {"_raw": parsed}
        return {"_raw": str(raw)}


class OpenAICompatibleClient(BaseLLMClient):
    """Chat Completions protocol (OpenAI + compatible servers)."""

    async def complete(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
    ) -> LLMResponse:
        payload: dict[str, Any] = {
            "model": self.config.model,
            "messages": [self._serialize(m) for m in messages],
            "temperature": self.config.temperature,
        }
        # 10× output budget (default 40960). Omitted entirely when the knob
        # is 0 so OpenAI-compatible servers apply their own default — some
        # strict servers 400 when prompt + max_tokens overflow the context.
        if self.config.max_output_tokens > 0:
            payload["max_tokens"] = self.config.max_output_tokens
        if tools:
            payload["tools"] = [
                {
                    "type": "function",
                    "function": {
                        "name": tool["name"],
                        "description": tool["description"],
                        "parameters": tool["input_schema"],
                    },
                }
                for tool in tools
            ]
            payload["tool_choice"] = "auto"

        data = await self._post_json(
            f"{self.config.base_url}/chat/completions",
            headers={
                "Authorization": f"Bearer {self.config.api_key}",
                "Content-Type": "application/json",
            },
            payload=payload,
        )

        try:
            choice = data["choices"][0]
            message = choice["message"]
        except (KeyError, IndexError, TypeError) as exc:
            msg = f"Unexpected OpenAI response shape: {str(data)[:300]}"
            raise LLMError(msg) from exc

        tool_calls = [
            LLMToolCall(
                id=str(call.get("id") or f"call_{index}"),
                name=str(call.get("function", {}).get("name") or ""),
                arguments=self._parse_arguments(call.get("function", {}).get("arguments")),
            )
            for index, call in enumerate(message.get("tool_calls") or [])
        ]
        return LLMResponse(content=message.get("content") or "", tool_calls=tool_calls)

    @staticmethod
    def _serialize(message: dict[str, Any]) -> dict[str, Any]:
        role = message["role"]
        if role == "tool":
            return {
                "role": "tool",
                "tool_call_id": message.get("tool_call_id"),
                "content": message.get("content") or "",
            }
        out: dict[str, Any] = {"role": role, "content": message.get("content") or ""}
        if message.get("tool_calls"):
            out["tool_calls"] = [
                {
                    "id": call.id,
                    "type": "function",
                    "function": {
                        "name": call.name,
                        "arguments": json.dumps(call.arguments),
                    },
                }
                for call in message["tool_calls"]
            ]
        return out


class AnthropicClient(BaseLLMClient):
    """Anthropic Messages API (Claude)."""

    async def complete(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
    ) -> LLMResponse:
        system_text, turns = self._serialize_messages(messages)
        payload: dict[str, Any] = {
            "model": self.config.model,
            # 10× bump (2026-10): was a hardcoded 4096. Anthropic requires an
            # explicit cap — fall back to 40960 when the knob is 0.
            "max_tokens": self.config.max_output_tokens or 40960,
            "temperature": self.config.temperature,
            "messages": turns,
        }
        if system_text:
            payload["system"] = system_text
        if tools:
            payload["tools"] = [
                {
                    "name": tool["name"],
                    "description": tool["description"],
                    "input_schema": tool["input_schema"],
                }
                for tool in tools
            ]

        data = await self._post_json(
            f"{self.config.base_url}/v1/messages",
            headers={
                "x-api-key": self.config.api_key,
                "anthropic-version": "2023-06-01",
                "Content-Type": "application/json",
            },
            payload=payload,
        )

        content_text = ""
        tool_calls: list[LLMToolCall] = []
        for index, block in enumerate(data.get("content") or []):
            block_type = block.get("type")
            if block_type == "text":
                content_text += block.get("text") or ""
            elif block_type == "tool_use":
                tool_calls.append(
                    LLMToolCall(
                        id=str(block.get("id") or f"toolu_{index}"),
                        name=str(block.get("name") or ""),
                        arguments=self._parse_arguments(block.get("input")),
                    )
                )
        return LLMResponse(content=content_text, tool_calls=tool_calls)

    @staticmethod
    def _serialize_messages(
        messages: list[dict[str, Any]],
    ) -> tuple[str, list[dict[str, Any]]]:
        """Split system messages out; fold tool results into user turns."""
        system_text = ""
        turns: list[dict[str, Any]] = []
        for message in messages:
            role = message["role"]
            if role == "system":
                system_text = (system_text + "\n\n" + (message.get("content") or "")).strip()
                continue
            if role == "tool":
                turns.append(
                    {
                        "role": "user",
                        "content": [
                            {
                                "type": "tool_result",
                                "tool_use_id": message.get("tool_call_id"),
                                "content": message.get("content") or "",
                            }
                        ],
                    }
                )
                continue
            if role == "assistant" and message.get("tool_calls"):
                blocks: list[dict[str, Any]] = []
                if message.get("content"):
                    blocks.append({"type": "text", "text": message["content"]})
                blocks.extend(
                    {
                        "type": "tool_use",
                        "id": call.id,
                        "name": call.name,
                        "input": call.arguments,
                    }
                    for call in message["tool_calls"]
                )
                turns.append({"role": "assistant", "content": blocks})
                continue
            turns.append({"role": role, "content": message.get("content") or ""})
        return system_text, turns


def build_llm_client(config: AgentConfig) -> BaseLLMClient | None:
    """Client for the configured provider, or ``None`` when unconfigured."""
    if not config.llm_configured:
        return None
    if config.provider == "anthropic":
        return AnthropicClient(config)
    return OpenAICompatibleClient(config)
