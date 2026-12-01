"""
Rutas de autenticación de Kronos Inventory Control.
"""

from datetime import datetime, timezone

import jwt
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.api.dependencies import bearer_scheme, get_current_user
from app.core.config import settings
from app.infrastructure.database.session import get_db
from app.models.direccion import Direccion
from app.models.sesion_usuario import SesionUsuario
from app.models.usuario import Usuario
from app.schemas.auth import LoginRequest, TokenResponse
from app.schemas.user import DireccionResponse, UserResponse
from app.services.auth_service import (
    AuthenticationError,
    authenticate_user,
)


router = APIRouter(prefix="/auth", tags=["Autenticación"])


@router.post("/login", response_model=TokenResponse)
def login(
    data: LoginRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    """Autentica al usuario y devuelve su token."""

    try:
        access_token, expires_in = authenticate_user(
            db=db,
            email=str(data.email),
            password=data.password,
            ip_address=request.client.host if request.client else None,
            user_agent=request.headers.get("user-agent"),
        )

        return TokenResponse(
            access_token=access_token,
            expires_in=expires_in,
        )

    except AuthenticationError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Correo electrónico o contraseña incorrectos.",
        )

    except SQLAlchemyError:
        # MySQL apagado o tablas sin migrar: se responde un error claro
        # en lugar de dejar caer la conexión.
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="No se pudo conectar con la base de datos. Verifica que MySQL esté encendido y que corriste `alembic upgrade head`.",
        )


@router.get("/me", response_model=UserResponse)
def get_my_profile(
    current_user: Usuario = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Devuelve el perfil del usuario autenticado (con su dirección)."""

    perfil = UserResponse.model_validate(current_user)

    direccion = db.get(Direccion, current_user.direccion_idDireccion)
    if direccion is not None:
        perfil.direccion = DireccionResponse.model_validate(direccion)

    return perfil


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    current_user: Usuario = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Revoca únicamente la sesión del token actual."""

    if credentials is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="No autorizado.",
        )

    try:
        payload = jwt.decode(
            credentials.credentials,
            settings.jwt_secret_key,
            algorithms=[settings.jwt_algorithm],
        )
    except jwt.InvalidTokenError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token inválido.",
        )

    session_record = db.scalar(
        select(SesionUsuario).where(
            SesionUsuario.jti == payload["jti"],
            SesionUsuario.usuario_identificacion == current_user.identificacion,
        )
    )

    if session_record is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Sesión no encontrada.",
        )

    session_record.activa = False
    session_record.fechaRevocacion = (
        datetime.now(timezone.utc).replace(tzinfo=None)
    )

    db.commit()

    return Response(status_code=status.HTTP_204_NO_CONTENT)
