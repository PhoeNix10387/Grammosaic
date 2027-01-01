"""Meet a CLI tool callback at the research loop's ordinary decision boundary."""

import asyncio
import json
from concurrent.futures import Future, InvalidStateError


class NativeTurn:
    """One logged CLI turn, any number of ordered research decisions.

    The connection may live on a different event loop. Only the task's own
    loop may touch its prompt, generation, research state or persistence.
    A callback waits for the *next* projection, after the normal dispatcher
    has recorded the actual outcomes and determined current availability.
    """

    def __init__(self, conversation, invocation=None):
        self.conversation = conversation
        self.invocation = invocation
        self.logged = conversation.client
        self.loop = asyncio.get_running_loop()
        self.turn = None
        self.pending = None
        self.model_call_id = None
        self._wake = None

    def notify_question(self):
        # The message may arrive while the CLI is still accepting turn/start.
        # Latch only for this execution. The durable queue owns the decision.
        wake = self._wake
        if wake is None:
            return False
        try:
            wake.set_result(None)
        except InvalidStateError:
            return not wake.cancelled()
        return True

    async def wait_for_question(self):
        await asyncio.wrap_future(self._wake)

    async def invoke(self, params, receipt, sources):
        request = self._request(params, receipt, sources)
        if asyncio.get_running_loop() is self.loop:
            return await request
        return await asyncio.wrap_future(asyncio.run_coroutine_threadsafe(request, self.loop))

    def new_sources(self, sources):
        new = [item for item in sources if item["id"] not in self.sources]
        self.sources.update(item["id"] for item in new)
        return new

    def _record(self, kind, **data):
        if not self.logged.emit(
            kind,
            {
                "call_id": self.model_call_id,
                "callback_id": self.callback_id,
                **data,
            },
        ):
            raise RuntimeError("Research task no longer owns this callback")

    async def _request(self, params, receipt, sources):
        self.conversation.check_active()
        self.callback_id = params["callId"]
        epoch = receipt.get("codex_compaction_epoch", 0)
        compacted = epoch != self.epoch
        self.epoch = epoch
        self.logged.client.checkpoint_tools(
            {
                "codex_thread_id": receipt["codex_thread_id"],
                "codex_context_compacted": compacted,
            },
            self.tools,
        )
        args = params["arguments"]
        output = [
            {
                "type": "function_call",
                "status": "completed",
                "name": op["name"],
                "arguments": json.dumps(op["arguments"], ensure_ascii=False, separators=(",", ":")),
                "call_id": f"{self.callback_id}_{position}",
            }
            for position, op in enumerate(args["calls"], 1)
        ]
        response = {"status": "completed", "output": output}
        if self.conversation.opening:
            response["request_scope"] = args.get("request_scope")
        if args.get("work_intent"):
            response["work_intent"] = args["work_intent"]
        if web := self.new_sources(sources):
            response["web_calls"] = web
        self._record(
            "native_request",
            input=args,
            codex_thread_id=params["threadId"],
            codex_turn_id=params["turnId"],
            functions=[item["name"] for item in output],
            **({"response": {"web_calls": web}} if web else {}),
        )
        self.calls = [item["call_id"] for item in output]
        self.pending = self.loop.create_future()
        self.inbox.set_result(
            (
                response,
                {
                    "call_id": self.model_call_id,
                    "callback_id": self.callback_id,
                    "codex_context_compacted": compacted,
                },
            )
        )
        if self.invocation is not None:
            self.invocation.native_origin = self.model_call_id, self.callback_id
        try:
            return await self.pending
        finally:
            if self.invocation is not None:
                self.invocation.native_origin = None

    def _feedback(self, messages, tools):
        updates, outputs = [], {}
        for message in messages:
            if message.get("type") == "function_call_output":
                outputs[message["call_id"]] = message["output"]
            else:
                updates.append(message)
        feedback = {
            "results": [outputs[key] for key in self.calls],
            "updates": updates,
            "tools": self.logged.client.project_tools(tools),
        }
        self._record("native_feedback", input=feedback)
        return feedback

    async def advance(self, messages, tools):
        self.conversation.check_active()
        self.inbox = self.loop.create_future()
        self.tools = tools
        if self.turn is None:
            self.sources = set()
            self.epoch = 0
            self._wake = Future()
            self.turn = asyncio.create_task(
                self.logged.respond(
                    **self.conversation.request(messages, tools, None),
                    native=self,
                )
            )
        elif not self.turn.done():
            feedback = self._feedback(messages, tools)
            self.pending.set_result(feedback)
            self.pending = None
        await asyncio.wait({self.inbox, self.turn}, return_when=asyncio.FIRST_COMPLETED)
        if self.turn.done():
            turn, self.turn = self.turn, None
            self._wake = None
            return await turn
        return self.inbox.result()

    async def interrupt(self):
        """Drain the accepted turn before lending, even with a pending callback."""
        if self.turn is None:
            return
        turn, self.turn = self.turn, None
        if self.pending is not None and not self.pending.done():
            self.pending.set_result(None)
        elif not turn.done():
            turn.cancel()
        self.pending = None
        try:
            await turn
        finally:
            self._wake = None
