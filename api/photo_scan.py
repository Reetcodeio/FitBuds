"""Read real photos locally and map recognizable foods to the existing catalog."""
import io
import logging
import os
import re
import shutil
import subprocess
import sys
import unicodedata
from functools import lru_cache

from PIL import Image
from .food import CAT
from .retail import fallback_ean, valid_gtin

logger = logging.getLogger(__name__)

WATER_NAMES = {"water", "bottled water", "drinking water", "purified water", "mineral water", "spring water", "still water", "sparkling water", "natural mineral water", "tap water", "agua mineral", "eau minerale"}
CONTAINERS = {"water bottle", "drinking glass", "glass bottle", "bottle", "water glass", "plastic bottle", "wine glass", "tumbler", "cup"}
OTHER_DRINKS = {"coconut", "tonic", "flavor", "flavored", "flavoured", "flavour", "sugar", "sweetened", "juice", "soda", "wine", "beer", "vodka", "detergent", "perfume"}
BROWSE_TERMS = {"pasta", "bread", "noodles", "rice", "chicken", "fish", "cheese", "sandwich", "milk", "yogurt", "soup", "beans", "broccoli", "potato", "coffee", "tea", "egg", "salmon", "tuna", "lettuce", "beef", "pork", "spinach", "tofu", "cereal", "juice", "smoothie", "salad", "curry", "turkey", "burrito", "steak", "chocolate", "ginger", "salt", "sugar"}
# Vision often labels a mixed plate with one dish name (a dal-and-rice photo came back as
# "biryani"). Visual labels for these may suggest a search, never a confident catalog match.
MIXED_VISUAL = {"biryani", "pulao", "curry", "stew", "soup", "salad", "sandwich", "burrito"}
ALIASES = {"banana": "banana-fruit", "strawberry": "strawberries", "hamburger": "burger", "cheeseburger": "burger", "doughnut": "donut", "omelet": "omelette", "carrot": "carrot-raw", "grape": "grapes", "pizza pie": "pizza", "french fry": "french-fries", "popcorn": "popcorn-plain"}

def words(text):
    text = unicodedata.normalize("NFKD", text.casefold()).encode("ascii", "ignore").decode()
    return " ".join(re.findall(r"[a-z0-9]+", text))

@lru_cache(maxsize=1)
def food_names():
    names = dict(ALIASES)
    for key, food in CAT.items():
        for text in (food["name"], key.replace("-", " "), *food.get("aliases", [])):
            phrase = words(text)
            if len(phrase) >= 3:
                names.setdefault(phrase, key)
    return sorted(names.items(), key=lambda entry: len(entry[0]), reverse=True)

def has_water_name(lines):
    for text in lines:
        normalized = words(text)
        if set(normalized.split()) & OTHER_DRINKS:
            continue
        if normalized in WATER_NAMES or any(" " + term + " " in " " + normalized + " " for term in WATER_NAMES if " " in term):
            return True
    return False

def read_text(blob, digits=False):
    command = shutil.which("tesseract")
    if not command:
        logger.debug("Tesseract executable unavailable")
        return []
    try:
        args = [command, "stdin", "stdout", "--psm", "6"]
        if digits:
            args += ["-c", "tessedit_char_whitelist=0123456789 "]
        p = subprocess.run(args, input=blob, capture_output=True, timeout=6, check=True)
        return p.stdout.decode("utf8", errors="replace").splitlines()[:18]
    except (OSError, subprocess.SubprocessError) as exc:
        logger.warning("Tesseract OCR failed (%s)", type(exc).__name__)
        return []

