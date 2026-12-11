"""Optional OpenTelemetry tracing for the access API."""

import atexit
import logging
import os

logger = logging.getLogger(__name__)


def _server_request_hook(span, scope):
    if span and span.is_recording():
        from starlette.datastructures import URL
        path = str(scope.get("path", "/"))
        url = str(URL(scope=scope).replace(query=""))
        span.set_attribute("http.target", path)
        span.set_attribute("http.url", url)
        span.set_attribute("url.query", "")
        span.set_attribute("url.full", url)


def _httpx_request_hook(span, request):
    if span and span.is_recording():
        url = request.url.copy_with(query=None, fragment=None, username=None, password=None)
        span.set_attribute("http.url", str(url))
        span.set_attribute("url.full", str(url))
        span.set_attribute("url.query", "")
        span.set_attribute("http.target", url.path or "/")


async def _httpx_async_request_hook(span, request):
    _httpx_request_hook(span, request)


def setup_telemetry(app) -> bool:
    endpoint = os.environ.get("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT", "").strip()
    if endpoint:
        from open_workshop_access.trace_logging import install_trace_log_context
        install_trace_log_context()
    from open_workshop_access import otel_logging
    try:
        otel_logging.setup(
            os.environ.get("OTEL_EXPORTER_OTLP_LOGS_ENDPOINT", "").strip(),
            os.environ.get("OTEL_SERVICE_NAME", "open-workshop-access"),
            os.environ.get("OTEL_DEPLOYMENT_ENVIRONMENT", "production"),
        )
    except Exception:
        logger.exception("Could not initialize OpenTelemetry logs")
    if not endpoint:
        return False

    try:
        from opentelemetry import trace
        from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
        from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
        from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor

        provider = TracerProvider(resource=Resource.create({
            "service.name": os.environ.get("OTEL_SERVICE_NAME", "open-workshop-access"),
            "deployment.environment": os.environ.get("OTEL_DEPLOYMENT_ENVIRONMENT", "production"),
        }))
        provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=endpoint)))
        trace.set_tracer_provider(provider)
        FastAPIInstrumentor.instrument_app(app, excluded_urls="healthz", exclude_spans=["receive", "send"],
                                           server_request_hook=_server_request_hook)
        http_logger = logging.getLogger("ow.http")
        http_logger.setLevel(logging.INFO)

        @app.middleware("http")
        async def log_traced_request(request, call_next):
            try:
                response = await call_next(request)
            except Exception:
                http_logger.exception("HTTP %s %s -> 500", request.method, request.url.path)
                raise
            if trace.get_current_span().get_span_context().is_valid:
                route = request.scope.get("route")
                http_logger.info("HTTP %s %s -> %s", request.method, getattr(route, "path", "unmatched"), response.status_code)
            return response

        HTTPXClientInstrumentor().instrument(request_hook=_httpx_request_hook,
                                              async_request_hook=_httpx_async_request_hook)
        atexit.register(provider.shutdown)
        logger.info("OpenTelemetry tracing enabled for access")
        return True
    except Exception:
        logger.exception("Could not initialize OpenTelemetry tracing")
        return False
