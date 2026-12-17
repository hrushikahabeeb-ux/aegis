"""FastAPI dependency accessors for process-wide services created in the lifespan."""

from __future__ import annotations

from fastapi import Request

from app.agent.runner import AgentRunner
from app.config import Settings
from app.database import Database
from app.services.simulator_service import SimulatorService
from app.ws_manager import EventHub


def get_runner(request: Request) -> AgentRunner:
    return request.app.state.runner


def get_db(request: Request) -> Database:
    return request.app.state.db


def get_hub(request: Request) -> EventHub:
    return request.app.state.hub


def get_app_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_simulator(request: Request) -> SimulatorService:
    return request.app.state.simulator
