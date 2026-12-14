"""Parse the canonical permission wire format and resolve scoped rules."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Literal, Mapping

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


@dataclass(frozen=True)
class PermissionDecision:
    value: bool
    source: Literal["account_scope", "game", "account_any", "account", "missing"]


@dataclass(frozen=True)
class PermissionPolicy:
    """Resolve account and game rules in a single, explicit priority order."""

    account_rules: Mapping[str, bool]
    game_rules: Mapping[str, bool] = field(default_factory=dict)

    def for_game(self, serialized: str) -> PermissionPolicy:
        try:
            game_rules = parse_rules(serialized)
        except ValueError:
            game_rules = {}
        return PermissionPolicy(self.account_rules, game_rules)

    def _game_decision(self, action: str) -> bool | None:
        specific = f"mod:{action}:game"
        if specific in self.game_rules:
            return self.game_rules[specific]
        return self.game_rules.get("mod:admin:game")

    def decide(
        self, resource: str, action: str, scope: str | None = None
    ) -> PermissionDecision:
        base = f"{resource}:{action}"
        if scope and scope not in ("any", "game"):
            specific = f"{base}:{scope}"
            if specific in self.account_rules:
                return PermissionDecision(self.account_rules[specific], "account_scope")

        if resource == "mod" and action in ("edit", "authors", "delete"):
            game_decision = self._game_decision(action)
            if game_decision is not None:
                return PermissionDecision(game_decision, "game")

        if scope:
            general = f"{base}:any"
            if general in self.account_rules:
                return PermissionDecision(self.account_rules[general], "account_any")
        if base in self.account_rules:
            return PermissionDecision(self.account_rules[base], "account")
        return PermissionDecision(False, "missing")

    def can(self, resource: str, action: str, scope: str | None = None) -> bool:
        return self.decide(resource, action, scope).value

    def has_game_moderation(self) -> bool:
        return any(
            self._game_decision(action) is True
            for action in ("edit", "authors", "delete")
        )
