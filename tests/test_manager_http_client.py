from __future__ import annotations

import asyncio
import pathlib
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import httpx

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))
from open_workshop_access import manager_client
from open_workshop_access.app import app


class ManagerHttpClientTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.connections = 0
        self.requests = []
        self.handlers = set()
        self.server = await asyncio.start_server(self.handle_connection, "127.0.0.1", 0)
        port = self.server.sockets[0].getsockname()[1]
        self.url_patch = patch.object(manager_client.config, "MANAGER_URL", f"http://127.0.0.1:{port}")
        self.url_patch.start()
        self.token_patch = patch.object(manager_client.config, "ACCESS_CALLBACK_TOKEN", "test-token")
        self.token_patch.start()
        self.client = manager_client.create_manager_http_client()
        self.app = SimpleNamespace(state=SimpleNamespace(manager_http_client=self.client))

    async def asyncTearDown(self):
        await self.client.aclose()
        self.server.close()
        await self.server.wait_closed()
        if self.handlers:
            await asyncio.gather(*self.handlers)
        self.url_patch.stop()
        self.token_patch.stop()

    async def handle_connection(self, reader, writer):
        task = asyncio.current_task()
        self.handlers.add(task)
        self.connections += 1
        try:
            while True:
                try:
                    header = await reader.readuntil(b"\r\n\r\n")
                except (asyncio.IncompleteReadError, ConnectionError):
                    break
                lines = header.decode("latin-1").split("\r\n")
                headers = dict(line.split(": ", 1) for line in lines[1:] if ": " in line)
                length = int(headers.get("Content-Length", "0"))
                body = await reader.readexactly(length)
                self.requests.append((headers, body))
                should_close = headers.get("Cookie", "") == "accessToken=close"
                response_body = b'{"authenticated": true, "owner_id": 7}'
                response = (
                    b"HTTP/1.1 200 OK\r\n"
                    b"Content-Type: application/json\r\n"
                    b"Set-Cookie: accessToken=from-manager; Path=/\r\n"
                    + f"Content-Length: {len(response_body)}\r\n".encode()
                    + (b"Connection: close\r\n" if should_close else b"")
                    + b"\r\n" + response_body
                )
                writer.write(response)
                await writer.drain()
                if should_close:
                    break
        finally:
            writer.close()
            await writer.wait_closed()
            self.handlers.discard(task)

    async def callback(self, cookies, mod_ids=None):
        request = SimpleNamespace(cookies=cookies, app=self.app)
        return await manager_client._request_manager_context(
            request, normalized_mod_ids=mod_ids or [], normalized_modpack_ids=[]
        )

    async def test_reuses_connection_and_does_not_persist_response_cookies(self):
        first = await self.callback({"accessToken": "first", "refreshToken": "refresh"}, [4])
        second = await self.callback({"accessToken": "second"})
        anonymous = await self.callback({})
        self.assertEqual([first.owner_id, second.owner_id, anonymous.owner_id], [7, 7, 7])
        self.assertEqual(self.connections, 1)
        self.assertEqual(self.requests[0][0]["Cookie"], "accessToken=first; refreshToken=refresh")
        self.assertEqual(self.requests[0][0]["Authorization"], "Bearer test-token")
        self.assertEqual(self.requests[1][0]["Cookie"], "accessToken=second")
        self.assertNotIn("Cookie", self.requests[2][0])
        self.assertEqual(len(self.client.cookies), 0)
        self.assertIn(b'"mods_ids":[4]', self.requests[0][1])

    async def test_concurrent_users_never_share_cookies(self):
        await asyncio.gather(*(self.callback({"accessToken": f"user{i}"}) for i in range(20)))
        actual = {headers.get("Cookie") for headers, _ in self.requests}
        self.assertEqual(actual, {f"accessToken=user{i}" for i in range(20)})
        self.assertEqual(len(self.client.cookies), 0)

    async def test_reconnects_when_server_closes_idle_connection(self):
        await self.callback({"accessToken": "close"})
        await self.callback({"accessToken": "next"})
        self.assertEqual(self.connections, 2)
        self.assertEqual(self.requests[-1][0]["Cookie"], "accessToken=next")

    async def test_timeout_is_still_reported_as_gateway_timeout(self):
        with patch.object(self.client, "send", AsyncMock(side_effect=httpx.ReadTimeout("timeout"))):
            with self.assertRaises(manager_client.ManagerCallbackError) as raised:
                await self.callback({})
        self.assertEqual(raised.exception.status_code, 504)


class ManagerClientLifespanTests(unittest.IsolatedAsyncioTestCase):
    async def test_client_is_closed_on_shutdown(self):
        async with app.router.lifespan_context(app):
            client = app.state.manager_http_client
            self.assertIsInstance(client, httpx.AsyncClient)
            self.assertFalse(client.is_closed)
        self.assertTrue(client.is_closed)


if __name__ == "__main__":
    unittest.main()
