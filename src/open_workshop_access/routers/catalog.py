from __future__ import annotations

import datetime

from fastapi import APIRouter, Path, Request

from open_workshop_access import manager_client
from open_workshop_access.contracts.responses import (
    AdminAccessResponse,
    BaseRight,
    GameAddResponse,
    GameEditResponse,
    GameResponse,
    SimpleCrudResponse,
)
from open_workshop_access.contracts.state import AccessState


router = APIRouter()


def _admin_only_reason(can_manage: bool, allowed: str, denied: str) -> str:
    return allowed if can_manage else denied


def _crud_response(context: AccessState, subject: str) -> SimpleCrudResponse:
    public_context = context.to_public_context()
    can_manage = bool(context.admin)
    admin_right = BaseRight(
        value=can_manage,
        reason=_admin_only_reason(
            can_manage,
            f"Администратор может управлять {subject}.",
            f"Для управления {subject} нужны права администратора.",
        ),
        reason_code="admin" if can_manage else "forbidden",
    )
    return SimpleCrudResponse(
        **public_context.model_dump(exclude_none=True),
        add=admin_right,
        edit=admin_right,
        delete=admin_right,
    )


@router.get(
    "/admin",
    summary="Check administrator access",
    response_model=AdminAccessResponse,
    response_model_exclude_none=True,
)
async def admin_access(request: Request) -> AdminAccessResponse:
    context = await manager_client.fetch_manager_context(request)
    allowed = bool(context.authenticated and context.admin)
    return AdminAccessResponse(
        **context.to_public_context().model_dump(exclude_none=True),
        allowed=BaseRight(
            value=allowed,
            reason="Учетная запись является администратором." if allowed else "Требуются права администратора.",
            reason_code="admin" if allowed else "forbidden",
        ),
    )


@router.patch(
    "/genres",
    summary="Get genres access permissions",
    response_model=SimpleCrudResponse,
    response_model_exclude_none=True,
)
async def genres(request: Request) -> SimpleCrudResponse:
    context = await manager_client.fetch_manager_context(request)
    return _crud_response(context, "жанрами")


@router.put(
    "/game",
    summary="Get game add permissions",
    response_model=GameAddResponse,
    response_model_exclude_none=True,
)
async def game_add(request: Request) -> GameAddResponse:
    context = await manager_client.fetch_manager_context(request)
    public_context = context.to_public_context()
    muted = bool(context.mute_until and context.mute_until > datetime.datetime.now())
    can_manage = bool(context.authenticated and (context.admin or (context.can("game", "create") and not muted)))
    return GameAddResponse(
        **public_context.model_dump(exclude_none=True),
        add=BaseRight(
            value=can_manage,
            reason=_admin_only_reason(
                can_manage,
                "Учетная запись может добавлять игры в каталог.",
                "Учетной записи недоступно добавление игр в каталог.",
            ),
            reason_code="publish" if can_manage else "forbidden",
        ),
    )


@router.post(
    "/game/{game_id}",
    summary="Get game access permissions",
    response_model=GameResponse,
    response_model_exclude_none=True,
)
async def game(
    request: Request,
    game_id: int = Path(..., description="ID игры/приложения"),
) -> GameResponse:
    context = await manager_client.fetch_manager_context(request, game_ids=[game_id])
    public_context = context.to_public_context()
    entry = next((game for game in context.games or [] if game.game_id == game_id), None)
    muted = bool(context.mute_until and context.mute_until > datetime.datetime.now())
    admin = bool(context.authenticated and context.admin)
    active = bool(entry is not None and entry.condition == 0)
    allowed = bool(context.authenticated and active and not muted)
    owner = bool(allowed and entry.owner)
    member = bool(allowed and entry.member)
    can_manage = bool(admin or owner or (allowed and context.can("game", "edit", "author" if member else "any")))
    can_authors = bool(admin or owner or (allowed and context.can("game", "authors", "any")))
    can_delete = bool(admin or owner or (allowed and context.can("game", "delete", "any")))
    game_right = BaseRight(
        value=can_manage,
        reason=_admin_only_reason(
            can_manage,
            "Учетная запись может редактировать игру.",
            "Учетной записи недоступно редактирование игры.",
        ),
        reason_code="edit" if can_manage else "forbidden",
    )
    can_publish_stub = active and (admin or owner)
    return GameResponse(
        publish_stub=BaseRight(
            value=can_publish_stub,
            reason=_admin_only_reason(
                can_publish_stub,
                "Можно опубликовать страницу мода без файла.",
                "Для публикации без файла нужны права владельца игры или администратора.",
            ),
            reason_code="publish_stub" if can_publish_stub else "forbidden",
        ),
        **public_context.model_dump(exclude_none=True),
        edit=GameEditResponse(
            title=game_right,
            description=game_right,
            short_description=game_right,
            screenshots=game_right,
            tags=game_right,
            genres=game_right,
            authors=BaseRight(value=can_authors, reason="Управление авторами игры.", reason_code="authors" if can_authors else "forbidden"),
        ),
        delete=BaseRight(
            value=can_delete,
            reason=_admin_only_reason(
                can_delete,
                "Учетная запись может удалить игру.",
                "Учетной записи недоступно удаление игры.",
            ),
            reason_code="delete" if can_delete else "forbidden",
        ),
    )
