"""Model exchange for one research loop using locally assembled Responses input."""

from contextlib import asynccontextmanager

from grammosaic.assistant.tasks.session import SessionPrompt
from grammosaic.platform.deepseek import DeepSeekResponseError


class ModelExchange:
    hosted = False
    opening = False

    def __init__(self, client, owner, surface, thinking, saved, check_active):
        self.client = client
        self.owner = owner
        self.surface = surface
        self.thinking = thinking
        self.saved = iter(saved) if saved is not None else None
        self.check_active = check_active

    @property
    def replaying(self):
        return self.saved is not None

    async def respond(self, messages, tools, schema):
        if self.replaying:
            return next(self.saved), {"mode": "saved_response"}

        return await self.client.respond(**self.request(messages, tools, schema))

    def request(self, messages, tools, schema):
        return dict(
            owner_id=self.owner, input=messages, tools=tools, schema=schema,
            name="research_opening" if self.opening else "research_step", thinking=self.thinking,
        )


class LocalConversation(ModelExchange):
    recovered_output_limit = False

    def request(self, messages, tools, schema):
        return {
            **super().request(messages, tools, schema),
            "max_output_tokens": 32768 if self.thinking == "high" else 8192,
        }

    async def respond(self, messages, tools, schema):
        try:
            return await super().respond(messages, tools, schema)
        except DeepSeekResponseError as error:
            if error.code != "output_limit" or self.recovered_output_limit:
                raise
            # LoggedClient accounts for each attempt. Reuse the completed reads,
            # leaving the incomplete response out of the chain.
            self.check_active()
            self.recovered_output_limit = True
            return await self.client.respond(**{
                **self.request(messages, tools, schema),
                "thinking": "disabled",
                "max_output_tokens": 8192,
                "input": [
                    *messages,
                    {"role": "developer", "content": (
                        "The previous response exceeded its output allowance. "
                        "Continue from the evidence already available. Give a concise "
                        "answer or request the single missing read needed to answer."
                    )},
                ],
            })


@asynccontextmanager
async def open_local_conversation(
    client, invocation, *, frame, history, skills, thinking, saved, check_active
):
    """Open or rebuild a turn from local history. The caller owns the logged client."""
    surface = SessionPrompt(frame, list(history), skills)
    yield LocalConversation(client, invocation.owner, surface, thinking, saved, check_active)
