"""Main FastAPI application combining Commerce API, Genie Chat, and MCP Server."""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import settings
from app.db.seed import seed_database
from app.db.session import SessionLocal
from app.mcp_server import create_mcp_asgi_app, mcp
from app.routers import auth, chat, commerce, evals


@asynccontextmanager
async def lifespan(_app: FastAPI):
    # Zero-config startup: automatically create schema & seed dataset on first launch!
    db = SessionLocal()
    try:
        summary = seed_database(db)
        print(f"[Twiggy Genie] DB ready: {summary}")
    finally:
        db.close()

    # Keep MCP Streamable HTTP session manager active for the lifetime of the server.
    async with mcp.session_manager.run():
        yield


app = FastAPI(
    title="Twiggy Genie API & MCP Server",
    description="AI food ordering backend, Streamable HTTP MCP server, and Genie agent.",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router)
app.include_router(commerce.router)
app.include_router(chat.router)
app.include_router(evals.router)
app.include_router(evals.eval_router)

# Mount authenticated remote MCP server (Streamable HTTP) at /mcp
mcp_app = create_mcp_asgi_app()
app.mount("/mcp", mcp_app)


@app.get("/")
def root():
    return {
        "name": settings.app_name,
        "status": "ok",
        "endpoints": {
            "docs": "/docs",
            "health": "/health",
            "api": "/api/v1",
            "mcp_streamable_http": "/mcp",
        },
        "gemini_mode": "gemini" if settings.gemini_api_key.strip() else "local_fallback",
    }


@app.get("/health")
def health():
    return {"status": "healthy", "service": "twiggy-genie"}
