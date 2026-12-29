"""Cliente assíncrono do Skynet, sem dependência do SDK OpenAI."""
import os
import asyncio
from typing import Literal
from urllib.parse import urlsplit

import httpx
from pydantic import BaseModel, ConfigDict, Field, SecretStr, ValidationError, field_validator


class PlannerError(RuntimeError):
    """Erro público sem corpo HTTP, chave ou mensagens internas do fornecedor."""


class SkynetSettings(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    api_url: str = "https://skynet.av.it.pt/api/chat/completions"
    api_key: SecretStr
    model: str = Field(default="qwen4-35b-a3b", min_length=1)
    timeout_seconds: float = Field(default=180, gt=0, le=600)

    http_attempts: int = Field(default=3, ge=1, le=5)
    retry_delay_seconds: float = Field(default=0.5, ge=0, le=10)

    @field_validator("api_url")
    @classmethod
    def validate_url(cls, value: str) -> str:
        parts = urlsplit(value)
        if (parts.scheme != "https" or not parts.hostname or parts.username
                or parts.password or parts.query or parts.fragment):
            raise ValueError("Expected an HTTPS endpoint without credentials.")
        return value

    @field_validator("api_key")
    @classmethod
    def validate_key(cls, value: SecretStr) -> SecretStr:
        if not value.get_secret_value().strip():
            raise ValueError("API key cannot be empty.")
        return value

    @classmethod
    def from_env(cls) -> "SkynetSettings":
        try:
            return cls(
                api_url=os.getenv("SKYNET_API_URL", cls.model_fields["api_url"].default),
                api_key=os.environ["SKYNET_API_KEY"],
                model=os.getenv("PLANNER_MODEL", cls.model_fields["model"].default),
                http_attempts=os.getenv("SKYNET_HTTP_ATTEMPTS", "3"),
                timeout_seconds=os.getenv("SKYNET_TIMEOUT_SECONDS", "180"),
            )
        except (KeyError, ValueError):
            raise PlannerError("Missing or invalid Skynet environment configuration.") from None


class FunctionCall(BaseModel):
    name: str = Field(min_length=1)
    arguments: str


class ToolCall(BaseModel):
    id: str = Field(min_length=1)
    type: Literal["function"]
    function: FunctionCall


class AssistantMessage(BaseModel):
    role: Literal["assistant"]
    content: str | None = None
    tool_calls: list[ToolCall] | None = None


class Choice(BaseModel):
    finish_reason: str
    message: AssistantMessage


class Completion(BaseModel):
    choices: list[Choice] = Field(min_length=1, max_length=1)


class SkynetClient:
    def __init__(self, settings: SkynetSettings, *, transport: httpx.AsyncBaseTransport | None = None):
        self._settings = settings
        self._transport = transport

    async def complete(self, messages: list[dict], tools: list[dict], *,
                       response_format: dict | None = None) -> AssistantMessage:
        """response_format (e.g. a json_schema) makes the server constrain the output to valid JSON.
        Skynet (llama.cpp) refuses it together with tools, so a request has one or the other."""
        if response_format is not None and tools:
            raise ValueError("response_format cannot be combined with tools.")
        payload = {"model": self._settings.model, "messages": messages, "stream": False}
        if tools:
            payload.update(tools=tools, tool_choice="auto")
        if response_format is not None:
            payload["response_format"] = response_format
        async with httpx.AsyncClient(
            verify=True, follow_redirects=False, transport=self._transport,
            timeout=httpx.Timeout(self._settings.timeout_seconds, connect=15),
        ) as client:
            for attempt in range(self._settings.http_attempts):
                try:
                    response = await client.post(self._settings.api_url, json=payload, headers={
                        "Authorization": f"Bearer {self._settings.api_key.get_secret_value()}",
                    })
                except httpx.RequestError as error:
                    if attempt + 1 == self._settings.http_attempts:
                        message = "Skynet request timed out." if isinstance(error, httpx.TimeoutException) else "Could not connect to Skynet."
                        raise PlannerError(message) from None
                else:
                    if response.status_code not in (429, 500, 502, 503, 504) or attempt + 1 == self._settings.http_attempts:
                        break
                await asyncio.sleep(self._settings.retry_delay_seconds * 2**attempt)
        if response.status_code in (401, 403):
            raise PlannerError("Skynet authentication or model access denied.")
        if not 200 <= response.status_code < 300:
            raise PlannerError(f"Skynet request failed (HTTP {response.status_code}).")
        try:
            choice = Completion.model_validate(response.json()).choices[0]
        except (ValueError, ValidationError):
            raise PlannerError("Unexpected Skynet response format.") from None
        if choice.finish_reason not in ("stop", "tool_calls"):
            raise PlannerError("Skynet response was incomplete or interrupted.")
        message = choice.message
        if bool(message.tool_calls) != (choice.finish_reason == "tool_calls"):
            raise PlannerError("Inconsistent Skynet tool-call response.")
        if not message.tool_calls and not (message.content or "").strip():
            raise PlannerError("Skynet returned an empty answer.")
        return message
