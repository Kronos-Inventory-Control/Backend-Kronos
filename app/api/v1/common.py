"""
Utilidades compartidas por los routers de Kronos.

Las respuestas de la API mantienen los mismos nombres de campo que el
frontend ya usaba (stock_actual, umbral_minimo, proveedor_nombre...), para
que las pantallas no tengan que conocer los nombres de columna de MySQL.
"""

from datetime import datetime, timezone
from decimal import Decimal

from fastapi import Depends, HTTPException, Query, Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.dependencies import get_current_user
from app.domain.enums.user_role import UserRole
from app.domain.rules.inventario import calcular_estado_stock, calcular_valor_inventario, normalizar_texto
from app.models.categoria import Categoria
from app.models.cliente import Cliente
from app.models.inventario import Inventario
from app.models.marca import Marca
from app.models.proveedor import Proveedor
from app.models.unidad_venta import UnidadVenta
from app.models.usuario import Usuario
from app.repositories.user_repository import UserRepository
from app.services.imagenes_service import url_optimizada

SIN_CATEGORIA = "Sin categoría"
ESTADOS_ORDEN = ("pendiente", "confirmada", "rechazada")
ROLES_STAFF = (UserRole.JEFE, UserRole.EMPLEADO, UserRole.SUPER_ADMIN)


