"""Conservative reflow of mathematical clusters broken into separate PDF text lines.

Only merge a stacked exponent and a base index if their labels agree.
The source references still point to the literal glyphs on each page.
"""

import re

from .. import notation

DIGITS = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹₀₁₂₃₄₅₆₇₈₉ᵢₖₙ", "01234567890123456789ikn")
GREEK = str.maketrans("𝛼𝛽𝛾𝛿𝜑", "αβγδφ")
SYMBOL = r"[αβγδ]|\^\{[a-z]\}"
INDEX = r"\^\{[0-9A-Za-z]+\}|[⁰¹²³⁴⁵⁶⁷⁸⁹ℓ]+"
POWER = re.compile(
    r"([a-z])(" + SYMBOL + r")(" + INDEX + r")\n([₀-₉ᵢₖₙ0-9a-zℓ])(?=[^a-z]|[pqr]|$)"
)
SUMPOWER = re.compile(r"([a-z])([αβγδ])\^\{(\w)\}\+([αβγδ])\^\{\3\}\n(\3)")


def normalize_layout(body):
    text = body.translate(GREEK)
    text = re.sub(r"([a-z])\n([αβγδ])_\{(\w)\}\n\3(?=\n)", r"\1_{\3}^{\2_{\3}}", text)
    text = re.sub(r"([a-z])([αβγδ])\^\{(\w)\}\n_\{\3\}", r"\1_{\3}^{\2_{\3}}", text)

    def powered(m):
        base, var, power, sub = m.groups()
        index = power.strip("^{}").translate(DIGITS)
        b = sub.translate(DIGITS)
        if not index.endswith(b):
            return m[0]
        v = var.strip("^{}")
        return (
            notation.normalize(base + "_{" + b + "}")
            + "^{"
            + notation.normalize(v + "_{" + index + "}")
            + "}"
        )

    text = POWER.sub(powered, text)
    text = SUMPOWER.sub(
        lambda m: (
            notation.normalize(m[1] + "_" + m[3])
            + "^{"
            + notation.normalize(m[2] + "_" + m[3] + "+" + m[4] + "_" + m[3])
            + "}"
        ),
        text,
    )
    text = re.sub(r"([ΣΠ])\^\{(\w+)\}\n_\{(\w+=\d+)\}", r"\1_{\3}^{\2}", text)
    text = re.sub(r"\n([a-zℓ])\n(∏|∑)\n([a-z]=\d+)\n", r" \2_{\3}^{\1} ", text)
    # Isolated denominator on the following physical line.
    text = re.sub(r"=\^\{([a-z][+\-]\d+)\}\n(\d+)\n", r"= (\1)/\2 ", text)
    text = re.sub(r"\(1\s*-\s*1\n?(p[₁₂ᵢℓ]?)\s*\)", r"(1 - 1/\1)", text)
    text = re.sub(
        r"([0-9a-z])([⁰¹²³⁴⁵⁶⁷⁸⁹]+)\^\{mod\}([⁰¹²³⁴⁵⁶⁷⁸⁹]+)",
        lambda m: (
            m[1]
            + "^{"
            + m[2].translate(DIGITS)
            + " mod "
            + m[3].translate(DIGITS)
            + "}"
        ),
        text,
    )
    if "\u0304" in text:
        text = re.sub(r"\u0304([a-z])", r"\1̄", text)
        text = re.sub(r"(?m)^([a-z0-9])\s*=\s*\{(?=.*(?:±|≡))", r"\1̄ = {", text)
        text = re.sub(r"([.,])\u0304(?=\n)", r"\1", text)
    return text
