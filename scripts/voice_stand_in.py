"""The local API with stand-ins for ElevenLabs and Anthropic, for scripts/browser-voice-ai.cjs.

    python -m scripts.voice_stand_in WEB_EXPORT_DIR PORT [HOST]

No AI runs, no key is real and nothing leaves this computer. Every answer is labelled a stand-in.
The second clip fails on purpose, to try sending it again. For a real iPhone, HOST is 0.0.0.0: the local API
has no sign-in, so only on a private, trusted network, and only during the test.
"""

import json
import os
import re
import sys
import time

import httpx
import uvicorn

os.environ |= {"VOICE_AI": "on", "ELEVENLABS_API_KEY": "stand-in", "ANTHROPIC_API_KEY": "stand-in"}

from api import voice_ai  # noqa: E402
from api.db import LOCAL  # noqa: E402
from api.tracker import app  # noqa: E402
from api.voice_entry import read  # noqa: E402

LABEL = "Test stand-in (no AI)"
clips = []


def answer(request):
    if request.method == "DELETE":
        return httpx.Response(200, json={})
    if "elevenlabs" in request.url.host:
        clips.append(1)
        if len(clips) == 2:
            return httpx.Response(503)
        return httpx.Response(200, json={"text": "150 grams of banana to dinner, stop listening"})
    said = json.loads(request.read())["messages"][0]["content"]
    text = re.search(r"<entry>(.*)</entry>", said, re.S)[1]
    foods = dict(re.findall(r"^(\d+)\. (.+)$", said, re.M))
    if "slow" in text:
        time.sleep(1.5)
    items = [
        {
            "food_words": i["label"], "search_name": i["label"], "sure": True,
            "amount_words": (re.search(r"\d+ grams", text) or [""])[0],
            "food_number": next((int(n) for n, name in foods.items() if name.casefold() == i["label"].casefold()), 0),
        }
        for i in read(text)["items"]
    ]  # fmt: skip
    # A food and an amount nobody said, as a real model might add.
    items.append({"food_words": "butter", "search_name": "butter", "amount_words": "10 grams", "food_number": 0, "sure": True})
    body = {"meal": read(text)["meal"] or "", "items": items}
    return httpx.Response(200, json={"content": [{"type": "text", "text": json.dumps(body)}], "stop_reason": "end_turn",
                                     "usage": {"input_tokens": 1, "output_tokens": 1}})  # fmt: skip


if __name__ == "__main__":
    if not LOCAL:
        raise SystemExit("Stand-ins are for local development only.")
    http = httpx.Client(transport=httpx.MockTransport(answer))
    for real in (voice_ai.Scribe, voice_ai.Haiku):
        real.name = LABEL
    hears, reads = voice_ai.Scribe("stand-in", http), voice_ai.Haiku("stand-in", http)
    voice_ai.providers = lambda: (hears, reads)
    for route in app.routes:
        if getattr(route, "name", "") == "diary":
            route.app.directory, route.app.all_directories = sys.argv[1], [sys.argv[1]]
    uvicorn.run(app, host=(sys.argv[3:] or ["127.0.0.1"])[0], port=int(sys.argv[2]), access_log=False)
