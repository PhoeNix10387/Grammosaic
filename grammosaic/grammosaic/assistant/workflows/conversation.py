"""Model exchange for one research loop using locally assembled Responses input."""

from contextlib import asynccontextmanager

from grammosaic.assistant.tasks.session import SessionPrompt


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


@asynccontextmanager
async def open_local_conversation(
    client, invocation, *, frame, history, skills, thinking, saved, check_active
):
    """Open or rebuild a turn from local history. The caller owns the logged client."""
    surface = SessionPrompt(frame, list(history), skills)
    yield ModelExchange(client, invocation.owner, surface, thinking, saved, check_active)
