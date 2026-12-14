from __future__ import annotations

import datetime

from fastapi import APIRouter, Path, Request

from open_workshop_access import manager_client
from open_workshop_access.contracts.requests import ModRequest, ModsRequest
from open_workshop_access.contracts.responses import (
    BaseRight,
    ModAddResponse,
    ModEditResponse,
    ModResponse,
)
from open_workshop_access.contracts.state import AccessModEntry, AccessState
from open_workshop_access.permissions import parse_rules


router = APIRouter()


def _is_muted(context: AccessState) -> bool:
    return bool(context.mute_until and context.mute_until > datetime.datetime.now())


def _mod_entry_by_id(context: AccessState, mod_id: int) -> AccessModEntry | None:
    if not context.mods:
        return None
    for mod in context.mods:
        if mod.mod_id == mod_id:
            return mod
    return None


def _game_rules(mod_entry: AccessModEntry | None) -> dict[str, bool]:
    if mod_entry is None:
        return {}
    try:
        return parse_rules(mod_entry.game_permissions)
    except ValueError:
        return {}


def _mod_action_allowed(context: AccessState, mod_entry: AccessModEntry, action: str,
                        personal_scope: str | None = None) -> bool:
    # A relationship to the specific mod is more specific than its game,
    # and a game assignment is more specific than a global rule.
    personal = f"mod:{action}:{personal_scope}" if personal_scope else ""
    if personal and personal in context.permission_rules:
        return context.permission_rules[personal]
    game = _game_rules(mod_entry)
    game_action = f"mod:{action}:game"
    if game_action in game:
        return game[game_action]
    if "mod:admin:game" in game:
        return game["mod:admin:game"]
    return context.can("mod", action, "any")


def _mod_visibility_reason(context: AccessState, mod_entry: AccessModEntry | None, can_read: bool) -> str:
    if can_read:
        if context.admin:
            return "Администратор может просматривать любой мод."
        if mod_entry is not None:
            if mod_entry.owner:
                return "Вы можете просматривать свой мод."
            if mod_entry.member:
                return "Вы можете просматривать мод, где вы указаны соавтором."
            if mod_entry.game_permissions:
                return "Вы можете просматривать мод как модератор игры."
            if mod_entry.public <= 1:
                return "Мод открыт для просмотра."
        return "Мод открыт для просмотра."

    if mod_entry is None:
        return "Мод скрыт или недоступен для вашей учетной записи."

    return "Этот мод скрыт для вашей учетной записи."


def _mod_catalog_reason(
    context: AccessState,
    mod_entry: AccessModEntry | None,
    can_catalog: bool,
) -> str:
    if can_catalog:
        if context.admin:
            return "Администратор может показывать любой мод в каталоге."
        if mod_entry is not None:
            if mod_entry.owner:
                return "Вы можете показывать свой мод в каталоге."
            if mod_entry.member:
                return "Вы можете показывать мод в каталоге как соавтор."
            if mod_entry.public == 0:
                return "Мод можно показывать в каталоге."
        return "Мод можно показывать в каталоге."

    if mod_entry is None:
        return "Мод скрыт или недоступен для вашей учетной записи."
    if mod_entry.condition != 0:
        return "Мод еще не готов для показа в каталоге."
    if mod_entry.public > 0:
        return "Этот мод скрыт из каталога для вашей учетной записи."
    return "Этот мод скрыт из каталога для вашей учетной записи."


def _mod_edit_reason(
    context: AccessState,
    mod_entry: AccessModEntry | None,
    can_edit: bool,
    muted: bool,
) -> str:
    if muted:
        return "Редактирование мода временно недоступно из-за мьюта."
    if context.admin:
        return "Администратор может редактировать любой мод."
    if mod_entry is not None:
        if mod_entry.owner:
            return "Вы можете редактировать свой мод." if can_edit else "У вас нет права редактировать свой мод."
        if mod_entry.member:
            return "Вы можете редактировать мод как соавтор." if can_edit else "У вас нет права редактировать этот мод как соавтор."
        if mod_entry.game_permissions and can_edit:
            return "Вы можете редактировать мод как модератор игры."
    return "У вашей учетной записи нет права редактировать чужие моды."


