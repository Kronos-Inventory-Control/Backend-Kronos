"""Esquemas · modelos Pydantic que validan lo que entra y sale de la API."""

from app.schemas.auth import LoginRequest, TokenResponse
from app.schemas.user import (
    DireccionCreate,
    DireccionResponse,
    PerfilClienteCreate,
    PerfilProveedorCreate,
    UserCreate,
    UserResponse,
    UserStatusUpdate,
    UserUpdate,
)

__all__ = [
    "DireccionCreate",
    "DireccionResponse",
    "LoginRequest",
    "PerfilClienteCreate",
    "PerfilProveedorCreate",
    "TokenResponse",
    "UserCreate",
    "UserResponse",
    "UserStatusUpdate",
    "UserUpdate",
]
