from datetime import datetime

from app.api.v1.common import a_iso
from app.main import app

P = "/api/v1"

# Endpoints de la plantilla (matriz E-001 a E-045) más los propios del proyecto.
RUTAS_ESPERADAS = {
    # Autenticación y cuenta
    ("POST", f"{P}/auth/register"), ("POST", f"{P}/auth/login"), ("POST", f"{P}/auth/logout"),
    ("GET", f"{P}/auth/me"), ("POST", f"{P}/auth/change-password"), ("POST", f"{P}/auth/deactivate-account"),
    ("POST", f"{P}/auth/password/recovery"), ("POST", f"{P}/auth/password/verify"), ("POST", f"{P}/auth/password/reset"),
    ("PATCH", f"{P}/auth/email"), ("POST", f"{P}/auth/email/confirmation"), ("PATCH", f"{P}/perfiles/me"),
    # (nombres anteriores que usa el front y siguen vigentes)
    ("PATCH", f"{P}/auth/me"), ("POST", f"{P}/auth/change-email"), ("POST", f"{P}/auth/confirm-email"),
    ("POST", f"{P}/auth/forgot-password"), ("POST", f"{P}/auth/verify-reset-code"), ("POST", f"{P}/auth/reset-password"),
    # Inventario
    ("POST", f"{P}/movimientos/entradas"), ("POST", f"{P}/movimientos/salidas"),
    ("GET", f"{P}/materiales"), ("GET", f"{P}/materiales/alertas"),
    ("GET", f"{P}/materiales/{{material_id}}"), ("PATCH", f"{P}/materiales/{{material_id}}"),
    ("PATCH", f"{P}/materiales/{{material_id}}/activo"), ("PATCH", f"{P}/materiales/{{material_id}}/umbral"),
    ("POST", f"{P}/productos/{{producto_id}}/imagen"), ("DELETE", f"{P}/productos/{{producto_id}}/imagen"),
    ("GET", f"{P}/movimientos"),
    # Categorías
    ("GET", f"{P}/categorias"), ("POST", f"{P}/categorias"), ("PATCH", f"{P}/categorias/{{categoria_id}}/activo"),
    # Tienda (cliente)
    ("GET", f"{P}/productos"), ("POST", f"{P}/pedidos"), ("GET", f"{P}/historial/pedidos"),
    # Proveedores
    ("GET", f"{P}/proveedores"), ("GET", f"{P}/proveedores/{{proveedor_id}}"), ("POST", f"{P}/proveedores/registrar"),
    ("PATCH", f"{P}/proveedores/{{proveedor_id}}"), ("PATCH", f"{P}/proveedores/{{proveedor_id}}/activo"),
    ("PATCH", f"{P}/proveedores/{{proveedor_id}}/perfil"),
    # Órdenes de compra
    ("GET", f"{P}/ordenes-compra"), ("POST", f"{P}/ordenes-compra"), ("GET", f"{P}/ordenes-compra/{{ref}}"),
    ("PATCH", f"{P}/ordenes-compra/{{ref}}/estado"),
    # Garantías
    ("GET", f"{P}/garantias"), ("POST", f"{P}/garantias"), ("GET", f"{P}/garantias/{{garantia_id}}"),
    ("GET", f"{P}/garantias/{{garantia_id}}/bitacora"), ("PATCH", f"{P}/garantias/{{garantia_id}}/estado"),
    ("PATCH", f"{P}/garantias/{{garantia_id}}"), ("PATCH", f"{P}/garantias/{{garantia_id}}/activo"),
    ("POST", f"{P}/garantias/{{garantia_id}}/evidencia"),
    # Reportes
    ("GET", f"{P}/reportes/previsualizacion"), ("POST", f"{P}/reportes/criticos"), ("POST", f"{P}/reportes"),
    ("GET", f"{P}/reportes"), ("GET", f"{P}/reportes/{{reporte_id}}/exportacion"),
    ("DELETE", f"{P}/reportes/{{reporte_id}}"), ("GET", f"{P}/reportes/abastecimiento"),
    # Usuarios (solo SUPER_ADMIN)
    ("POST", f"{P}/users"), ("GET", f"{P}/users"), ("GET", f"{P}/users/{{identificacion}}"),
    ("PATCH", f"{P}/users/{{identificacion}}"), ("PATCH", f"{P}/users/{{identificacion}}/status"),
}

# Rutas que se retiraron al separar entradas/salidas, inventario y categorías.
RUTAS_RETIRADAS = {
    ("POST", f"{P}/movimientos"),
    ("POST", f"{P}/productos"), ("PATCH", f"{P}/productos/{{producto_id}}"), ("DELETE", f"{P}/productos/{{producto_id}}"),
    ("POST", f"{P}/categorias/eliminar"),
    ("PATCH", f"{P}/ordenes-compra/{{ref}}"),
    ("POST", f"{P}/proveedores"),
    # Las entradas y salidas pasaron de /inventario a /movimientos.
    ("POST", f"{P}/inventario/entradas"), ("POST", f"{P}/inventario/salidas"),
    # Materiales y proveedores ya no se eliminan: se activan o desactivan (PATCH .../activo).
    ("DELETE", f"{P}/materiales/{{material_id}}"), ("DELETE", f"{P}/proveedores/{{proveedor_id}}"),
    # Categorías y garantías tampoco se eliminan: se desactivan (PATCH .../activo).
    ("DELETE", f"{P}/categorias/{{categoria_id}}"), ("DELETE", f"{P}/garantias/{{garantia_id}}"),
}


def _rutas_registradas():
    # Se lee del esquema OpenAPI (app.routes cambia según la versión de FastAPI).
    return {
        (metodo.upper(), ruta)
        for ruta, operaciones in app.openapi()["paths"].items()
        for metodo in operaciones
    }


def test_estan_registrados_todos_los_endpoints_de_la_migracion():
    faltantes = RUTAS_ESPERADAS - _rutas_registradas()
    assert not faltantes, f"Faltan rutas: {sorted(faltantes)}"


def test_no_quedan_rutas_retiradas():
    sobran = RUTAS_RETIRADAS & _rutas_registradas()
    assert not sobran, f"Rutas que ya no deberían existir: {sorted(sobran)}"


def test_fechas_se_serializan_en_utc():
    assert a_iso(datetime(2026, 11, 17, 12, 30)) == "2026-11-17T12:30:00Z"
    assert a_iso(None) is None
