"""
MAPA DE ENDPOINTS (todos cuelgan de /api/v1)

Archivo             Endpoints
------------------  ---------------------------------------------------------------
auth.py             POST /auth/login · GET /auth/me · POST /auth/logout
cuenta.py           POST /auth/register · PATCH /auth/me · POST /auth/change-password
                    POST /auth/change-email · POST /auth/confirm-email
                    POST /auth/forgot-password · POST /auth/verify-reset-code
                    POST /auth/reset-password
inventario.py       GET /materiales · GET /materiales/alertas · GET/PATCH /materiales/{id}
                    PATCH /materiales/{id}/umbral · PATCH /materiales/{id}/activo (se desactivan, no se eliminan)
                    POST/DELETE /productos/{id}/imagen
categorias.py       GET/POST /categorias · DELETE /categorias/{id}
movimientos.py      POST /movimientos/entradas · POST /movimientos/salidas
                    GET /movimientos  (desde, hasta, tipo, page, limit)
tienda.py           GET /productos (público) · POST /pedidos · GET /historial/pedidos   (cliente)
proveedores.py      GET /proveedores · GET /proveedores/{id} · POST /proveedores/registrar
                    PATCH /proveedores/{id} · PATCH /proveedores/{id}/perfil
                    PATCH /proveedores/{id}/activo (se desactivan, no se eliminan)
ordenes.py          GET/POST /ordenes-compra · GET /ordenes-compra/{oc-N | dv-N}
                    PATCH /ordenes-compra/{oc-N | dv-N}/estado
garantias.py        GET/POST /garantias · GET /garantias/{id} · GET /garantias/{id}/bitacora
                    PATCH /garantias/{id}/estado · PATCH/DELETE /garantias/{id}
reportes.py         GET /reportes/previsualizacion · POST /reportes/criticos · GET/POST /reportes
                    GET /reportes/{id}/exportacion · DELETE /reportes/{id} · GET /reportes/abastecimiento
users.py            POST/GET /users · GET/PATCH /users/{id} · PATCH /users/{id}/status   (solo SUPER_ADMIN)
(health.py)         GET /health · GET /health/ready   (fuera de /api/v1)

Utilidades compartidas (roles, ids, fechas): common.py
Documentación interactiva: http://127.0.0.1:8000/docs
"""
from fastapi import APIRouter

from app.api.v1.auth import router as auth_router
from app.api.v1.inventario import router as inventario_router
from app.api.v1.categorias import router as categorias_router
from app.api.v1.cuenta import perfiles_router
from app.api.v1.cuenta import router as cuenta_router
from app.api.v1.garantias import router as garantias_router
from app.api.v1.movimientos import router as movimientos_router
from app.api.v1.ordenes import router as ordenes_router
from app.api.v1.proveedores import router as proveedores_router
from app.api.v1.reportes import router as reportes_router
from app.api.v1.tienda import router as tienda_router
from app.api.v1.users import router as users_router

api_router = APIRouter()
api_router.include_router(auth_router)
api_router.include_router(cuenta_router)
api_router.include_router(perfiles_router)
api_router.include_router(inventario_router)
api_router.include_router(categorias_router)
api_router.include_router(tienda_router)
api_router.include_router(movimientos_router)
api_router.include_router(proveedores_router)
api_router.include_router(ordenes_router)
api_router.include_router(garantias_router)
api_router.include_router(reportes_router)
api_router.include_router(users_router)
