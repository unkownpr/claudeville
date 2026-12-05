"""Test package guard: nothing under tests may reach the real network."""

from persona.prompt_template import llm_openai


def _no_network(*args, **kwargs):
    raise AssertionError("network in tests")


llm_openai._http = _no_network
