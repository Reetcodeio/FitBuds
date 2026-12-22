"""Read a spoken or typed diary entry by plain rules: its foods, their grams and the meal.

No AI is used and nothing here hears anything. The words come from the phone's dictation or from
typing, and every answer goes to a person to check before anything is saved.

Only weights become grams: g, kg, oz and lb. Cups, spoons, pieces and bare counts are passed on
as what was said, because their weight depends on the food. The rules do not know food names, so
"mac and cheese" is read as two foods. See docs/voice-log.md.
"""

import re

MEALS = {"breakfast": "breakfast", "lunch": "lunch", "dinner": "dinner", "supper": "dinner",
         "snack": "snacks", "snacks": "snacks"}  # fmt: skip
ENGINE = "rules"
LIMIT_G = 5000

UNITS = {w: n for n, w in enumerate("one two three four five six seven eight nine".split(), 1)}
TEENS = {w: n for n, w in enumerate(
    "ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split(), 10)}  # fmt: skip
TENS = {w: n * 10 for n, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split(), 2)}
SMALL = {**UNITS, **TEENS, **TENS}

# Grams in one of each.
WEIGHTS = {
    **dict.fromkeys(("g", "gm", "gms", "gram", "grams"), 1),
    **dict.fromkeys(("kg", "kgs", "kilo", "kilos", "kilogram", "kilograms"), 1000),
    **dict.fromkeys(("oz", "ounce", "ounces"), 28.349523125),
    **dict.fromkeys(("lb", "lbs", "pound", "pounds"), 453.59237),
}
# Said, but not a weight: the person enters the grams.
MEASURES = (
    "cup cups tbsp tablespoon tablespoons tsp teaspoon teaspoons ml millilitre millilitres milliliter "
    "milliliters litre litres liter liters piece pieces slice slices bowl bowls katori katoris glass "
    "glasses serving servings plate plates can cans stick sticks spoon spoons"
).split()


def _any(words):
    return "(?:" + "|".join(sorted(map(re.escape, words), key=len, reverse=True)) + ")"


WEIGHT = _any(WEIGHTS)
MEASURE = _any(MEASURES)
UNIT = _any([*WEIGHTS, *MEASURES])
NUMBER = r"\d+(?:\.\d+)?"

MEAL = re.compile(rf"\b(?:to|in|into|for|at|as)\s+(?:(?:my|the|today'?s)\s+)?({_any(MEALS)})\b", re.I)
LEAD = re.compile(
    r"^(?:(?:and|then|also|please|okay|ok|"
    r"add|log|put|record|enter|save|track|"
    r"i\s+(?:just\s+)?(?:had|ate|eat|drank|have)|"
    r"i(?:'m|\s+am)\s+(?:having|eating))(?:\s+|$))+",
    re.I,
)
# Ways of ending a listening session that dictation may still have written down.
STOP = re.compile(r"[\s,.]*\b(?:stop listening|i'?m done|i am done|that'?s all|that is all)[\s.!]*$", re.I)
SPLIT = re.compile(r"\s+(?:and|plus|also)\s+|[,;]")
WORD = re.compile(r"[A-Za-z']+|[^A-Za-z']+")


def _number(words):
    """The value of a run of number words. "one fifty" is 150, as people say weights."""
    total = current = 0
    before = None
    for w in words:
        if w in ("and", "a", "an"):
            continue
        if w in SMALL:
            if w not in UNITS and before in UNITS:
                current = current * 100 + SMALL[w]
            else:
                current += SMALL[w]
        elif w == "hundred":
            current = (current or 1) * 100
        elif w == "thousand":
            total, current = total + (current or 1) * 1000, 0
        before = w
    return total + current


def _next(before, word, after):
    """Whether a number that has reached `before` can go on with `word`."""
    if word == "and":
        return before in ("hundred", "thousand") and after in SMALL
    if before is None:
        return word in SMALL or (word in ("a", "an") and after in ("hundred", "thousand"))
    if before in ("a", "an"):
        return word in ("hundred", "thousand")
    if before in UNITS:
        return word in TENS or word in TEENS or word in ("hundred", "thousand")
    if before in TENS:
        return word in UNITS or word == "thousand"
    if before in TEENS:
        return word in ("hundred", "thousand")
    return word in SMALL  # after "hundred", "thousand" or "and"


def _numbers(text):
    """Numbers written as words: (where the number starts, where it ends, its value)."""
    tokens = WORD.findall(text)
    words = [n for n, t in enumerate(tokens) if re.match(r"[A-Za-z']", t)]
    at = [0]
    for t in tokens:
        at.append(at[-1] + len(t))
    i = 0
    while i < len(words):
        j, before = i, None
        while j < len(words):
            word = tokens[words[j]].lower()
            after = tokens[words[j + 1]].lower() if j + 1 < len(words) else ""
            # Only a space may sit inside a number: a comma ends it.
            if j > i and not tokens[words[j] - 1].isspace():
                break
            if not _next(before, word, after):
                break
            before, j = word, j + 1
        if j > i:
            run = [tokens[n].lower() for n in words[i:j]]
            yield at[words[i]], at[words[j - 1] + 1], _number(run)
            i = j
        else:
            i += 1


def digits(text, anywhere=False):
    """Number words as digits. Unless `anywhere`, only where a unit follows, so that
    "five spice powder" keeps its name."""
    for start, end, value in reversed(list(_numbers(text))):
        if anywhere or re.match(rf"\s*(?:and\s+a\s+half\s+)?{UNIT}\b", text[end:], re.I):
            text = text[:start] + str(value) + text[end:]
    return text


def _halves(text):
    text = re.sub(rf"({NUMBER})\s+and\s+a\s+half\b", lambda m: f"{float(m[1]) + 0.5:g}", text, flags=re.I)
    text = re.sub(rf"\bhalf\s+(?:(?:a|an)\s+)?(?={UNIT}\b)", "0.5 ", text, flags=re.I)
    text = re.sub(rf"\b(?:a|an|one)\s+quarter\s+(?:(?:of\s+)?(?:a|an)\s+)?(?={UNIT}\b)", "0.25 ", text, flags=re.I)
    return re.sub(rf"\b(?:a|an)\s+(?={UNIT}\b)", "1 ", text, flags=re.I)


def _name(text):
    text = re.sub(r"^[\s.,:;-]+|[\s.,:;!?-]+$", "", " ".join(text.split()))
    text = LEAD.sub("", text)
    return re.sub(r"^(?:(?:of|some|a|an|the)\s+)+", "", text, flags=re.I).strip()


def _count(part):
    """A bare count at the start, as in "2 eggs" or "two eggs": (the count, the rest)."""
    written = re.match(rf"({NUMBER})\s+(?=\D)", part)
    if written:
        return float(written[1]), part[written.end() :]
    first = next(_numbers(part), None)
    if first and first[0] == 0 and part[first[1] :].strip():
        return float(first[2]), part[first[1] :]
    return None


def _item(part):
    grams = said = None
    part = _name(part)
    weight = re.search(rf"({NUMBER})\s*({WEIGHT})\b\.?", part, re.I)
    measure = None if weight else re.search(rf"({NUMBER})\s*({MEASURE})\b", part, re.I)
    if weight:
        grams = round(float(weight[1]) * WEIGHTS[weight[2].lower()], 1)
        if grams > LIMIT_G:  # More than one entry can hold. The person is told what was heard.
            grams, said = None, f"{float(weight[1]):g} {weight[2].lower()}"
        part = part[: weight.start()] + " " + part[weight.end() :]
    elif measure:
        said = f"{float(measure[1]):g} {measure[2].lower()}"
        part = part[: measure.start()] + " " + part[measure.end() :]
    elif count := _count(part):
        said, part = f"{count[0]:g}", count[1]
    label = _name(part)[:90]
    if not label:
        return None
    return {"label": label, "grams": grams or None, "said": said}


def amount(words):
    """(grams, said) for words that hold only an amount, such as "one fifty grams". Exactly one of
    them is set. Words with two numbers, such as "100 to 150 grams", are not decided here."""
    said = " ".join(words.replace("\u2019", "'").split())
    text = re.sub(r"(?<=\d),(?=\d{3}\b)", "", said)
    text = re.sub(rf"\b({_any(TENS)})-({_any(UNITS)})\b", r"\1 \2", text, flags=re.I)
    text = _halves(digits(text, anywhere=True))
    found = re.fullmatch(rf"({NUMBER})\s*({WEIGHT})\.?", text.strip(), re.I)
    grams = round(float(found[1]) * WEIGHTS[found[2].lower()], 1) if found else 0
    return (grams, None) if 0 < grams <= LIMIT_G else (None, said)


def read(text):
    """{"meal": a meal or None, "items": [{"label", "grams", "said"}]} from one entry's words."""
    text = re.sub(r"\s*[\r\n]+\s*", ", ", text.replace("\u2019", "'").strip())
    text = " ".join(text.split())
    text = STOP.sub("", text)
    found = {MEALS[m.lower()] for m in MEAL.findall(text)}
    text = MEAL.sub(" ", text)
    text = re.sub(r"(?<=\d),(?=\d{3}\b)", "", text)  # 1,000 g
    text = re.sub(rf"\b({_any(TENS)})-({_any(UNITS)})\b", r"\1 \2", text, flags=re.I)  # twenty-five
    text = _halves(digits(text))
    items = []
    for part in SPLIT.split(text)[:10]:
        item = _item(part)
        if item:
            items.append(item)
    # Two meals in one entry can't both be meant. The person chooses.
    return {"meal": found.pop() if len(found) == 1 else None, "items": items}