def observations(blob):
    if sys.platform == "darwin" and os.getenv("FITBUDS_DISABLE_APPLE_VISION") != "1":
        stage = "loading frameworks"
        try:
            import Vision
            import objc
            from Foundation import NSData
            with objc.autorelease_pool():
                stage = "initializing image requests"
                image = NSData.dataWithBytes_length_(blob, len(blob))
                handler = Vision.VNImageRequestHandler.alloc().initWithData_options_(image, None)
                classifier = Vision.VNClassifyImageRequest.alloc().init()
                text = Vision.VNRecognizeTextRequest.alloc().init()
                stage = "performing image requests"
                ok, error = handler.performRequests_error_([classifier, text], None)
                if ok:
                    stage = "reading results"
                    labels = [(str(r.identifier()), float(r.confidence())) for r in (classifier.results() or [])[:40]]
                    lines = [str(c.string()) for r in (text.results() or [])[:18] for c in r.topCandidates_(1)]
                    return labels, lines, "apple-vision"
                logger.warning("Apple Vision request failed (domain=%s, code=%s)",
                               error.domain() if error is not None else None,
                               error.code() if error is not None else None)
        except (ImportError, AttributeError, RuntimeError, ValueError) as exc:
            logger.warning("Apple Vision failed while %s (%s)", stage, type(exc).__name__)
    lines = read_text(blob)
    return [], lines, "label-ocr" if lines else "unavailable"

def match_photo(labels, lines, engine):
    useful_text = []
    for line in lines:
        if re.match(r"^\s*(ingredients?|contains|nutrition facts|allergens?)\b", line, re.I):
            break
        if len(line) < 90 and not re.search(r"\b(?:mg|kcal|protein|carbohydrate)\b", line, re.I):
            useful_text.append(line)
    visual = [(words(part), score) for label, score in labels if score >= 0.13
              for part in re.split(r"[,;]", label) if words(part)]
    hits = {}
    for text, evidence in [(s, "Package text") for s in useful_text] + [(s, "Photo suggestion") for s, _ in visual]:
        term = " " + words(text) + " "
        for alias, key in food_names():
            if " " + alias + " " in term and key in CAT:
                if evidence == "Photo suggestion" and (alias in MIXED_VISUAL or key in MIXED_VISUAL):
                    break
                hits.setdefault(key, {"id": key, "name": CAT[key]["name"], "evidence": evidence})
                break
    water_text = has_water_name(useful_text) and not any(set(words(t).split()) & OTHER_DRINKS for t in useful_text)
    bottle = any(s in CONTAINERS for s, score in visual if score >= 0.2)
    hints = [words(t) for t in useful_text if words(t) in BROWSE_TERMS]
    hints.extend(s for s, _ in visual if s in BROWSE_TERMS)
    variants = {"rice": ("plain-rice", "brown-rice", "fried-rice"),
                "bread": ("white-bread", "brown-bread"), "tea": ("black-tea", "green-tea")}
    for term in dict.fromkeys(hints):
        # One preparation per ingredient keeps room for other foods on the plate.
        for key in variants.get(term, ())[:1]:
            hits.setdefault(key, {"id": key, "name": CAT[key]["name"], "evidence": "Check the preparation"})
    return {"route": "water" if water_text else "confirm" if hits else "search",
            "matches": list(hits.values())[:3], "group": None, "model_version": engine,
            "water_candidate": water_text or bottle or any(s in WATER_NAMES for s, _ in visual), "search_term": hints[0] if hints else "",
            "search_terms": list(dict.fromkeys(hints))[:6]}

def read_barcodes(blob):
    codes = []
    try:
        import zxingcpp
        with Image.open(io.BytesIO(blob)) as image:
            for result in zxingcpp.read_barcodes(image):
                val = result.text.strip()
                if re.fullmatch(r"[0-9]{8}|[0-9]{12,14}", val):
                    codes.append((val, str(result.format)))
    except (ImportError, OSError):
        pass
    if not codes:
        with Image.open(io.BytesIO(blob)) as image:
            codes = fallback_ean(image)
    if not codes:
        for line in read_text(blob, digits=True):
            val = re.sub(r"[\s-]", "", line)
            if valid_gtin(val):
                codes.append((val, "printed digits"))
    return [{"data": val, "type": kind} for val, kind in dict.fromkeys(codes)]
