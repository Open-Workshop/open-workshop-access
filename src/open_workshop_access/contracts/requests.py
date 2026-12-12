from __future__ import annotations

from pydantic import ConfigDict, Field

from open_workshop_access.contracts.state import AccessModel

MAX_BATCH_IDS = 1024


class ModRequest(AccessModel):
    model_config = ConfigDict(
        json_schema_extra={"example": {"author_id": 15, "mode": False}}
    )

    author_id: int | None = None
    mode: bool | None = None


class ModsRequest(AccessModel):
    model_config = ConfigDict(
        json_schema_extra={"example": {"mods_ids": [1, 2, 3]}}
    )

    mods_ids: list[int] = Field(max_length=MAX_BATCH_IDS)
    author_id: int | None = None
    mode: bool | None = None


class ModpackRequest(AccessModel):
    model_config = ConfigDict(
        json_schema_extra={"example": {"author_id": 15, "mode": False}}
    )

    author_id: int | None = None
    mode: bool | None = None


class ModpacksRequest(AccessModel):
    model_config = ConfigDict(
        json_schema_extra={"example": {"modpacks_ids": [1, 2, 3]}}
    )

    modpacks_ids: list[int] = Field(max_length=MAX_BATCH_IDS)
    author_id: int | None = None
    mode: bool | None = None
