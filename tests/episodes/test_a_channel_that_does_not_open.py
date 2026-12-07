"""A call whose channel to the agent does not open says why; where other calls were under way
as it opened, it says model providers cap how many live sessions run at once, and what plays
fewer."""
from __future__ import annotations

import socket

from evenwhen.episodes.call_interface import AgentReached
from evenwhen.episodes.voice_channel import ChannelLine


def _closed_port() -> int:
    held = socket.socket()
    held.bind(("127.0.0.1", 0))
    port = held.getsockname()[1]
    held.close()
    return port


def test_a_channel_that_does_not_open_alone_says_only_why(monkeypatch):
    monkeypatch.setattr(ChannelLine, "_under_way", 0)
    url = f"ws://127.0.0.1:{_closed_port()}/v1/voice"
    said = ChannelLine(AgentReached(url, {}, None, ())).connect()
    assert isinstance(said, str) and said.startswith(f"the agent's voice channel at {url} ")
    assert "--max-parallelism" not in said
    assert ChannelLine._under_way == 0


def test_a_channel_that_does_not_open_beside_other_calls_names_the_cap_and_what_lowers_it(
        monkeypatch):
    monkeypatch.setattr(ChannelLine, "_under_way", 2)
    url = f"ws://127.0.0.1:{_closed_port()}/v1/voice"
    said = ChannelLine(AgentReached(url, {}, None, ())).connect()
    assert isinstance(said, str) and said.endswith(
        ". 2 other calls were under way: model providers cap how many live sessions run at once, "
        "and a lower --max-parallelism plays fewer calls at once")
    assert ChannelLine._under_way == 2
