from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import JSONResponse

from open_workshop_access import manager_client
from open_workshop_access.routers.catalog import router as catalog_router
from open_workshop_access.routers.context import router as context_router
from open_workshop_access.routers.mods import router as mods_router
from open_workshop_access.routers.modpacks import router as modpacks_router
from open_workshop_access.routers.profile import router as profile_router
from open_workshop_access.telemetry import setup_telemetry


@asynccontextmanager
async def lifespan(app: FastAPI):
    async with manager_client.create_manager_http_client() as client:
        app.state.manager_http_client = client
        yield


app = FastAPI(
    lifespan=lifespan,
    title="Open Workshop Access",
    contact={
        "name": "GitHub",
        "url": "https://github.com/Open-Workshop",
    },
    license_info={
        "name": "GPL-3.0 license",
        "identifier": "GPL-3.0",
    },
    docs_url="/",
)

setup_telemetry(app)


@app.get("/healthz", include_in_schema=False)
async def healthz() -> dict[str, str]:
    return {"status": "ok"}


@app.exception_handler(manager_client.ManagerCallbackError)
async def manager_callback_error_handler(request, exc):
    _ = request
    status_code = exc.status_code or 502
    return JSONResponse(status_code=status_code, content={"detail": str(exc)})


app.include_router(context_router)
app.include_router(mods_router)
app.include_router(modpacks_router)
app.include_router(catalog_router)
app.include_router(profile_router)
