import os
import sys
import asyncio
from contextlib import asynccontextmanager
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

from am_identity.db.database import init_db
from am_identity.api.admin_router import router as admin_router
from am_identity.api.auth_router import router as auth_router
from am_identity.api.bff_router import router as bff_router
from am_identity.api.device_link_router import router as device_link_router
from am_identity.api.internal_router import router as internal_router
from am_identity.api.mcp_token_router import router as mcp_token_router
from am_identity.api.oauth_router import router as oauth_router
from am_identity.api.pat_router import router as pat_router
from am_identity.api.step_up_router import router as step_up_router
from am_identity.api.user_router import router as user_router
from am_identity.api.web_otp_router import router as web_otp_router
from am_identity.core.config import get_settings
from am_platform_common import LoggingMiddleware, setup_logging

# Load local .env into os.environ for background tasks
env_path = Path(__file__).resolve().parent.parent / ".env"
if env_path.exists():
    load_dotenv(dotenv_path=env_path)

settings = get_settings()
setup_logging(env=settings.app_env)

async def run_purge_scheduler():
    # Dynamically locate project root and add to sys.path
    root_dir = Path(__file__).resolve().parent.parent.parent
    sys.path.append(str(root_dir))
    
    try:
        from automation.scripts.purge_deleted_accounts import main as run_purge
    except ImportError as e:
        print(f"[BACKGROUND SCHEDULER] Could not import purge script: {e}")
        return
    
    while True:
        try:
            print("[BACKGROUND SCHEDULER] Running account purge task...")
            await run_purge()
        except Exception as e:
            print(f"[BACKGROUND SCHEDULER] Error in purge execution: {e}")
            
        await asyncio.sleep(300) # Sleep for 5 minutes

@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db()
    if settings.app_env.lower() in ("dev", "local"):
        print("[BACKGROUND SCHEDULER] Starting dev/local background purge scheduler...")
        asyncio.create_task(run_purge_scheduler())
    yield

app = FastAPI(
    title="AM Identity Service",
    version="0.1.0",
    description="Unified Keycloak-backed identity layer for AM Platform",
    lifespan=lifespan,
)

# CORS middleware for local Web UI access (port 9000 to 8080)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Strip /identity prefix from path to support local API requests matching Traefik rewriter behavior
@app.middleware("http")
async def strip_identity_prefix(request: Request, call_next):
    path = request.scope.get("path", "")
    if path.startswith("/identity"):
        request.scope["path"] = path[len("/identity"):]
    return await call_next(request)

app.add_middleware(LoggingMiddleware)


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok", "service": settings.app_name}


app.include_router(auth_router)
app.include_router(oauth_router)
app.include_router(device_link_router)
app.include_router(web_otp_router)
app.include_router(step_up_router)
app.include_router(bff_router)
app.include_router(user_router)
app.include_router(admin_router)
app.include_router(internal_router)
app.include_router(mcp_token_router)
app.include_router(pat_router)

