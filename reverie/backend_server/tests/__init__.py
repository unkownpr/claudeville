"""Test package guard: nothing under tests may reach the real network."""

from persona.prompt_template import llm_openai


class NetworkInTests(BaseException):
    """Not an Exception on purpose: llm_openai.chat() turns every Exception into a
    'transport' reply, which would let a test that strays onto the network pass."""


def _no_network(*args, **kwargs):
    raise NetworkInTests("network in tests")


llm_openai._http = _no_network
