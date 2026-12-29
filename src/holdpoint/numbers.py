"""Reads the numbers in a text, whether they are written as digits or as words."""

from __future__ import annotations

import re

ONES = [
    "zero",
    "one",
    "two",
    "three",
    "four",
    "five",
    "six",
    "seven",
    "eight",
    "nine",
    "ten",
    "eleven",
    "twelve",
    "thirteen",
    "fourteen",
    "fifteen",
    "sixteen",
    "seventeen",
    "eighteen",
    "nineteen",
]
TENS = ["twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"]
SCALES = {"hundred": 100, "thousand": 1000, "million": 1_000_000}
WORDS = {word: value for value, word in enumerate(ONES)} | {word: 20 + 10 * at for at, word in enumerate(TENS)} | SCALES
RUN = re.compile(rf"\b(?:{'|'.join(WORDS)})(?:(?:\s+and\s+|[\s-]+)(?:{'|'.join(WORDS)}))*\b", re.IGNORECASE)


def figures(text: str) -> set[str]:
    return {item.rstrip(".,").replace(",", "") for item in re.findall(r"\d[\d.,]*", text)}


def _value(words: list[str]) -> int:
    total = part = 0
    for word in words:
        if word == "hundred":
            part = max(part, 1) * 100
        elif word in SCALES:
            total, part = total + max(part, 1) * SCALES[word], 0
        else:
            part += WORDS[word]
    return total + part


def numbers(text: str) -> set[str]:
    """Every number as digits. "One hundred twenty" is 120, and never also 20."""
    spelled = {str(_value(re.findall(r"[a-z]+", match.lower().replace(" and ", " ")))) for match in RUN.findall(text)}
    return figures(text) | spelled
