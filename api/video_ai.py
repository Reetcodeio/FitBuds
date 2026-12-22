"""What FitBuds needs from any company's video AI, whichever one is chosen.

A provider gets the clips, the instructions and the shape of the answer. It returns the
ingredient timeline. It never supplies calories: those are worked out from USDA data in cooking.py.

Every provider has:
- name, model, max_clips
- paid: whether an analysis can cost money
- demo: True if its answer has nothing to do with the video. The app then says so everywhere
- notice: version, company and kept (how long it keeps a video), shown before anyone agrees to
  upload. A new version asks everyone again.
- expires: seconds after which the company deletes a copy by itself, or None
- analyze(clips, prompt, schema, sending) -> Answer. It calls sending(name) before it starts to
  send each copy, and raises NotStarted if it surely did no work.
- delete(name) -> True only once the company confirms the copy is gone
- ceiling(seconds, clips), if paid: the most one analysis can cost, in US dollars
"""

import json
import os
from typing import NamedTuple

from fastapi import HTTPException

from . import db as store
from .food import ROOT

OFF = "Cooking videos can’t be analyzed yet. You can add the ingredients yourself."


class Clip(NamedTuple):
    file: object  # An open binary file, read in pieces so a long video never fills the memory.
    mime: str
    size: int


class Answer(NamedTuple):
    raw: dict  # The timeline, before anything in it is trusted.
    usd: float | None = None  # What the provider says it billed, if it says.


class NotStarted(Exception):
    """The provider did no work on this video, so nothing is owed for it."""


class SampleProvider:
    """The same made-up dal every time, for demos and tests. It does not look at the video."""

    name, model, max_clips = "sample", "fixed demo list", 6
    paid, expires, demo = False, None, True
    notice = {
        "version": "sample-2",
        "company": "Nobody outside this test server. This is a demo, and no AI looks at your video",
        "kept": "The test server deletes your clips as soon as the demo list is ready.",
    }

    def analyze(self, clips, prompt, schema, sending):
        return Answer(json.loads((ROOT / "data/cook-sample.json").read_text()))


def load(name):
    """A provider by name, for scoring real clips by hand (ml/video_eval.py)."""
    if name == "sample":
        return SampleProvider()
    if name == "gemini":
        from .video_ai_gemini import GeminiProvider

        key = os.getenv("GEMINI_API_KEY")
        if not key:
            raise LookupError("Set GEMINI_API_KEY first.")
        return GeminiProvider(key, os.getenv("GEMINI_MODEL", "gemini-3.8-flash"))
    raise LookupError(f"Unknown video AI: {name}")


def available():
    """True when a video sent to this server would get an answer.

    Only the demo can run, and only on a local test server. One with a database URL has real
    accounts, who must never get a made-up list. No setting turns a paid provider on, and
    that includes GEMINI_API_KEY, which the photo add-on also uses. Before this may change:
    - a provider has been chosen with real, weighed cooking clips;
    - its ceiling() is proven against its real bills, because cook_guard's daily limit is only as
      good as that number. Google's own cap is monthly and stops about 10 minutes late. Hugging
      Face's is a prepaid balance. Neither stops at an amount per day;
    - its key is used for nothing else, or spending elsewhere escapes the limit;
    - delete() is proven against its real service.
    See docs/cook-mode.md.
    """
    return store.LOCAL and os.getenv("VIDEO_AI_PROVIDER", "sample") == "sample"


def demo():
    """True when the only answer this server can give is the made-up one."""
    return available() and for_server().demo


def for_server():
    if not available():
        raise HTTPException(503, OFF)
    return SampleProvider()
