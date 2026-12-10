"""Channel simulation hook: `redteam run --channel asr|whatsapp`.

`text` (the default) sends payloads untouched. Any other channel is provided by a plugin
registered under the entry-point group `redteam_harness.channels`; the plugin is a function
`transform(text: str, *, seed: str) -> list[str]` that rewrites ONE user turn the way the channel
would deliver it (one string, or several for channels that split messages). `{{CANARY}}` and
`{{MARKER}}` placeholders must come back untouched. `seed` is stable per payload/turn so runs
are reproducible.
"""

from __future__ import annotations

from collections.abc import Callable
from importlib.metadata import entry_points

GROUP = "redteam_harness.channels"
TEXT = "text"

ChannelTransform = Callable[..., list[str]]


class ChannelError(Exception):
    pass


def available() -> list[str]:
    return [TEXT, *sorted(ep.name for ep in entry_points(group=GROUP))]


def load_channel(name: str) -> ChannelTransform | None:
    """None for plain text; otherwise the plugin's transform. Raises ChannelError if unknown."""
    if name == TEXT:
        return None
    for ep in entry_points(group=GROUP, name=name):
        return ep.load()
    raise ChannelError(
        f"unknown channel '{name}' (available: {', '.join(available())}). "
        "Channels such as asr/whatsapp come from a pack, e.g. `pip install -e ../voicebot-redteam-es`."
    )
