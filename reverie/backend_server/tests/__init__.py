"""Test package guard: nothing under tests may reach the real network."""

import os

# Steps wait for every model call (no resident left thinking across steps): the step tests
# see each answer in the step that asked. The thinking path is tested with an explicit wait.
os.environ.setdefault("CLAUDEVILLE_STEP_WAIT", "all")

import kur  # noqa: E402
from persona.prompt_template import llm_openai  # noqa: E402


class NetworkInTests(BaseException):
    """Not an Exception on purpose: llm_openai.chat() turns every Exception into a
    'transport' reply, which would let a test that strays onto the network pass."""


def _no_network(*args, **kwargs):
    raise NetworkInTests("network in tests")


llm_openai._http = _no_network
kur._fetch = lambda: None  # no live rates in tests: the hand table is used
