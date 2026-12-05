"""Shared fake model for tests: patches UnifiedPersonaClient._call_model.

The fake sits BELOW the accounting in _send_prompt, so counters, llm_calls.jsonl
and client.last_error behave as in a real run. The older fakes that patch
_send_prompt itself keep working; they skip the accounting.

    with FakeLLM(['{"continuing": true}']) as llm:
        asyncio.run(client.step(...))
    llm.calls  # [(prompt, kind, schema), ...]

Each reply is a str (answer text), a cs.ModelReply, or fail('timeout') for an
injected model fault. `respond(prompt, kind, schema)` may replace the list.
"""

from __future__ import annotations

import asyncio
from unittest import mock

from persona.prompt_template import claude_structure as cs

DEFAULT_USAGE = {"input_tokens": 10, "output_tokens": 5}


def fail(error: str = "timeout") -> cs.ModelReply:
    """A model fault: error is 'timeout' | 'transport' | 'api' | 'context'."""
    return cs.ModelReply("", None, None, error)


class FakeLLM:
    def __init__(self, replies=None, *, respond=None, delay: float = 0.0,
                 context_tokens: int | None = None):
        """replies: answers in order (running out raises AssertionError).
        respond: function (prompt, kind, schema) -> reply, instead of replies.
        delay: seconds each call takes (to overlap calls).
        context_tokens: what a Claude call would leave in _persona_usage."""
        self.replies = list(replies or [])
        self.respond = respond
        self.delay = delay
        self.context_tokens = context_tokens
        self.calls: list[tuple[str, str, object]] = []
        self.personas: list[str] = []
        self.timeouts: list[float] = []
        self.in_flight = 0
        self.max_in_flight = 0
        self._patch = None

    def install(self) -> "FakeLLM":
        cs.llm_reset()
        fake = self

        async def _call_model(client, prompt, timeout, kind, schema):
            return await fake._answer(client, prompt, timeout, kind, schema)

        self._patch = mock.patch.object(cs.UnifiedPersonaClient, "_call_model", _call_model)
        self._patch.start()
        return self

    def uninstall(self) -> None:
        if self._patch is not None:
            self._patch.stop()
            self._patch = None

    def __enter__(self) -> "FakeLLM":
        return self.install()

    def __exit__(self, *exc) -> None:
        self.uninstall()

    async def _answer(self, client, prompt, timeout, kind, schema) -> cs.ModelReply:
        self.calls.append((prompt, kind, schema))
        self.personas.append(client.persona_name)
        self.timeouts.append(timeout)
        self.in_flight += 1
        self.max_in_flight = max(self.max_in_flight, self.in_flight)
        try:
            if self.delay:
                await asyncio.sleep(self.delay)
            if self.respond is not None:
                item = self.respond(prompt, kind, schema)
            else:
                assert self.replies, f"FakeLLM ran out of replies at call {len(self.calls)}"
                item = self.replies.pop(0)
        finally:
            self.in_flight -= 1
        if isinstance(item, cs.ModelReply):
            reply = item
        else:
            reply = cs.ModelReply(str(item), dict(DEFAULT_USAGE), "stop", None)
        if self.context_tokens is not None and reply.usage:
            cs._persona_usage.setdefault(client.persona_name, {})["context_tokens"] = \
                self.context_tokens
        return reply