def _mod_authors_reason(
    context: AccessState,
    mod_entry: AccessModEntry | None,
    payload: ModRequest | None,
    can_manage_authors: bool,
    muted: bool,
) -> str:
    if can_manage_authors:
        if context.admin:
            return "Администратор может управлять авторами любого мода."
        if mod_entry is not None and mod_entry.owner:
            return "Вы можете управлять авторами своего мода."
        if mod_entry is not None and mod_entry.member:
            return "Вы можете управлять авторами этого мода как соавтор."
        return "Эта учетная запись может управлять авторами этого мода."

    if muted:
        return "Управление авторами мода временно недоступно из-за мьюта."

    if (
        mod_entry is not None
        and mod_entry.owner
        and payload is not None
        and payload.author_id is not None
        and payload.author_id == context.owner_id
        and payload.mode is False
    ):
        return "Владельца нельзя удалять из списка авторов."

    if mod_entry is not None and mod_entry.owner:
        return "У вас нет права менять список авторов своего мода."
    if mod_entry is not None and mod_entry.member:
        return "У вас нет права менять список авторов этого мода как соавтор."
    return "У вашей учетной записи нет права управлять авторами этого мода."


def _mod_delete_reason(
    context: AccessState,
    mod_entry: AccessModEntry | None,
    can_delete: bool,
    muted: bool,
) -> str:
    if can_delete:
        if context.admin:
            return "Администратор может удалять любой мод."
        if mod_entry is not None and mod_entry.owner:
            return "Вы можете удалить свой мод."
        return "Эта учетная запись может удалить этот мод."

    if muted:
        return "Удаление мода временно недоступно из-за мьюта."

    if mod_entry is not None and mod_entry.owner:
        return "У вас нет права удалить свой мод."

    return "У вашей учетной записи нет права удалять этот мод."


def _mod_download_reason(mod_entry: AccessModEntry | None, can_read: bool) -> str:
    if can_read:
        return "Мод доступен для скачивания."
    if mod_entry is None:
        return "Мод скрыт или недоступен для вашей учетной записи."
    return "Этот мод скрыт для вашей учетной записи, поэтому скачивание недоступно."


def _mod_response(
    context: AccessState,
    mod_id: int,
    payload: ModRequest | None = None,
    entries: dict[int, AccessModEntry] | None = None,
) -> ModResponse:
    public_context = context.to_public_context()
    mod_entry = entries.get(mod_id) if entries is not None else _mod_entry_by_id(context, mod_id)
    muted = _is_muted(context)
    is_admin = bool(context.admin)

    can_read = False
    can_catalog = False
    can_edit = False
    can_manage_authors = False
    can_delete = False

    if mod_entry is not None:
        if is_admin:
            can_read = True
            can_catalog = True
            can_edit = True
            can_manage_authors = True
            can_delete = True
        else:
            game = _game_rules(mod_entry)
            can_moderate_game = bool(context.authenticated and (
                game.get("mod:admin:game", False)
                or any(game.get(f"mod:{action}:game", False) for action in ("edit", "authors", "delete"))
            ))
            if mod_entry.owner or mod_entry.member or mod_entry.public <= 1:
                can_read = True
            if can_moderate_game:
                can_read = True
                can_catalog = True

            if mod_entry.condition == 0 and (
                mod_entry.owner
                or mod_entry.member
                or mod_entry.public == 0
            ):
                can_catalog = True

            if not muted:
                can_edit = _mod_action_allowed(
                    context, mod_entry, "edit", "author" if mod_entry.owner or mod_entry.member else None
                )

                if payload is not None:
                    if mod_entry.owner:
                        can_manage_authors = not (
                            payload.author_id is not None
                            and payload.author_id == context.owner_id
                            and payload.mode is False
                        )
                    elif mod_entry.member and not can_moderate_game:
                        can_manage_authors = (
                            payload.author_id is not None
                            and payload.author_id == context.owner_id
                            and payload.mode is False
                        )
                    else:
                        can_manage_authors = _mod_action_allowed(context, mod_entry, "authors")
                else:
                    can_manage_authors = _mod_action_allowed(context, mod_entry, "authors")

                can_delete = _mod_action_allowed(context, mod_entry, "delete", "owner" if mod_entry.owner else None)

    edit_right = BaseRight(
        value=can_edit,
        reason=_mod_edit_reason(context, mod_entry, can_edit, muted),
        reason_code="edit" if can_edit else "forbidden",
    )

    return ModResponse(
        **public_context.model_dump(exclude_none=True),
        info=BaseRight(
            value=can_read,
            reason=_mod_visibility_reason(context, mod_entry, can_read),
            reason_code="public" if can_read else "hidden",
        ),
        catalog=BaseRight(
            value=can_catalog,
            reason=_mod_catalog_reason(context, mod_entry, can_catalog),
            reason_code="catalog" if can_catalog else "hidden",
        ),
        edit=ModEditResponse(
            title=edit_right,
            description=edit_right,
            short_description=edit_right,
            screenshots=edit_right,
            new_version=edit_right,
            authors=BaseRight(
                value=can_manage_authors,
                reason=_mod_authors_reason(context, mod_entry, payload, can_manage_authors, muted),
                reason_code="authors" if can_manage_authors else "forbidden",
            ),
            tags=edit_right,
            dependencies=edit_right,
        ),
        delete=BaseRight(
            value=can_delete,
            reason=_mod_delete_reason(context, mod_entry, can_delete, muted),
            reason_code="delete" if can_delete else "forbidden",
        ),
        download=BaseRight(
            value=can_read,
            reason=_mod_download_reason(mod_entry, can_read),
            reason_code="public" if can_read else "hidden",
        ),
    )


