"""Only the six course pages used to validate retrieval. No learner records."""

from . import db, library

TITLE = "第一章 基础知识 · 整除与素数（课件摘编）"
PAGES = [
    "整除。对整数 a、b，b ≠ 0，若存在整数 q 使 a = qb，则称 b 整除 a，记作 b | a。0 是任何非零整数的倍数。",
    "整除的性质。若 b | a 且 a | b，则 b = ±a。若 a | b 且 b | c，则 a | c。若 c | a 且 c | b，则对任意整数 u、v 有 c | (ua + vb)。",
    "整除的性质（续）。若 a = q₁c，b = q₂c，则 ua + vb = (uq₁ + vq₂)c。由此得到整数线性组合的整除性，可推广到有限个整数。",
    "素数与合数。大于 1 的整数 p 除 ±1 和 ±p 外没有其他因子时称为素数，否则称为合数。1 既不是素数也不是合数。4 的素因子为 2，6 的素因子为 2 和 3。",
    "每个合数至少有一个素因子。用强归纳法，4 有素因子 2。若合数 m = ab，1 < a ≤ b < m，当 a 为素数时结论成立。否则由归纳假设，a 有素因子 q，由 q | a 且 a | m 推出 q | m。",
    "定理：素数有无穷多个。假设 p₁ 到 pₖ 是所有素数，记 P 为它们的乘积，N = P + 1。由假设，N 大于列出的每个素数，故为合数。取 N 的一个素因子 q。由于反设中列出了全部素数，q 必在其中，所以 q 整除 P。又 q 整除 N，故 q 整除差 N − P = 1，与 q > 1 矛盾。",
]


def seed():
    if not db.one("SELECT id FROM sources WHERE title=%s", (TITLE,)):
        library.ingest(TITLE, PAGES, 10)
    db.one("""INSERT INTO courses(id,title) VALUES('math','信息安全数学基础')
              ON CONFLICT DO NOTHING RETURNING id""")


if __name__ == "__main__":
    from .main import provision

    provision()
    seed()
