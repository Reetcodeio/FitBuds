"""Read one official FoodData Central JSON ZIP without loading the archive into memory."""

import io
import json
import re
import zipfile

ARRAY = re.compile(r'"(?:BrandedFoods|FoundationFoods|SurveyFoods|SRLegacyFoods)"\s*:\s*\[')


def rows(path):
    with zipfile.ZipFile(path) as archive:
        names = [
            x
            for x in archive.namelist()
            if x.lower().endswith(".json") and not x.startswith("__MACOSX/")
        ]
        if len(names) != 1:
            raise ValueError("Use an official single-dataset FoodData Central JSON ZIP.")
        with (
            archive.open(names[0]) as binary,
            io.TextIOWrapper(binary, encoding="utf-8-sig") as f,
        ):
            yield from decode(f)


def decode(f):
    chunk = 65536
    buf = f.read(chunk)
    m = ARRAY.search(buf)
    if not m:
        raise ValueError("Expected a FoodData Central array.")
    buf = buf[m.end() :]
    decoder = json.JSONDecoder()
    first = True
    while True:
        buf = buf.lstrip()
        while not buf:
            part = f.read(chunk)
            if not part:
                raise ValueError("Truncated FoodData Central array.")
            buf = part.lstrip()
        if buf.startswith("]"):
            if (buf[1:] + f.read()).strip() != "}":
                raise ValueError("Unexpected data after food array.")
            return
        if not first:
            if not buf.startswith(","):
                raise ValueError("Invalid food array separator.")
            buf = buf[1:].lstrip()
        while True:
            try:
                obj, end = decoder.raw_decode(buf)
                break
            except ValueError:
                part = f.read(chunk)
                if not part or len(buf) > 16 * 1024 * 1024:
                    raise ValueError("Invalid or truncated USDA food record.") from None
                buf = (buf + part).lstrip()
        if not isinstance(obj, dict):
            raise ValueError("Expected a USDA food record.")
        yield obj
        buf = buf[end:]
        first = False
