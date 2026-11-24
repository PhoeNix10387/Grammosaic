"""Opt-in Responses provider for paid literature refinement."""

import asyncio
import os
import time


class StructuredProvider:
    def __init__(self, *, model, api_key, base_url=None, concurrency=2, client=None):
        if not model or not api_key:
            raise ValueError("Explicit refinement model and API key are required")
        self.model = model
        self.slots = asyncio.Semaphore(concurrency)
        if client is None:
            from openai import AsyncOpenAI

            client = AsyncOpenAI(api_key=api_key, base_url=base_url, max_retries=0)
        self.client = client

    @classmethod
    def from_env(cls, **kwargs):
        model = os.environ.get("RESEARCH_LITERATURE_MODEL")
        key = os.environ.get("RESEARCH_LITERATURE_API_KEY")
        if not model or not key:
            raise ValueError(
                "Set RESEARCH_LITERATURE_MODEL and RESEARCH_LITERATURE_API_KEY explicitly"
            )
        return cls(
            model=model,
            api_key=key,
            base_url=os.environ.get("RESEARCH_LITERATURE_BASE_URL"),
            **kwargs,
        )

    async def structured(
        self, *, owner_id, name, messages, schema, thinking="disabled", timeout=300
    ):
        if thinking != "disabled":
            raise ValueError("This provider requires disabled reasoning")
        started = time.monotonic()
        async with self.slots:
            response = await self.client.responses.create(
                model=self.model,
                input=messages,
                timeout=timeout,
                reasoning={"effort": "none"},
                text={
                    "format": {
                        "type": "json_schema",
                        "name": name,
                        "schema": schema,
                        "strict": True,
                    }
                },
            )
        if getattr(response, "status", None) != "completed":
            raise ValueError("Refinement response did not complete")
        usage = response.usage
        details = getattr(usage, "input_tokens_details", None)
        return response.output_text, {
            "model": self.model,
            "response_id": response.id,
            "input_tokens": usage.input_tokens,
            "output_tokens": usage.output_tokens,
            "cache_hit_tokens": getattr(details, "cached_tokens", 0),
            "elapsed_seconds": time.monotonic() - started,
        }

    async def close(self):
        await self.client.close()
