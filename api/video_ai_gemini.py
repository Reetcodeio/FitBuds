"""Google Gemini as a cooking-video AI. The server never loads it: see video_ai.available().

This is the class that was in cooking.py, moved. It still takes one clip per cook. It has no
ceiling(), so cook_guard refuses it even if the server were to load it. The way it names and
deletes its copies follows Google's documentation and has not been run against Google.
"""

import json
import time
from uuid import uuid4

import httpx
from fastapi import HTTPException

from .video_ai import Answer


def google_schema(node):
    """Google writes JSON Schema types in capitals and an optional value as "nullable"."""
    if isinstance(node, list):
        return [google_schema(x) for x in node]
    if not isinstance(node, dict):
        return node
    out = {k: google_schema(v) for k, v in node.items()}
    kind = node.get("type")
    if isinstance(kind, list):
        kind = next(t for t in kind if t != "null")
        out["nullable"] = True
        if "enum" in out:
            out["enum"] = [x for x in out["enum"] if x is not None]
    if isinstance(kind, str):
        out["type"] = kind.upper()
    return out


class GeminiProvider:
    base = "https://generativelanguage.googleapis.com"
    max_clips = 1
    paid, expires, demo = True, 48 * 3600, False
    # A draft. Google's terms have to be read again on the day this provider is chosen.
    notice = {
        "version": "gemini-1",
        "company": "Google (Gemini)",
        "kept": "fitbuds deletes each clip from Google as soon as the list is ready. Google can keep the "
        "request and its answer for up to 55 days to check for abuse.",
    }

    def __init__(self, key, model, client=None):
        self.key, self.model = key, model
        self.name = "gemini"
        self.owned = client is None
        self.http = client or httpx.Client(timeout=httpx.Timeout(300, connect=20))

    def close(self):
        if self.owned:
            self.http.close()

    def analyze(self, clips, prompt, schema, sending):
        (video, mime, size), = clips
        head = {"x-goog-api-key": self.key}
        # Google lets the sender choose the name, so the copy can be deleted even if the
        # connection drops before Google says the upload arrived.
        name = "files/cook-" + uuid4().hex
        sending(name)
        start = self.http.post(
            f"{self.base}/upload/v1beta/files",
            headers={
                **head,
                "X-Goog-Upload-Protocol": "resumable",
                "X-Goog-Upload-Command": "start",
                "X-Goog-Upload-Header-Content-Length": str(size),
                "X-Goog-Upload-Header-Content-Type": mime,
                "Content-Type": "application/json",
            },
            json={"file": {"name": name, "display_name": "cook"}},
        )
        start.raise_for_status()
        url = start.headers["x-goog-upload-url"]
        up = self.http.post(
            url,
            headers={
                "Content-Length": str(size),
                "X-Goog-Upload-Offset": "0",
                "X-Goog-Upload-Command": "upload, finalize",
            },
            content=video,
        )
        up.raise_for_status()
        file = up.json()["file"]
        deadline = time.monotonic() + 300
        while file.get("state") == "PROCESSING":
            if time.monotonic() > deadline:
                raise HTTPException(
                    504, "The video took too long to process. Try a shorter clip."
                )
            time.sleep(2)
            r = self.http.get(f"{self.base}/v1beta/{file['name']}", headers=head)
            r.raise_for_status()
            file = r.json()
        if file.get("state") == "FAILED":
            raise HTTPException(422, "The AI could not read this video. Try MP4 or MOV.")
        r = self.http.post(
            f"{self.base}/v1beta/models/{self.model}:generateContent",
            headers=head,
            json={
                "contents": [
                    {
                        "role": "user",
                        "parts": [
                            {"file_data": {"mime_type": mime, "file_uri": file["uri"]}},
                            {"text": prompt},
                        ],
                    }
                ],
                "generationConfig": {
                    "temperature": 0.1,
                    "responseMimeType": "application/json",
                    "responseSchema": google_schema(schema),
                },
            },
        )
        r.raise_for_status()
        parts = r.json()["candidates"][0]["content"]["parts"]
        return Answer(json.loads("".join(p.get("text", "") for p in parts)))

    def delete(self, name):
        r = self.http.delete(f"{self.base}/v1beta/{name}", headers={"x-goog-api-key": self.key})
        # Google also answers 403 for a file that isn't there. That could hide a wrong key, so
        # it does not count: the copy stays on the list until Google's own 48 hours are over.
        return r.status_code in (200, 404)
