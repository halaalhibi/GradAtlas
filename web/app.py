"""FastAPI application factory, static/template mounting, and global structured error handlers."""

from fastapi import FastAPI

from config import AppConfig


def create_app(config: AppConfig | None = None) -> FastAPI:
    """Create and configure the FastAPI application instance with routers and global error handlers."""
    pass
