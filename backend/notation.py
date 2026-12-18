"""Conservative matching for formulas. A hit is not a proof of equivalence."""

import re
import unicodedata

_SUB = str.maketrans("0123456789ikn+-", "₀₁₂₃₄₅₆₇₈₉ᵢₖₙ₊₋")
_SUP = str.maketrans("0123456789+-", "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻")
_ATOM = r"(?:[A-Za-z0-9₀-₉ᵢₖₙ₊₋⁰¹²³⁴-⁹⁺⁻]+|\([^()，。；？\n]{1,80}\))"
_REL = re.compile(
    rf"({_ATOM})\s*(?:(?:能|可以|能够|应|可|会|不能|不|不可以|无法)?\s*整除|[∣∤])\s*({_ATOM})"
)
_PASSIVE = re.compile(
    rf"({_ATOM})\s*(?:能|可|可以|能够|不能|不|无法)?\s*被\s*({_ATOM})\s*整除"
)


def normalize(text):
    # Fold fullwidth and mathematical Latin, never compatibility-fold a whole formula.
    text = "".join(
        unicodedata.normalize("NFKC", c)
        if "！" <= c <= "～" or 0x1D400 <= ord(c) <= 0x1D6A3
        else c
        for c in unicodedata.normalize("NFC", text)
    )
    text = re.sub(r"\\(?:nmid|not\s*\\mid)\b", "∤", text)
    text = re.sub(r"\\mid(?![A-Za-z])", "∣", text)
    text = re.sub(r"\\(?:cdots|ldots)(?![A-Za-z])|…|\.{3}", "⋯", text)
    text = re.sub(
        r"_(?:\{([0-9ikn+-]+)\}|([0-9ikn]))",
        lambda m: (m[1] or m[2]).translate(_SUB),
        text,
    )
    text = re.sub(
        r"\^(?:\{([0-9+-]+)\}|([0-9]))", lambda m: (m[1] or m[2]).translate(_SUP), text
    )
    return text.replace("|", "∣").replace("−", "-").strip()


def relations(text):
    text = normalize(text)
    found = {}
    for pattern in (_PASSIVE, _REL):
        for m in pattern.finditer(text):
            # Reject a partial operand, for example the P prefix in q∣P+1.
            if re.search(r"[+\-×·*/^_⋯¬]\s*$", text[: m.start()]) or re.match(
                r"\s*[+\-×·*/^_⋯]", text[m.end() :]
            ):
                continue
            a, b = m[1], m[2]
            if pattern == _PASSIVE:
                a, b = b, a
            op = "∤" if re.search("∤|不|无法", m[0]) else "∣"
            found[m.start()] = re.sub(r"\s+", "", a + op + b)
    return tuple(found[i] for i in sorted(found))


def symbols(text):
    return set(re.findall(r"[A-Za-z0-9₀-₉ᵢₖₙ₊₋⁰¹²³⁴-⁹⁺⁻]+", normalize(text)))


def tokens(text):
    text = normalize(text)
    result = set(relations(text)) | symbols(text)
    for word in re.findall(r"[\u4e00-\u9fff]+", text):
        result.update(word[i : i + 2] for i in range(len(word) - 1))
    return result
