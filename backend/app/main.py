import os
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from backend.app.config import get_settings
from backend.app.persistence import SessionRepository
from backend.app.routes.assistant import router as assistant_router
from backend.app.routes.code import router as code_router
from backend.app.routes.executions import router as executions_router
from backend.app.routes.inspection import router as inspection_router
from backend.app.routes.maintenance import router as maintenance_router
from backend.app.routes.scope import router as scope_router
from backend.app.routes.sessions import router as sessions_router
from backend.app.routes.usage import router as usage_router
from backend.app.routes.versions import router as versions_router
from runner.main import InspectionRunner


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.inspection_runner = InspectionRunner()
    app.state.repository = SessionRepository(get_settings().database_path)

    try:
        yield
    finally:
        await app.state.inspection_runner.close()
        app.state.repository.close()


app = FastAPI(title="Web Testing Assistant", lifespan=lifespan)

frontend_origins = os.environ.get(
    "FRONTEND_ORIGINS",
    "http://localhost:5173,http://127.0.0.1:5173",
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[origin.strip() for origin in frontend_origins.split(",") if origin.strip()],
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
)

app.include_router(sessions_router)
app.include_router(inspection_router)
app.include_router(scope_router)
app.include_router(usage_router)
app.include_router(assistant_router)

app.include_router(code_router)
app.include_router(executions_router)
app.include_router(maintenance_router)
app.include_router(versions_router)