@router.put(
    "/mod",
    summary="Get mod add access permissions",
    response_model=ModAddResponse,
    response_model_exclude_none=True,
)
async def mod_add(
    request: Request,
) -> ModAddResponse:
    context = await manager_client.fetch_manager_context(request)
    public_context = context.to_public_context()
    muted = _is_muted(context)

    can_add = False
    add_reason = "Войдите в аккаунт, чтобы публиковать моды."
    add_reason_code = "unauthorized"
    can_add_anonymous = False
    anonymous_add_reason = "Войдите в аккаунт, чтобы публиковать мод без автора."
    anonymous_add_reason_code = "unauthorized"

    if context.authenticated and context.owner_id >= 0:
        if context.admin:
            can_add = True
            add_reason = "Администратор может публиковать моды."
            add_reason_code = "admin"
            can_add_anonymous = True
            anonymous_add_reason = "Администратор может публиковать моды без автора."
            anonymous_add_reason_code = "admin"
        elif muted:
            add_reason = "Публикация модов временно запрещена из-за мьюта."
            add_reason_code = "muted"
        elif context.can("mod", "create"):
            can_add = True
            add_reason = "Вы можете публиковать моды."
            add_reason_code = "allowed"
        else:
            add_reason = "У вашей учетной записи нет права публиковать моды."
            add_reason_code = "forbidden"
        if not context.admin:
            anonymous_add_reason = "Публиковать мод без автора может только администратор."
            anonymous_add_reason_code = "admin_required"

    return ModAddResponse(
        **public_context.model_dump(exclude_none=True),
        add=BaseRight(
            value=can_add,
            reason=add_reason,
            reason_code=add_reason_code,
        ),
        anonymous_add=BaseRight(
            value=can_add_anonymous,
            reason=anonymous_add_reason,
            reason_code=anonymous_add_reason_code,
        ),
    )


@router.post(
    "/mod/{mod_id}",
    summary="Get mod access permissions",
    response_model=ModResponse,
    response_model_exclude_none=True,
)
async def mod(
    request: Request,
    payload: ModRequest,
    mod_id: int = Path(..., description="ID мода"),
) -> ModResponse:
    context = await manager_client.fetch_manager_context(request, mod_ids=[mod_id])
    return _mod_response(context, mod_id, payload)


@router.post(
    "/mods",
    summary="Get batch mod access permissions",
    response_model=dict[int, ModResponse],
    response_model_exclude_none=True,
)
async def mods(
    request: Request,
    payload: ModsRequest,
) -> dict[int, ModResponse]:
    ids = list(dict.fromkeys(payload.mods_ids))
    context = await manager_client.fetch_manager_context(
        request,
        mod_ids=ids,
    )
    entries: dict[int, AccessModEntry] = {}
    for entry in context.mods or []:
        entries.setdefault(entry.mod_id, entry)
    mod_payload = (
        ModRequest(author_id=payload.author_id, mode=payload.mode)
        if payload.author_id is not None or payload.mode is not None
        else None
    )
    return {mod_id: _mod_response(context, mod_id, mod_payload, entries) for mod_id in ids}
