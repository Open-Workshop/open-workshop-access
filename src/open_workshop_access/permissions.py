"""Parse the canonical permission wire format and resolve scoped rules."""

from __future__ import annotations

import re

_RULE = re.compile(r"([a-z][a-z0-9_]*(?::[a-z][a-z0-9_]*){1,2})=([01])\Z")


def parse_rules(value: str) -> dict[str, bool]:
    rules: dict[str, bool] = {}
    if not value:
        return rules
    for item in value.split(","):
        match = _RULE.fullmatch(item)
        if not match or match[1] in rules:
            raise ValueError("Invalid or duplicated permission rule")
        rules[match[1]] = match[2] == "1"
    return rules


def allowed(
    rules: dict[str, bool], resource: str, action: str, scope: str | None = None
) -> bool:
    base = f"{resource}:{action}"
    if scope:
        exact = f"{base}:{scope}"
        if exact in rules:
            return rules[exact]
        general = f"{base}:any"
        if general in rules:
            return rules[general]
    return rules.get(base, False)
