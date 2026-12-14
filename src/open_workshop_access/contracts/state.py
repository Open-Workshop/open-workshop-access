from __future__ import annotations

from datetime import datetime
from functools import cached_property
from typing import Any

from pydantic import BaseModel, ConfigDict
from open_workshop_access.permissions import PermissionPolicy, parse_rules


ACCESS_MOD_ENTRY_EXAMPLE = {
    "mod_id": 1,
    "public": 0,
    "condition": 0,
    "owner": True,
    "member": False,
}

ACCESS_MODPACK_ENTRY_EXAMPLE = {
    "modpack_id": 1,
    "public": 0,
    "condition": 0,
    "owner": True,
    "member": False,
}

ACCESS_CONTEXT_EXAMPLE = {
    "authenticated": True,
    "owner_id": 7,
    "login_method": "password",
    "mute_until": "2026-02-07T18:20:45",
    "last_username_reset": "2026-02-07T18:20:45",
    "last_password_reset": "2026-02-07T18:15:45",
    "password_change_available_at": "2026-02-07T18:20:45",
    "username_change_available_at": "2026-03-09T18:20:45",
}

ACCESS_STATE_EXAMPLE = {
    **ACCESS_CONTEXT_EXAMPLE,
    "admin": False,
    "permissions": "mod:create=1,mod:edit:author=1,game:create=0",
    "mods": [ACCESS_MOD_ENTRY_EXAMPLE],
    "modpacks": [ACCESS_MODPACK_ENTRY_EXAMPLE],
}

ACCESS_PUBLIC_CONTEXT_FIELDS: tuple[str, ...] = (
    "authenticated",
    "owner_id",
    "login_method",
    "mute_until",
    "last_username_reset",
    "last_password_reset",
    "password_change_available_at",
    "username_change_available_at",
)


class AccessModel(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="ignore")

    def get(self, key: str, default: Any = None) -> Any:
        return getattr(self, key, default)


class AccessGameEntry(AccessModel):
    game_id: int
    condition: int = 0
    owner: bool = False
    member: bool = False


class AccessModEntry(AccessModel):
    model_config = ConfigDict(
        from_attributes=True,
        extra="ignore",
        json_schema_extra={"example": ACCESS_MOD_ENTRY_EXAMPLE},
    )

    mod_id: int
    public: int = 0
    condition: int = 0
    owner: bool = False
    member: bool = False
    game_permissions: str = ""


class AccessModpackEntry(AccessModel):
    model_config = ConfigDict(
        from_attributes=True,
        extra="ignore",
        json_schema_extra={"example": ACCESS_MODPACK_ENTRY_EXAMPLE},
    )

    modpack_id: int
    public: int = 0
    condition: int = 0
    owner: bool = False
    member: bool = False


class AccessContext(AccessModel):
    model_config = ConfigDict(
        from_attributes=True,
        extra="ignore",
        json_schema_extra={"example": ACCESS_CONTEXT_EXAMPLE},
    )

    authenticated: bool = False
    owner_id: int = -1
    login_method: str | None = None

    mute_until: datetime | None = None

    last_username_reset: datetime | None = None
    last_password_reset: datetime | None = None
    password_change_available_at: datetime | None = None
    username_change_available_at: datetime | None = None


class AccessState(AccessContext):
    model_config = ConfigDict(
        from_attributes=True,
        extra="ignore",
        json_schema_extra={"example": ACCESS_STATE_EXAMPLE},
    )

    admin: bool = False
    permissions: str = ""

    games: list[AccessGameEntry] | None = None
    mods: list[AccessModEntry] | None = None
    modpacks: list[AccessModpackEntry] | None = None

    @cached_property
    def permission_policy(self) -> PermissionPolicy:
        try:
            rules = parse_rules(self.permissions)
        except ValueError:
            rules = {}
        return PermissionPolicy(rules)

    def can(self, resource: str, action: str, scope: str | None = None) -> bool:
        return self.permission_policy.can(resource, action, scope)

    def to_public_context(self) -> AccessContext:
        public_payload = {
            field: getattr(self, field)
            for field in ACCESS_PUBLIC_CONTEXT_FIELDS
        }
        return AccessContext.model_validate(public_payload)
