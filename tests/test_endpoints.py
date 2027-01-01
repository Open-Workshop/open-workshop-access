from __future__ import annotations

import asyncio
import datetime
import pathlib
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient


ROOT = pathlib.Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from open_workshop_access import manager_client
from open_workshop_access.app import app
from open_workshop_access.contracts.state import (
    ACCESS_PUBLIC_CONTEXT_FIELDS,
    AccessModEntry,
    AccessModpackEntry,
    AccessState,
    AccessGameEntry,
)


def make_context(**overrides) -> AccessState:
    payload = {
        "authenticated": True,
        "owner_id": 7,
        "login_method": "password",
        "admin": False,
        "write_comments": False,
        "set_reactions": False,
        "create_reactions": False,
        "mute_users": False,
        "publish_mods": False,
        "change_authorship_mods": False,
        "change_self_mods": False,
        "change_mods": False,
        "delete_self_mods": False,
        "delete_mods": False,
        "publish_modpacks": False,
        "change_authorship_modpacks": False,
        "change_self_modpacks": False,
        "change_modpacks": False,
        "delete_self_modpacks": False,
        "delete_modpacks": False,
        "create_forums": False,
        "change_authorship_forums": False,
        "change_self_forums": False,
        "change_forums": False,
        "delete_self_forums": False,
        "delete_forums": False,
        "change_username": False,
        "change_about": False,
        "change_avatar": False,
        "vote_for_reputation": False,
        "mods": None,
        "modpacks": None,
    }
    payload.update(overrides)
    legacy = {
        "write_comments": "comment:write", "set_reactions": "reaction:set",
        "create_reactions": "reaction:create", "mute_users": "user:mute:any",
        "publish_games": "game:create", "change_self_games": "game:edit:author",
        "change_games": "game:edit:any", "change_authorship_games": "game:authors:any", "delete_games": "game:delete:any",
        "publish_mods": "mod:create", "change_authorship_mods": "mod:authors:any",
        "change_self_mods": "mod:edit:author", "change_mods": "mod:edit:any",
        "delete_self_mods": "mod:delete:owner", "delete_mods": "mod:delete:any",
        "publish_modpacks": "modpack:create", "change_authorship_modpacks": "modpack:authors:any",
        "change_self_modpacks": "modpack:edit:author", "change_modpacks": "modpack:edit:any",
        "delete_self_modpacks": "modpack:delete:owner", "delete_modpacks": "modpack:delete:any",
        "create_forums": "forum:create", "change_authorship_forums": "forum:authors:any",
        "change_self_forums": "forum:edit:author", "change_forums": "forum:edit:any",
        "delete_self_forums": "forum:delete:owner", "delete_forums": "forum:delete:any",
        "change_username": "profile:nickname:own", "change_about": "profile:about:own",
        "change_avatar": "profile:avatar:own", "vote_for_reputation": "reputation:vote",
    }
    rules = [f"{code}={int(bool(payload.pop(key, False)))}" for key, code in legacy.items()]
    payload.setdefault("permissions", ",".join(rules))
    return AccessState(**payload)


def make_mod(
    mod_id: int,
    *,
    public: int = 0,
    owner: bool = False,
    member: bool = False,
) -> AccessModEntry:
    return AccessModEntry(
        mod_id=mod_id,
        public=public,
        owner=owner,
        member=member,
    )


def make_modpack(
    modpack_id: int,
    *,
    public: int = 0,
    owner: bool = False,
    member: bool = False,
) -> AccessModpackEntry:
    return AccessModpackEntry(
        modpack_id=modpack_id,
        public=public,
        owner=owner,
        member=member,
    )


INTERNAL_STATE_FIELDS = (
    "admin",
    "create_reactions",
    "mute_users",
    "publish_games",
    "change_self_games",
    "change_games",
    "change_authorship_games",
    "delete_games",
    "games",
    "publish_mods",
    "change_authorship_mods",
    "change_self_mods",
    "change_mods",
    "delete_self_mods",
    "delete_mods",
    "publish_modpacks",
    "change_authorship_modpacks",
    "change_self_modpacks",
    "change_modpacks",
    "delete_self_modpacks",
    "delete_modpacks",
    "create_forums",
    "change_authorship_forums",
    "change_self_forums",
    "change_forums",
    "delete_self_forums",
    "delete_forums",
    "change_username",
    "change_about",
    "change_avatar",
    "mods",
    "modpacks",
)

PROFILE_EXPLICIT_RIGHT_FIELDS = (
    "write_comments",
    "set_reactions",
    "vote_for_reputation",
)


class ManagerContextCacheTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        manager_client._clear_manager_context_cache()

    def tearDown(self) -> None:
        manager_client._clear_manager_context_cache()

    def make_request(
        self,
        *,
        access_token: str = "",
        refresh_token: str = "",
    ):
        return SimpleNamespace(
            cookies={
                "accessToken": access_token,
                "refreshToken": refresh_token,
            }
        )

    @staticmethod
    def anonymous_context(**data):
        return make_context(**{"authenticated": False, "owner_id": -1, **data})

    async def test_concurrent_requests_share_inflight_manager_callback(self) -> None:
        request = self.make_request()
        started = asyncio.Event()
        release = asyncio.Event()
        context = self.anonymous_context(owner_id=15)

        async def request_context(*args, **kwargs):
            started.set()
            await release.wait()
            return context

        request_mock = AsyncMock(side_effect=request_context)

        with (
            patch.object(manager_client.config, "MANAGER_CONTEXT_CACHE_TTL_SECONDS", 1.0),
            patch.object(manager_client, "_request_manager_context", request_mock),
        ):
            first = asyncio.create_task(manager_client.fetch_manager_context(request))
            await started.wait()
            second = asyncio.create_task(manager_client.fetch_manager_context(request))
            await asyncio.sleep(0)
            release.set()
            first_context, second_context = await asyncio.gather(first, second)

        self.assertIs(first_context, context)
        self.assertIs(second_context, context)
        self.assertEqual(request_mock.await_count, 1)

    async def test_successful_response_is_reused_until_ttl_expires(self) -> None:
        request = self.make_request()
        now = 100.0
        contexts = [
            self.anonymous_context(owner_id=1),
            self.anonymous_context(owner_id=2),
        ]
        request_mock = AsyncMock(side_effect=contexts)

        def monotonic() -> float:
            return now

        with (
            patch.object(manager_client.config, "MANAGER_CONTEXT_CACHE_TTL_SECONDS", 1.0),
            patch.object(manager_client, "monotonic", side_effect=monotonic),
            patch.object(manager_client, "_request_manager_context", request_mock),
        ):
            first_context = await manager_client.fetch_manager_context(request)
            second_context = await manager_client.fetch_manager_context(request)
            now = 101.1
            third_context = await manager_client.fetch_manager_context(request)

        self.assertEqual(first_context.owner_id, 1)
        self.assertIs(second_context, first_context)
        self.assertEqual(third_context.owner_id, 2)
        self.assertEqual(request_mock.await_count, 2)

    async def test_account_permissions_are_rechecked_before_cache_ttl_expires(self) -> None:
        for cookie in ("access_token", "refresh_token"):
            with self.subTest(cookie=cookie):
                request = self.make_request(**{cookie: "session"})
                callback = AsyncMock(side_effect=[
                    make_context(admin=True),
                    make_context(admin=False),
                    self.anonymous_context(),
                ])
                with (
                    patch.object(manager_client.config, "MANAGER_CONTEXT_CACHE_TTL_SECONDS", 60.0),
                    patch.object(manager_client, "_request_manager_context", callback),
                ):
                    self.assertTrue((await manager_client.fetch_manager_context(request)).admin)
                    self.assertFalse((await manager_client.fetch_manager_context(request)).admin)
                    self.assertFalse((await manager_client.fetch_manager_context(request)).authenticated)
                self.assertEqual(callback.await_count, 3)
                self.assertEqual(len(manager_client._manager_context_cache), 0)

    async def test_cache_key_includes_requested_mod_ids(self) -> None:
        request = self.make_request()
        request_mock = AsyncMock(
            side_effect=[
                self.anonymous_context(owner_id=1, mods=[make_mod(1)]),
                self.anonymous_context(owner_id=1, mods=[make_mod(2)]),
            ]
        )

        with (
            patch.object(manager_client.config, "MANAGER_CONTEXT_CACHE_TTL_SECONDS", 1.0),
            patch.object(manager_client, "_request_manager_context", request_mock),
        ):
            first_context = await manager_client.fetch_manager_context(request, mod_ids=[1])
            second_context = await manager_client.fetch_manager_context(request, mod_ids=[2])

        self.assertEqual(first_context.mods[0].mod_id, 1)
        self.assertEqual(second_context.mods[0].mod_id, 2)
        self.assertEqual(request_mock.await_count, 2)

    async def test_cache_key_includes_requested_game_ids(self) -> None:
        request = self.make_request()
        callback = AsyncMock(side_effect=[
            self.anonymous_context(games=[AccessGameEntry(game_id=1, owner=True)]),
            self.anonymous_context(games=[AccessGameEntry(game_id=2)]),
        ])
        with (
            patch.object(manager_client.config, "MANAGER_CONTEXT_CACHE_TTL_SECONDS", 1.0),
            patch.object(manager_client, "_request_manager_context", callback),
        ):
            first = await manager_client.fetch_manager_context(request, game_ids=[1])
            second = await manager_client.fetch_manager_context(request, game_ids=[2])
            cached = await manager_client.fetch_manager_context(request, game_ids=[1])
        self.assertTrue(first.games[0].owner)
        self.assertEqual(second.games[0].game_id, 2)
        self.assertTrue(cached.games[0].owner)
        self.assertEqual(callback.await_count, 2)

    async def test_anonymous_cache_is_bounded_lru(self) -> None:
        request = self.make_request()
        request_mock = AsyncMock(side_effect=[self.anonymous_context(owner_id=i) for i in range(4)])
        with (
            patch.object(manager_client.config, "MANAGER_CONTEXT_CACHE_TTL_SECONDS", 60.0),
            patch.object(manager_client.config, "MANAGER_CONTEXT_CACHE_MAX_ENTRIES", 2),
            patch.object(manager_client.config, "MANAGER_CONTEXT_CACHE_MAX_BYTES", 100_000),
            patch.object(manager_client, "_request_manager_context", request_mock),
        ):
            await manager_client.fetch_manager_context(request, mod_ids=[1])
            await manager_client.fetch_manager_context(request, mod_ids=[2])
            await manager_client.fetch_manager_context(request, mod_ids=[1])
            await manager_client.fetch_manager_context(request, mod_ids=[3])
            await manager_client.fetch_manager_context(request, mod_ids=[2])
            self.assertEqual(request_mock.await_count, 4)
            self.assertEqual(len(manager_client._manager_context_cache), 2)
            self.assertLessEqual(manager_client._manager_context_cache_bytes, 100_000)
            self.assertEqual(set(manager_client._manager_context_cache), {
                ((2,), (), ()), ((3,), (), ()),
            })

    async def test_oversized_context_is_not_cached(self) -> None:
        request = self.make_request()
        request_mock = AsyncMock(return_value=self.anonymous_context(mods=[make_mod(i) for i in range(20)]))
        with (
            patch.object(manager_client.config, "MANAGER_CONTEXT_CACHE_TTL_SECONDS", 60.0),
            patch.object(manager_client.config, "MANAGER_CONTEXT_CACHE_MAX_BYTES", 256),
            patch.object(manager_client, "_request_manager_context", request_mock),
        ):
            await manager_client.fetch_manager_context(request)
            await manager_client.fetch_manager_context(request)
            self.assertEqual(request_mock.await_count, 2)
            self.assertEqual(len(manager_client._manager_context_cache), 0)
            self.assertEqual(manager_client._manager_context_cache_bytes, 0)

    async def test_inflight_limit_preserves_coalescing_and_recovers_after_cancellation(self) -> None:
        request = self.make_request()
        started = asyncio.Event()
        release = asyncio.Event()

        async def callback(*_args, **_kwargs):
            started.set()
            await release.wait()
            return self.anonymous_context()

        callback_mock = AsyncMock(side_effect=callback)
        with (
            patch.object(manager_client.config, "MANAGER_CONTEXT_CACHE_TTL_SECONDS", 60.0),
            patch.object(manager_client.config, "MANAGER_CONTEXT_MAX_INFLIGHT", 1),
            patch.object(manager_client, "_request_manager_context", callback_mock),
        ):
            first = asyncio.create_task(manager_client.fetch_manager_context(request, mod_ids=[1]))
            await started.wait()
            same = asyncio.create_task(manager_client.fetch_manager_context(request, mod_ids=[1]))
            await asyncio.sleep(0)
            with self.assertRaises(manager_client.ManagerCallbackError) as raised:
                await manager_client.fetch_manager_context(request, mod_ids=[2])
            self.assertEqual(raised.exception.status_code, 503)
            first.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await first
            release.set()
            await same
            await manager_client.fetch_manager_context(request, mod_ids=[2])
            self.assertEqual(callback_mock.await_count, 2)
            self.assertEqual(len(manager_client._manager_context_inflight), 0)

    async def test_disabled_cache_still_bounds_and_releases_inflight_requests(self) -> None:
        request = self.make_request()
        started = asyncio.Event()

        async def callback(*_args, **_kwargs):
            started.set()
            await asyncio.Event().wait()

        with (
            patch.object(manager_client.config, "MANAGER_CONTEXT_CACHE_TTL_SECONDS", 0),
            patch.object(manager_client.config, "MANAGER_CONTEXT_MAX_INFLIGHT", 1),
            patch.object(manager_client, "_request_manager_context", side_effect=callback),
        ):
            first = asyncio.create_task(manager_client.fetch_manager_context(request))
            await started.wait()
            with self.assertRaises(manager_client.ManagerCallbackError):
                await manager_client.fetch_manager_context(request)
            first.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await first
            self.assertEqual(manager_client._manager_context_uncached_inflight, 0)

    async def test_failed_callback_is_not_cached_and_releases_capacity(self) -> None:
        request = self.make_request()
        callback = AsyncMock(side_effect=[
            manager_client.ManagerCallbackError("unavailable", status_code=503),
            self.anonymous_context(owner_id=9),
        ])
        with (
            patch.object(manager_client.config, "MANAGER_CONTEXT_CACHE_TTL_SECONDS", 60.0),
            patch.object(manager_client.config, "MANAGER_CONTEXT_MAX_INFLIGHT", 1),
            patch.object(manager_client, "_request_manager_context", callback),
        ):
            with self.assertRaises(manager_client.ManagerCallbackError):
                await manager_client.fetch_manager_context(request)
            self.assertEqual(len(manager_client._manager_context_cache), 0)
            result = await manager_client.fetch_manager_context(request)
            self.assertEqual(result.owner_id, 9)
            self.assertEqual(callback.await_count, 2)


class AccessEndpointTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.client = TestClient(app)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.client.close()

    def request(self, method: str, path: str, *, json: dict | None = None):
        return self.client.request(method, path, json=json)

    def test_context_returns_manager_context(self) -> None:
        context = make_context(owner_id=11, publish_mods=True)
        fetch_mock = AsyncMock(return_value=context)

        with patch.object(manager_client, "fetch_manager_context", fetch_mock):
            response = self.request("POST", "/context")

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertTrue(body["authenticated"])
        self.assertEqual(body["owner_id"], 11)
        self.assertEqual(body["login_method"], "password")
        for leaked_field in INTERNAL_STATE_FIELDS + PROFILE_EXPLICIT_RIGHT_FIELDS:
            self.assertNotIn(leaked_field, body)
        self.assertEqual(fetch_mock.await_args.kwargs, {})

    def test_healthz_returns_ok(self) -> None:
        response = self.request("GET", "/healthz")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ok"})

    def test_public_context_projection_is_whitelist_only(self) -> None:
        now = datetime.datetime.now()
        context = make_context(
            owner_id=11,
            admin=True,
            write_comments=True,
            set_reactions=True,
            publish_mods=True,
            change_self_mods=True,
            change_username=True,
            change_about=True,
            change_avatar=True,
            vote_for_reputation=True,
            mute_until=now,
            last_username_reset=now,
            last_password_reset=now,
            password_change_available_at=now,
            username_change_available_at=now,
            mods=[make_mod(1, owner=True)],
        )

        public_body = context.to_public_context().model_dump(exclude_none=True)

        self.assertTrue(
            set(public_body).issubset(set(ACCESS_PUBLIC_CONTEXT_FIELDS)),
        )
        for leaked_field in INTERNAL_STATE_FIELDS + PROFILE_EXPLICIT_RIGHT_FIELDS:
            self.assertNotIn(leaked_field, public_body)
        self.assertIn("authenticated", public_body)
        self.assertIn("login_method", public_body)

    def test_openapi_responses_do_not_expose_mods(self) -> None:
        response = self.client.get("/openapi.json")

        self.assertEqual(response.status_code, 200)
        schemas = response.json()["components"]["schemas"]

        for schema_name in (
            "AccessContext",
            "SimpleCrudResponse",
            "ModAddResponse",
            "ModpackAddResponse",
            "GameAddResponse",
            "GameResponse",
            "ModResponse",
            "ModpackResponse",
        ):
            with self.subTest(schema=schema_name):
                for leaked_field in (
                    INTERNAL_STATE_FIELDS + PROFILE_EXPLICIT_RIGHT_FIELDS
                ):
                    self.assertNotIn(
                        leaked_field,
                        schemas[schema_name].get("properties", {}),
                    )

        profile_properties = schemas["ProfileResponse"].get("properties", {})
        for leaked_field in INTERNAL_STATE_FIELDS:
            self.assertNotIn(leaked_field, profile_properties)
        for exposed_field in PROFILE_EXPLICIT_RIGHT_FIELDS:
            self.assertIn(exposed_field, profile_properties)

    def test_mod_add_returns_anonymous_add_right(self) -> None:
        context = make_context(publish_mods=True)

        with patch.object(manager_client, "fetch_manager_context", AsyncMock(return_value=context)):
            response = self.request("PUT", "/mod")

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertTrue(body["add"]["value"])
        self.assertFalse(body["anonymous_add"]["value"])
        self.assertEqual(body["add"]["reason_code"], "allowed")
        self.assertEqual(body["anonymous_add"]["reason_code"], "admin_required")
        self.assertEqual(body["add"]["reason"], "Вы можете публиковать моды.")
        self.assertEqual(
            body["anonymous_add"]["reason"],
            "Публиковать мод без автора может только администратор.",
        )

    def test_mod_add_allows_anonymous_add_for_admin(self) -> None:
        context = make_context(admin=True)

        with patch.object(manager_client, "fetch_manager_context", AsyncMock(return_value=context)):
            response = self.request("PUT", "/mod")

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertTrue(body["add"]["value"])
        self.assertTrue(body["anonymous_add"]["value"])
        self.assertEqual(body["anonymous_add"]["reason_code"], "admin")

    def test_modpack_add_returns_anonymous_add_right(self) -> None:
        context = make_context(publish_modpacks=True)

        with patch.object(manager_client, "fetch_manager_context", AsyncMock(return_value=context)):
            response = self.request("PUT", "/modpack")

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertTrue(body["add"]["value"])
        self.assertFalse(body["anonymous_add"]["value"])
        self.assertEqual(body["add"]["reason_code"], "allowed")
        self.assertEqual(body["anonymous_add"]["reason_code"], "admin_required")
        self.assertEqual(body["add"]["reason"], "Вы можете публиковать модпаки.")
        self.assertEqual(
            body["anonymous_add"]["reason"],
            "Публиковать модпак без автора может только администратор.",
        )

    def test_mod_access_returns_owner_and_author_rules(self) -> None:
        context = make_context(
            change_self_mods=True,
            delete_self_mods=True,
            mods=[make_mod(10, owner=True)],
        )

        with patch.object(manager_client, "fetch_manager_context", AsyncMock(return_value=context)):
            response = self.request("POST", "/mod/10", json={"author_id": 7, "mode": False})

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertTrue(body["info"]["value"])
        self.assertTrue(body["edit"]["title"]["value"])
        self.assertFalse(body["edit"]["authors"]["value"])
        self.assertTrue(body["delete"]["value"])
        self.assertTrue(body["download"]["value"])
        self.assertEqual(body["edit"]["title"]["reason"], "Вы можете редактировать свой мод.")
        self.assertEqual(
            body["edit"]["authors"]["reason"],
            "Владельца нельзя удалять из списка авторов.",
        )
        self.assertEqual(body["delete"]["reason"], "Вы можете удалить свой мод.")

    def test_mod_sizes_are_scoped_to_the_mod_and_game(self) -> None:
        entries = [
            make_mod(1, owner=True),
            make_mod(2, member=True),
            AccessModEntry(mod_id=3, game_permissions="mod:delete:game=1"),
            make_mod(4),
            AccessModEntry(mod_id=5, game_permissions="mod:admin:game=0"),
        ]
        for settings, allowed in [
            (dict(authenticated=False), set()),
            (dict(change_mods=True), {1, 2, 3}),
            (dict(admin=True), {1, 2, 3, 4, 5}),
        ]:
            context = make_context(mods=entries, **settings)
            with self.subTest(settings=settings), patch.object(
                manager_client, "fetch_manager_context", AsyncMock(return_value=context)
            ):
                rows = self.request("POST", "/mods", json={"mods_ids": [1, 2, 3, 4, 5, 6]}).json()
                self.assertEqual({int(i) for i, row in rows.items() if row["sizes"]["value"]}, allowed)
                single = self.request("POST", "/mod/4", json={"author_id": 7, "mode": False})
                self.assertEqual(single.json()["sizes"]["value"], 4 in allowed)

    def test_modpack_access_returns_owner_and_author_rules(self) -> None:
        context = make_context(
            change_self_modpacks=True,
            delete_self_modpacks=True,
            modpacks=[make_modpack(10, owner=True)],
        )

        with patch.object(manager_client, "fetch_manager_context", AsyncMock(return_value=context)):
            response = self.request("POST", "/modpack/10", json={"author_id": 7, "mode": False})

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertTrue(body["info"]["value"])
        self.assertTrue(body["edit"]["title"]["value"])
        self.assertFalse(body["edit"]["authors"]["value"])
        self.assertTrue(body["delete"]["value"])
        self.assertNotIn("download", body)
        self.assertEqual(body["edit"]["title"]["reason"], "Вы можете редактировать свой модпак.")
        self.assertEqual(
            body["edit"]["authors"]["reason"],
            "Владельца нельзя удалять из списка авторов.",
        )
        self.assertEqual(body["delete"]["reason"], "Вы можете удалить свой модпак.")

    def test_mods_batch_uses_static_user_context(self) -> None:
        context = make_context(
            authenticated=False,
            owner_id=12,
            change_self_mods=True,
            delete_self_mods=True,
            mods=[
                make_mod(1, owner=True),
                make_mod(2, public=0),
                make_mod(3, member=True),
            ],
        )
        fetch_mock = AsyncMock(return_value=context)

        with patch.object(manager_client, "fetch_manager_context", fetch_mock):
            response = self.request(
                "POST",
                "/mods",
                json={"mods_ids": [1, 2, 3]},
            )

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(list(body.keys()), ["1", "2", "3"])
        self.assertTrue(body["1"]["info"]["value"])
        self.assertTrue(body["1"]["edit"]["title"]["value"])
        self.assertTrue(body["1"]["delete"]["value"])
        self.assertTrue(body["1"]["catalog"]["value"])
        self.assertTrue(body["2"]["info"]["value"])
        self.assertTrue(body["2"]["catalog"]["value"])
        self.assertFalse(body["2"]["edit"]["title"]["value"])
        self.assertFalse(body["2"]["delete"]["value"])
        for mod_body in body.values():
            for leaked_field in INTERNAL_STATE_FIELDS + PROFILE_EXPLICIT_RIGHT_FIELDS:
                self.assertNotIn(leaked_field, mod_body)
        self.assertEqual(fetch_mock.await_args.kwargs, {"mod_ids": [1, 2, 3]})

    def test_modpacks_batch_uses_static_user_context(self) -> None:
        context = make_context(
            authenticated=False,
            owner_id=12,
            change_self_modpacks=True,
            delete_self_modpacks=True,
            modpacks=[
                make_modpack(1, owner=True),
                make_modpack(2, public=0),
                make_modpack(3, member=True),
            ],
        )
        fetch_mock = AsyncMock(return_value=context)

        with patch.object(manager_client, "fetch_manager_context", fetch_mock):
            response = self.request(
                "POST",
                "/modpacks",
                json={"modpacks_ids": [1, 2, 3]},
            )

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(list(body.keys()), ["1", "2", "3"])
        self.assertTrue(body["1"]["info"]["value"])
        self.assertTrue(body["1"]["edit"]["title"]["value"])
        self.assertTrue(body["1"]["delete"]["value"])
        self.assertTrue(body["1"]["catalog"]["value"])
        self.assertTrue(body["2"]["info"]["value"])
        self.assertTrue(body["2"]["catalog"]["value"])
        self.assertFalse(body["2"]["edit"]["title"]["value"])
        self.assertFalse(body["2"]["delete"]["value"])
        for modpack_body in body.values():
            for leaked_field in INTERNAL_STATE_FIELDS + PROFILE_EXPLICIT_RIGHT_FIELDS:
                self.assertNotIn(leaked_field, modpack_body)
            self.assertNotIn("download", modpack_body)
        self.assertEqual(fetch_mock.await_args.kwargs, {"modpack_ids": [1, 2, 3]})

    def test_batch_deduplicates_before_callback_and_matches_single_rights(self) -> None:
        context = make_context(
            authenticated=True,
            change_self_mods=True,
            change_self_modpacks=True,
            mods=[make_mod(1, public=2, owner=True), make_mod(2, public=0), make_mod(2, public=2)],
            modpacks=[make_modpack(1, public=2, owner=True), make_modpack(2, public=0), make_modpack(2, public=2)],
        )
        for batch_path, field, single_path, callback_field in (
            ("/mods", "mods_ids", "/mod/", "mod_ids"),
            ("/modpacks", "modpacks_ids", "/modpack/", "modpack_ids"),
        ):
            with self.subTest(path=batch_path):
                fetch = AsyncMock(return_value=context)
                with patch.object(manager_client, "fetch_manager_context", fetch):
                    batch = self.request(
                        "POST", batch_path,
                        json={field: [2, 1, 2, 99], "author_id": 7, "mode": False},
                    )
                    self.assertEqual(fetch.await_args.kwargs[callback_field], [2, 1, 99])
                    self.assertEqual(batch.status_code, 200)
                    self.assertEqual(list(batch.json()), ["2", "1", "99"])
                    for item_id in (2, 1, 99):
                        single = self.request(
                            "POST", f"{single_path}{item_id}", json={"author_id": 7, "mode": False}
                        )
                        self.assertEqual(batch.json()[str(item_id)], single.json())
                    self.assertTrue(batch.json()["2"]["info"]["value"])
                    self.assertFalse(batch.json()["99"]["info"]["value"])

    def test_oversized_batches_are_rejected_before_manager_callback(self) -> None:
        for path, field in (("/mods", "mods_ids"), ("/modpacks", "modpacks_ids")):
            with self.subTest(path=path):
                fetch = AsyncMock(return_value=make_context())
                with patch.object(manager_client, "fetch_manager_context", fetch):
                    response = self.request("POST", path, json={field: list(range(1025))})
                self.assertEqual(response.status_code, 422)
                fetch.assert_not_awaited()

    def test_manager_callback_timeout_is_returned_as_gateway_timeout(self) -> None:
        fetch_mock = AsyncMock(
            side_effect=manager_client.ManagerCallbackError(
                "Manager callback timed out",
                status_code=504,
            )
        )

        with patch.object(manager_client, "fetch_manager_context", fetch_mock):
            response = self.request("POST", "/mods", json={"mods_ids": [1]})

        self.assertEqual(response.status_code, 504)
        self.assertEqual(response.json(), {"detail": "Manager callback timed out"})

    def test_mod_access_is_not_tied_to_visibility(self) -> None:
        context = make_context(
            change_mods=True,
            mods=[make_mod(9, public=2)],
        )

        with patch.object(manager_client, "fetch_manager_context", AsyncMock(return_value=context)):
            response = self.request("POST", "/mod/9", json={})

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertFalse(body["info"]["value"])
        self.assertFalse(body["catalog"]["value"])
        self.assertTrue(body["edit"]["title"]["value"])
        self.assertEqual(body["edit"]["title"]["reason_code"], "edit")

    def test_modpack_access_is_not_tied_to_visibility(self) -> None:
        context = make_context(
            change_modpacks=True,
            modpacks=[make_modpack(9, public=2)],
        )

        with patch.object(manager_client, "fetch_manager_context", AsyncMock(return_value=context)):
            response = self.request("POST", "/modpack/9", json={})

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertFalse(body["info"]["value"])
        self.assertFalse(body["catalog"]["value"])
        self.assertTrue(body["edit"]["title"]["value"])
        self.assertEqual(body["edit"]["title"]["reason_code"], "edit")

    def test_public_one_mod_stays_readable_but_not_catalog_visible(self) -> None:
        context = make_context(
            mods=[make_mod(9, public=1)],
        )

        with patch.object(manager_client, "fetch_manager_context", AsyncMock(return_value=context)):
            response = self.request("POST", "/mod/9", json={})

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertTrue(body["info"]["value"])
        self.assertTrue(body["download"]["value"])
        self.assertFalse(body["catalog"]["value"])
        self.assertEqual(body["catalog"]["reason_code"], "hidden")

    def test_public_one_modpack_stays_readable_but_not_catalog_visible(self) -> None:
        context = make_context(
            modpacks=[make_modpack(9, public=1)],
        )

        with patch.object(manager_client, "fetch_manager_context", AsyncMock(return_value=context)):
            response = self.request("POST", "/modpack/9", json={})

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertTrue(body["info"]["value"])
        self.assertFalse(body["catalog"]["value"])
        self.assertEqual(body["catalog"]["reason_code"], "hidden")
        self.assertNotIn("download", body)

    def test_mods_batch_accepts_optional_author_context(self) -> None:
        context = make_context(
            owner_id=7,
            change_authorship_mods=False,
            mods=[
                make_mod(1, owner=True),
                make_mod(2, member=True),
            ],
        )

        with patch.object(manager_client, "fetch_manager_context", AsyncMock(return_value=context)):
            response = self.request(
                "POST",
                "/mods",
                json={"mods_ids": [1, 2], "author_id": 7, "mode": False},
            )

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertFalse(body["1"]["edit"]["authors"]["value"])
        self.assertTrue(body["2"]["edit"]["authors"]["value"])

    def test_admin_check_is_explicit_and_genres_remain_admin_only(self) -> None:
        for admin in (False, True):
            with self.subTest(admin=admin), patch.object(
                manager_client, "fetch_manager_context", AsyncMock(return_value=make_context(admin=admin))
            ):
                response = self.request("GET", "/admin")
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json()["allowed"]["value"], admin)
                response = self.request("PATCH", "/genres", json={})
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json()["add"]["value"], admin)

    def test_game_routes_deny_unprivileged_account(self) -> None:
        context = make_context(admin=False)

        for method, path in (("PUT", "/game"), ("POST", "/game/5")):
            with self.subTest(path=path):
                with patch.object(
                    manager_client,
                    "fetch_manager_context",
                    AsyncMock(return_value=context),
                ):
                    response = self.request(method, path, json={})

                self.assertEqual(response.status_code, 200)
                body = response.json()
                if path == "/game":
                    self.assertFalse(body["add"]["value"])
                    self.assertEqual(body["add"]["reason_code"], "forbidden")
                    self.assertEqual(
                        body["add"]["reason"],
                        "Учетной записи недоступно добавление игр в каталог.",
                    )
                else:
                    self.assertFalse(body["edit"]["title"]["value"])
                    self.assertFalse(body["delete"]["value"])
                    self.assertEqual(
                        body["edit"]["title"]["reason"],
                        "Учетной записи недоступно редактирование игры.",
                    )
                    self.assertEqual(
                        body["delete"]["reason"],
                        "Учетной записи недоступно удаление игры.",
                    )

    def test_game_rights_are_scoped_to_role_and_game(self) -> None:
        cases = [
            (make_context(games=[AccessGameEntry(game_id=5, owner=True)]), (True, True, True)),
            (make_context(change_self_games=True, games=[AccessGameEntry(game_id=5, member=True)]), (True, False, False)),
            (make_context(change_self_games=False, games=[AccessGameEntry(game_id=5, member=True)]), (False, False, False)),
            (make_context(change_self_games=True, games=[AccessGameEntry(game_id=6, owner=True)]), (False, False, False)),
            (make_context(change_games=True, games=[AccessGameEntry(game_id=5)]), (True, False, False)),
            (make_context(change_authorship_games=True, games=[AccessGameEntry(game_id=5)]), (False, True, False)),
            (make_context(delete_games=True, games=[AccessGameEntry(game_id=5)]), (False, False, True)),
            (make_context(games=[AccessGameEntry(game_id=5, condition=1, owner=True)]), (False, False, False)),
            (make_context(authenticated=False, admin=True, games=[AccessGameEntry(game_id=5, owner=True)]), (False, False, False)),
        ]
        for context, expected in cases:
            with self.subTest(context=context):
                with patch.object(manager_client, "fetch_manager_context", AsyncMock(return_value=context)) as fetch:
                    result = self.request("POST", "/game/5", json={}).json()
                fetch.assert_awaited_once()
                self.assertEqual(fetch.await_args.kwargs["game_ids"], [5])
                self.assertEqual((result["edit"]["tags"]["value"], result["edit"]["authors"]["value"], result["delete"]["value"]), expected)

    def test_public_stub_requires_an_active_game_and_an_owner_or_admin(self) -> None:
        for rights, entry, allowed in [
            ({"admin": True}, {}, True),
            ({}, {"owner": True}, True),
            ({"change_games": True}, {"member": True}, False),
            ({"admin": True, "authenticated": False}, {"owner": True}, False),
            ({"admin": True}, {"condition": 1}, False),
        ]:
            context = make_context(games=[AccessGameEntry(game_id=5, **entry)], **rights)
            with self.subTest(rights=rights, entry=entry), patch.object(
                manager_client, "fetch_manager_context", AsyncMock(return_value=context)
            ):
                response = self.request("POST", "/game/5", json={})
                self.assertEqual(response.json()["publish_stub"]["value"], allowed)

    def test_game_creation_right_is_distinct_from_admin(self) -> None:
        contexts = [
            (make_context(publish_games=True), True),
            (make_context(publish_games=False), False),
            (make_context(publish_games=True, mute_until=datetime.datetime.now() + datetime.timedelta(hours=1)), False),
            (make_context(authenticated=False, publish_games=True), False),
        ]
        for context, expected in contexts:
            with self.subTest(context=context):
                with patch.object(manager_client, "fetch_manager_context", AsyncMock(return_value=context)):
                    result = self.request("PUT", "/game", json={}).json()
                self.assertEqual(result["add"]["value"], expected)

    def test_game_mod_moderation_is_explicit_and_revocable(self) -> None:
        cases = [
            ("mod:admin:game=1", "", (True, True, True, True)),
            ("", "", (False, False, False, False)),
            ("", "mod:admin:game=1", (False, False, False, False)),
            ("mod:admin:game=1,mod:delete:game=0", "", (True, True, True, False)),
            ("mod:admin:game=1,mod:edit:game=0", "mod:edit:any=1", (True, False, True, True)),
            ("mod:admin:game=0", "mod:edit:any=1", (False, False, False, False)),
            ("mod:admin:game=1,mod:edit:game=0,mod:authors:game=0,mod:delete:game=0", "", (False, False, False, False)),
        ]
        for game_rules, account_rules, expected in cases:
            context = make_context(permissions=account_rules, mods=[AccessModEntry(
                mod_id=10, public=2, game_permissions=game_rules
            )])
            with self.subTest(game_rules=game_rules, account_rules=account_rules):
                with patch.object(manager_client, "fetch_manager_context", AsyncMock(return_value=context)):
                    result = self.request("POST", "/mod/10", json={"author_id": 9, "mode": True}).json()
                self.assertEqual((result["info"]["value"], result["edit"]["title"]["value"],
                                  result["edit"]["authors"]["value"], result["delete"]["value"]), expected)

    def test_scoped_mod_decisions_are_the_same_for_single_and_batch(self) -> None:
        context = make_context(permissions="mod:edit:any=0", mods=[
            AccessModEntry(mod_id=10, public=2, game_permissions="mod:admin:game=1"),
            AccessModEntry(mod_id=11, public=2),
        ])
        with patch.object(manager_client, "fetch_manager_context", AsyncMock(return_value=context)):
            batch = self.request("POST", "/mods", json={"mods_ids": [10, 11]}).json()
            first = self.request("POST", "/mod/10", json={}).json()
            second = self.request("POST", "/mod/11", json={}).json()
        self.assertEqual(batch["10"], first)
        self.assertEqual(batch["11"], second)
        self.assertTrue(first["edit"]["title"]["value"])
        self.assertFalse(second["edit"]["title"]["value"])

    def test_reasons_do_not_claim_moderation_when_game_grant_is_denied(self) -> None:
        context = make_context(permissions="mod:edit:any=1", mods=[
            AccessModEntry(mod_id=10, public=0, game_permissions="mod:authors:game=0")
        ])
        with patch.object(manager_client, "fetch_manager_context", AsyncMock(return_value=context)):
            result = self.request("POST", "/mod/10", json={}).json()
        self.assertEqual(result["info"]["reason"], "Мод открыт для просмотра.")
        self.assertTrue(result["edit"]["title"]["value"])
        self.assertEqual(result["edit"]["title"]["reason"], "Эта учетная запись может редактировать мод.")

    def test_scoped_game_rule_overrides_general_rule(self) -> None:
        cases = [
            ("game:edit:any=1,game:edit:author=0", True, False),
            ("game:edit:any=0,game:edit:author=1", True, True),
            ("game:edit:any=1", True, True),
            ("game:edit:any=1", False, True),
            ("game:edit:any=1,game:edit:author=broken", True, False),
            ("game:edit:any=1,game:edit:any=0", False, False),
            ("", True, False),
        ]
        for rules, member, expected in cases:
            context = make_context(permissions=rules, games=[AccessGameEntry(game_id=5, member=member)])
            with self.subTest(rules=rules, member=member):
                with patch.object(manager_client, "fetch_manager_context", AsyncMock(return_value=context)):
                    result = self.request("POST", "/game/5", json={}).json()
                self.assertEqual(result["edit"]["tags"]["value"], expected)

    def test_profile_self_returns_cooldown_reason(self) -> None:
        now = datetime.datetime.now()
        context = make_context(
            owner_id=7,
            change_username=True,
            username_change_available_at=now + datetime.timedelta(days=10),
        )

        with patch.object(manager_client, "fetch_manager_context", AsyncMock(return_value=context)):
            response = self.request("POST", "/profile/7", json={})

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["edit"]["nickname"]["reason_code"], "cooldown")
        self.assertEqual(body["delete"]["reason_code"], "self")
        self.assertEqual(
            body["edit"]["nickname"]["reason"],
            "Смена никнейма пока недоступна: после последнего изменения действует задержка.",
        )
        self.assertEqual(body["delete"]["reason"], "Вы можете удалить свой профиль.")

    def test_profile_self_returns_password_cooldown_reason(self) -> None:
        now = datetime.datetime.now()
        context = make_context(
            owner_id=7,
            last_password_reset=now,
            password_change_available_at=now + datetime.timedelta(days=10),
        )

        with patch.object(manager_client, "fetch_manager_context", AsyncMock(return_value=context)):
            response = self.request("POST", "/profile/7", json={})

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["edit"]["password"]["reason_code"], "cooldown")
        self.assertEqual(
            body["edit"]["password"]["reason"],
            "Смена пароля пока недоступна: после последнего изменения действует задержка.",
        )

    def test_profile_self_returns_mute_reasons(self) -> None:
        now = datetime.datetime.now()
        context = make_context(
            owner_id=7,
            change_about=True,
            change_avatar=True,
            vote_for_reputation=True,
            write_comments=True,
            set_reactions=True,
            mute_until=now + datetime.timedelta(hours=1),
        )

        with patch.object(manager_client, "fetch_manager_context", AsyncMock(return_value=context)):
            response = self.request("POST", "/profile/7", json={})

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["edit"]["description"]["reason_code"], "muted")
        self.assertEqual(body["edit"]["avatar"]["reason_code"], "muted")
        self.assertEqual(body["edit"]["mute"]["reason_code"], "forbidden")
        self.assertEqual(body["edit"]["password"]["reason_code"], "muted")
        self.assertEqual(body["vote_for_reputation"]["reason_code"], "muted")
        self.assertEqual(body["write_comments"]["reason_code"], "muted")
        self.assertEqual(body["set_reactions"]["reason_code"], "muted")
        self.assertTrue(body["delete"]["value"])
        self.assertEqual(
            body["edit"]["description"]["reason"],
            "Изменение описания временно недоступно из-за мьюта.",
        )
        self.assertEqual(
            body["edit"]["avatar"]["reason"],
            "Изменение аватара временно недоступно из-за мьюта.",
        )
        self.assertEqual(
            body["edit"]["mute"]["reason"],
            "Нельзя назначить мут своему профилю.",
        )
        self.assertEqual(
            body["edit"]["password"]["reason"],
            "Смена пароля временно недоступна из-за мьюта.",
        )
        self.assertEqual(
            body["vote_for_reputation"]["reason"],
            "Голосование за репутацию временно недоступно из-за мьюта.",
        )
        self.assertEqual(
            body["write_comments"]["reason"],
            "Комментирование временно недоступно из-за мьюта.",
        )
        self.assertEqual(
            body["set_reactions"]["reason"],
            "Постановка реакций временно недоступна из-за мьюта.",
        )

    def test_profile_admin_can_manage_other_user(self) -> None:
        context = make_context(
            owner_id=1,
            admin=True,
            authenticated=True,
        )

        with patch.object(manager_client, "fetch_manager_context", AsyncMock(return_value=context)):
            response = self.request("POST", "/profile/7", json={})

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["info"]["meta"]["reason_code"], "admin")
        self.assertTrue(body["edit"]["grade"]["value"])
        self.assertTrue(body["edit"]["mute"]["value"])
        self.assertTrue(body["edit"]["rights"]["value"])
        self.assertFalse(body["delete"]["value"])

    def test_context_accepts_anonymous_requests(self) -> None:
        with patch.object(
            manager_client,
            "fetch_manager_context",
            AsyncMock(return_value=make_context()),
        ):
            response = self.client.post("/context")

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["authenticated"])


if __name__ == "__main__":
    unittest.main()
