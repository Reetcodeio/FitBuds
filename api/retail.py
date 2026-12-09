"""Equivalent retail identifiers without conflating an EAN-8 with a UPC-E."""
import re

def retail_codes(code, symbology=""):
    keys = [code]
    if re.sub(r"[^a-z]", "", symbology.lower()) in ("upce", "orggsupce") and len(code) == 8 and code[0] in "01":
        ns, a, b, c, d, e, last, check = code
        if last in "012":
            expanded = ns + a + b + last + "0000" + c + d + e + check
        elif last == "3":
            expanded = ns + a + b + c + "00000" + d + e + check
        elif last == "4":
            expanded = ns + a + b + c + d + "00000" + e + check
        else:
            expanded = ns + a + b + c + d + e + "0000" + last + check
        keys = [expanded, code]
    canonical = keys[0]
    if len(canonical) in (12, 13, 14):
        padded = canonical.zfill(14)
        keys.extend([padded] + ([padded[1:]] if padded.startswith("0") else []) +
                    ([padded[2:]] if padded.startswith("00") else []))
    return list(dict.fromkeys(keys))


def valid_gtin(value):
    if not re.fullmatch(r"(?:[0-9]{8}|[0-9]{12,14})", value):
        return False
    return sum(int(v) * (1 if i % 2 == 0 else 3) for i, v in enumerate(reversed(value))) % 10 == 0


# Seven-module digit patterns and the first-digit parity from the EAN retail standard.
_LEFT = "0001101 0011001 0010011 0111101 0100011 0110001 0101111 0111011 0110111 0001011".split()
_RIGHT = [pattern.translate(str.maketrans("01", "10")) for pattern in _LEFT]
_EVEN = [pattern[::-1] for pattern in _RIGHT]
_PARITY = "LLLLLL LLGLGG LLGGLG LLGGGL LGLLGG LGGLLG LGGGLL LGLGLG LGLGGL LGGLGL".split()


def _decode_ean(bits, count):
    middle = 3 + count * 7
    if bits[:3] != "101" or bits[middle:middle + 5] != "01010" or bits[-3:] != "101":
        return None
    left, right, parity = [], [], []
    for i in range(count):
        index = 3 + 7 * i
        a = bits[index:index + 7]
        index = middle + 5 + 7 * i
        b = bits[index:index + 7]
        if b not in _RIGHT or (a not in _LEFT and (count == 4 or a not in _EVEN)):
            return None
        left.append(str((_LEFT if a in _LEFT else _EVEN).index(a)))
        parity.append("L" if a in _LEFT else "G")
        right.append(str(_RIGHT.index(b)))
    prefix = ""
    if count == 6:
        parity = "".join(parity)
        if parity not in _PARITY:
            return None
        prefix = str(_PARITY.index(parity))
    digits = prefix + "".join(left + right)
    return digits if valid_gtin(digits) else None


def fallback_ean(image):
    """Read a clear EAN/UPC strip even when the optional platform decoder is unavailable."""
    from itertools import groupby
    from PIL import Image

    gray = image.convert("L")
    found = {}
    for view in (gray, gray.transpose(Image.Transpose.ROTATE_90)):
        for n in (4, 6, 8, 10, 12):
            y = min(view.height - 1, view.height * n // 16)
            row = view.crop((0, y, view.width, y + 1)).tobytes()
            if max(row) - min(row) < 48:
                continue
            mid = (min(row) + max(row)) / 2
            runs = [(dark, sum(1 for _ in run)) for dark, run in groupby(x < mid for x in row)]
            for i, (dark, first) in enumerate(runs):
                if not dark:
                    continue
                for count, span, width in ((6, 59, 95), (4, 43, 67)):
                    sample = runs[i:i + span]
                    if len(sample) != span:
                        continue
                    module = sum(length for _, length in sample) / width
                    if module < 1 or abs(first / module - 1) > .55:
                        continue
                    units = [round(length / module) for _, length in sample]
                    if sum(units) != width or min(units) < 1 or max(units) > 4:
                        continue
                    bits = "".join(("1" if dark else "0") * length for (dark, _), length in zip(sample, units, strict=True))
                    digits = _decode_ean(bits, count) or _decode_ean(bits[::-1], count)
                    if digits:
                        found[digits] = "EAN-13" if count == 6 else "EAN-8"
    return list(found.items())