def ahora() -> datetime:
    """Fecha actual en UTC sin zona horaria (como las columnas DateTime)."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def a_iso(valor: datetime | None) -> str | None:
    """Fecha en ISO 8601 con 'Z' para que el navegador la convierta a su hora local."""
    if valor is None:
        return None
    return valor.replace(tzinfo=timezone.utc).isoformat().replace("+00:00", "Z")


def num(valor: Decimal | int | float | None) -> float | None:
    return float(valor) if valor is not None else None


def exigir_roles(*roles: UserRole):
    """Dependencia: deja pasar solo a los roles indicados."""
    permitidos = {int(r) for r in roles}

    def dependencia(usuario: Usuario = Depends(get_current_user)) -> Usuario:
        if usuario.rol_idRol not in permitidos:
            raise HTTPException(status_code=403, detail="No tienes permiso para esta operación.")
        return usuario

    return dependencia


exigir_staff = exigir_roles(*ROLES_STAFF)


def es_staff(usuario: Usuario) -> bool:
    return usuario.rol_idRol in {int(r) for r in ROLES_STAFF}


def siguiente_id(db: Session, columna) -> int:
    """
    Siguiente id para tablas cuya clave primaria no es AUTO_INCREMENT.
    Bloquea el final del índice para que dos peticiones simultáneas no
    obtengan el mismo número.
    """
    maximo = db.execute(select(func.max(columna)).with_for_update()).scalar()
    return int(maximo or 0) + 1


def nombre_completo(usuario: Usuario | None) -> str:
    if usuario is None:
        return ""
    return f"{usuario.nombre} {usuario.apellidos}".strip()


def obtener_o_crear_categoria(db: Session, nombre: str) -> Categoria:
    nombre = nombre.strip()
    categoria = db.execute(
        select(Categoria).where(Categoria.nombreCategoria == nombre)
    ).scalars().first()
    if categoria is None:
        categoria = Categoria(idCategoria=siguiente_id(db, Categoria.idCategoria), nombreCategoria=nombre)
        db.add(categoria)
        db.flush()
    elif not categoria.activo:
        categoria.activo = True  # se usó por nombre una categoría desactivada: vuelve a estar activa
        db.flush()
    return categoria


def obtener_o_crear_marca(db: Session, nombre: str = "Genérica") -> Marca:
    marca = db.execute(select(Marca).where(Marca.nombreMarca == nombre)).scalars().first()
    if marca is None:
        marca = Marca(nombreMarca=nombre)
        db.add(marca)
        db.flush()
    return marca


def obtener_o_crear_unidad(db: Session, nombre: str = "Unidad") -> UnidadVenta:
    unidad = db.execute(
        select(UnidadVenta).where(UnidadVenta.nombreUnidadMedida == nombre)
    ).scalars().first()
    if unidad is None:
        unidad = UnidadVenta(
            idUnidadVenta=siguiente_id(db, UnidadVenta.idUnidadVenta), nombreUnidadMedida=nombre
        )
        db.add(unidad)
        db.flush()
    return unidad


def obtener_o_crear_cliente(db: Session, usuario: Usuario) -> Cliente:
    cliente = db.execute(
        select(Cliente).where(Cliente.usuario_identificacion == usuario.identificacion)
    ).scalars().first()
    if cliente is None:
        cliente = Cliente(carritoActivo=False, usuario_identificacion=usuario.identificacion)
        db.add(cliente)
        db.flush()
    return cliente


def ordenar(consulta, columnas: dict, orden: str | None, asc: bool, defecto):
    """Aplica ORDER BY usando solo columnas permitidas (evita ordenar por texto libre)."""
    columna = columnas.get(orden or "", defecto)
    return consulta.order_by(columna.asc() if asc else columna.desc())


def siguiente_identificacion(db: Session) -> int:
    """Identificación (cédula/NIT interno) para usuarios creados desde la app."""
    return UserRepository.next_identificacion(db)


def proveedor_de(db: Session, usuario: Usuario) -> Proveedor | None:
    """Ficha de proveedor vinculada al usuario (si su rol es proveedor)."""
    return db.execute(
        select(Proveedor).where(Proveedor.usuario_identificacion == usuario.identificacion)
    ).scalars().first()


# ---------------------------------------------------------------- paginación
class Paginacion:
    """
    Paginación opcional (?page=2&limit=5).

    Sin page ni limit se devuelve la lista completa (así las pantallas que
    paginan por su cuenta siguen funcionando). Con alguno de los dos se corta
    la lista (por defecto, página 1 y 5 registros) y se informa el total en la
    cabecera X-Total-Count.
    """

    def __init__(
        self,
        page: int | None = Query(default=None, ge=1, description="Número de página; por defecto 1."),
        limit: int | None = Query(default=None, ge=1, le=200, description="Registros por página; por defecto 5."),
    ):
        self.page = page
        self.limit = limit

    def aplicar(self, filas: list, response: Response) -> list:
        response.headers["X-Total-Count"] = str(len(filas))
        if self.page is None and self.limit is None:
            return filas
        limite = self.limit or 5
        pagina = self.page or 1
        response.headers["X-Page"] = str(pagina)
        response.headers["X-Limit"] = str(limite)
        return filas[(pagina - 1) * limite : pagina * limite]


def resolver_direccion(asc: bool | None, direccion: str | None, por_defecto: bool = True) -> bool:
    """`direccion=asc|desc` (plantilla) tiene prioridad sobre `asc=true|false` (pantallas)."""
    if direccion is not None:
        return direccion.strip().lower() != "desc"
    return por_defecto if asc is None else asc


def coincide_texto(busqueda: str | None, *campos) -> bool:
    """Búsqueda sin mayúsculas ni tildes en cualquiera de los campos."""
    clave = normalizar_texto(busqueda)
    if not clave:
        return True
    return any(clave in normalizar_texto(c) for c in campos)


# ------------------------------------------------------- materiales (compartido)
# Lo usan inventario.py (stock) y movimientos.py (entradas y salidas).
def consulta_materiales():
    return (
        select(Inventario, Categoria.nombreCategoria, Marca.nombreMarca, UnidadVenta.nombreUnidadMedida)
        .join(Categoria, Categoria.idCategoria == Inventario.categoria_idCategoria)
        .join(Marca, Marca.idMarca == Inventario.marca_idMarca)
        .join(UnidadVenta, UnidadVenta.idUnidadVenta == Inventario.unidadMedida_idUnidadMedida)
    )


def material_json(p: Inventario, categoria: str | None, marca: str | None, unidad: str | None) -> dict:
    """Ficha del material. `estado` y `valor_total` se calculan con el stock y el precio (no se guardan)."""
    return {
        "id": p.id,
        "codigo": p.codigo,
        "nombre": p.nombre,
        "categoria": categoria,
        "categoria_id": p.categoria_idCategoria,
        "marca": marca,
        "modelo": p.modelo,
        "unidad": unidad,
        "stock_actual": p.stock,
        "umbral_minimo": p.umbralMinimo,
        "ubicacion": p.ubicacion,
        "precio": num(p.precioVenta),
        # Funciones del esquema anterior: ObtenerEstadoInv y fn_calcular_valor_total_inventario.
        "estado": calcular_estado_stock(p.stock, p.umbralMinimo).value,  # disponible | bajo | agotado
        "valor_total": num(calcular_valor_inventario(p.stock, p.precioVenta)),
        "activo": bool(p.activo),
        "imagen_url": url_optimizada(p.imagenUrl, 800),
        "imagen_miniatura": url_optimizada(p.imagenUrl, 320),
    }


def fila_material(db: Session, material_id: int) -> dict:
    fila = db.execute(consulta_materiales().where(Inventario.id == material_id)).first()
    if fila is None:
        raise HTTPException(status_code=404, detail="El material no existe.")
    return material_json(*fila)


def buscar_material_por_nombre(db: Session, nombre: str) -> Inventario | None:
    """A10: un material existente se reconoce ignorando mayúsculas, tildes y espacios."""
    clave = normalizar_texto(nombre)
    for material in db.execute(select(Inventario)).scalars().all():
        if normalizar_texto(material.nombre) == clave:
            return material
    return None


def exigir_material_activo(material: Inventario) -> None:
    """Un material desactivado no recibe entradas, salidas ni ventas hasta que se vuelva a activar."""
    if not material.activo:
        raise HTTPException(
            status_code=409,
            detail=f"El material «{material.nombre}» está desactivado. Actívalo para operar con él.",
        )
