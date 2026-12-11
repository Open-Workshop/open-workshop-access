import asyncio
import pathlib
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))

import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from open_workshop_access import telemetry


class TelemetryPrivacyTests(unittest.TestCase):
    def test_real_server_and_httpx_spans_exclude_url_secrets(self):
        exporter = InMemorySpanExporter()
        provider = TracerProvider()
        provider.add_span_processor(SimpleSpanProcessor(exporter))
        app = FastAPI()
        app.add_api_route("/callback", lambda: {"ok": True})
        FastAPIInstrumentor.instrument_app(app, tracer_provider=provider,
                                           server_request_hook=telemetry._server_request_hook,
                                           exclude_spans=["receive", "send"])

        class Backend(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.end_headers()
            def log_message(self, *_args):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Backend)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        instrumentor = HTTPXClientInstrumentor()
        instrumentor.instrument(tracer_provider=provider, request_hook=telemetry._httpx_request_hook,
                                async_request_hook=telemetry._httpx_async_request_hook)
        try:
            self.assertEqual(TestClient(app).get("/callback?token=server-secret").status_code, 200)
            url = f"http://user:password@127.0.0.1:{server.server_port}/resource?token=client-secret"
            with httpx.Client(trust_env=False) as client:
                self.assertEqual(client.get(url).status_code, 200)

            async def fetch():
                async with httpx.AsyncClient(trust_env=False) as client:
                    return (await client.get(url)).status_code

            self.assertEqual(asyncio.run(fetch()), 200)
            spans = exporter.get_finished_spans()
            server_spans = [span for span in spans if span.name.endswith("/callback")]
            client_spans = [span for span in spans if span.name == "GET"]
            self.assertEqual(len(server_spans), 1)
            self.assertEqual(len(client_spans), 2)
            for span in server_spans + client_spans:
                attributes = repr(dict(span.attributes))
                for secret in ("server-secret", "client-secret", "password"):
                    self.assertNotIn(secret, attributes)
            for span in client_spans:
                self.assertEqual(span.attributes["http.target"], "/resource")
        finally:
            instrumentor.uninstrument()
            FastAPIInstrumentor.uninstrument_app(app)
            provider.shutdown()
            server.shutdown()
            server.server_close()
            thread.join()


if __name__ == "__main__":
    unittest.main()
