"""Temporary synthetic module that proves the coverage upload. Remove before merge."""


def describe(value: int) -> str:
    if value < 0:
        return "negative"
    return "positive or zero"
