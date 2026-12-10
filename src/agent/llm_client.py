from __future__ import annotations
import json
from typing import Optional, Type, TypeVar
from pydantic import BaseModel
from openai import OpenAI
from src.config import settings

T = TypeVar("T", bound=BaseModel)


class LLMUnavailableError(RuntimeError):
    """The application has no configured language model provider."""


class LLMClient:
    """Unified OpenAI-compatible LLM client supporting Groq, Gemini, and Ollama endpoints."""

    def __init__(
        self,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        model: Optional[str] = None,
    ) -> None:
        self.api_key = api_key or settings.LLM_API_KEY
        self.base_url = base_url or settings.LLM_BASE_URL
        self.model = model or settings.LLM_MODEL
        if not self.api_key and settings.LLM_PROVIDER.lower() == "ollama":
            self.api_key = "ollama"
        self.client = (
            OpenAI(base_url=self.base_url, api_key=self.api_key, timeout=12.0, max_retries=0)
            if self.api_key and not self.api_key.startswith("REPLACE_WITH")
            else None
        )

    def generate_text(
        self,
        prompt: str,
        system_prompt: Optional[str] = None,
        temperature: float = 0.0,
        json_mode: bool = False,
    ) -> str:
        """Generate response text from LLM."""
        if self.client is None:
            raise LLMUnavailableError("Configure an LLM provider to run this query.")
        messages = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": prompt})

        kwargs = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
        }
        if json_mode:
            kwargs["response_format"] = {"type": "json_object"}

        response = self.client.chat.completions.create(**kwargs)
        return response.choices[0].message.content or ""

    def generate_structured(
        self,
        prompt: str,
        schema: Type[T],
        system_prompt: Optional[str] = None,
    ) -> T:
        """Generate structured response validated against a Pydantic model."""
        schema_json = json.dumps(schema.model_json_schema(), indent=2)
        augmented_system = (
            f"{system_prompt or ''}\n\n"
            "You MUST respond ONLY with valid JSON conforming strictly to the following JSON schema:\n"
            f"{schema_json}\n"
            "Output valid JSON ONLY. Do not wrap in Markdown fences. Do not output conversational preamble."
        )
        raw_text = self.generate_text(
            prompt=prompt,
            system_prompt=augmented_system,
            temperature=0.0,
            json_mode=True,
        )
        cleaned_text = raw_text.strip()
        if cleaned_text.startswith("```json"):
            cleaned_text = cleaned_text[7:]
        if cleaned_text.startswith("```"):
            cleaned_text = cleaned_text[3:]
        if cleaned_text.endswith("```"):
            cleaned_text = cleaned_text[:-3]

        return schema.model_validate_json(cleaned_text.strip())
