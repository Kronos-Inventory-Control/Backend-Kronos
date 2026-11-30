"""
Tienda: catálogo público y compras de los clientes.

    GET   /productos       Catálogo de la tienda (público, solo datos públicos)
    POST  /pedidos         Confirmar compra (rol cliente)
    GET   /historial/pedidos  Mis pedidos (rol cliente); también responde en /pedidos/mios

El stock interno (umbral, ubicación, estado) está en `inventario.py` y solo lo
ve el personal. Cada producto del carrito genera un pedido «PED-xxxxxx-n».
"""

from datetime import datetime
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import AliasChoices, BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.dependencies import get_current_user
from app.api.v1.common import (
    Paginacion,
    ahora,
    coincide_texto,
    nombre_completo,
    num,
    obtener_o_crear_cliente,
    ordenar,
    resolver_direccion,
)
from app.api.v1.movimientos import aplicar_movimiento
from app.api.v1.ordenes import _bloquear_producto, _consulta_dv, _fila_por_ref, _json_dv
from app.domain.enums.user_role import UserRole
from app.domain.rules.ventas import calcular_subtotal, validar_linea_venta, validar_venta
from app.infrastructure.database.session import get_db
from app.models.categoria import Categoria
from app.models.detalle_venta import DetalleVenta
from app.models.inventario import Inventario
from app.models.usuario import Usuario
from app.models.venta import Venta
from app.domain.rules.inventario import calcular_estado_stock
from app.services.imagenes_service import url_optimizada

router = APIRouter(tags=["Tienda"])

ORDEN_PRODUCTOS = {
    "nombre": Inventario.nombre,
    "codigo": Inventario.codigo,
    "stock_actual": Inventario.stock,
    "precio": Inventario.precioVenta,
}


def producto_publico_json(p: Inventario, categoria: str | None) -> dict:
    """Solo lo que necesita la tienda: nada de umbral ni de ubicación en bodega."""
    return {
        "id": p.id,
        "codigo": p.codigo,
        "nombre": p.nombre,
        "categoria": categoria,
        "stock_actual": p.stock,
        "precio": num(p.precioVenta),
        "estado": calcular_estado_stock(p.stock, p.umbralMinimo).value,
        "imagen_url": url_optimizada(p.imagenUrl, 800),
        "imagen_miniatura": url_optimizada(p.imagenUrl, 320),
    }


@router.get("/productos", summary="Catálogo de la tienda (público)")
def listar_productos(
    response: Response,
    q: str | None = Query(default=None, description="Nombre del producto."),
    orden: str | None = None,
    asc: bool | None = None,
    direccion: Literal["asc", "desc"] | None = None,
    paginacion: Paginacion = Depends(),
    db: Session = Depends(get_db),
):
    """
    Sin autenticación. El filtro «ofertas / destacados» de la plantilla aún no
    existe: el modelo no guarda esos datos (queda pendiente).
    """
    consulta = (
        select(Inventario, Categoria.nombreCategoria)
        .join(Categoria, Categoria.idCategoria == Inventario.categoria_idCategoria)
        .where(Inventario.activo.is_(True))  # los materiales desactivados no se muestran en la tienda
    )
    consulta = ordenar(consulta, ORDEN_PRODUCTOS, orden, resolver_direccion(asc, direccion, True), Inventario.id)
    filas = [
        producto_publico_json(p, categoria)
        for p, categoria in db.execute(consulta).all()
        if coincide_texto(q, p.nombre)
    ]
    return paginacion.aplicar(filas, response)


# -------------------------------------------------------------------- pedidos
class ItemPedidoIn(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    id_producto: int = Field(validation_alias=AliasChoices("idProducto", "id_producto"))
    cantidad: int = Field(gt=0)


class PedidoIn(BaseModel):
    items: list[ItemPedidoIn] = Field(min_length=1)


@router.post("/pedidos", status_code=status.HTTP_201_CREATED, summary="Confirmar compra")
def confirmar_compra(
    body: PedidoIn, db: Session = Depends(get_db), usuario: Usuario = Depends(get_current_user),
):
    """
    Una compra = una venta con un pedido por producto, todo en UNA transacción:
    cada pedido descuenta el stock (movimiento «salida»). Si un producto no
    alcanza, no se crea nada. El precio lo pone el servidor, no el navegador.
    """
    if usuario.rol_idRol != int(UserRole.CLIENTE):
        raise HTTPException(
            status_code=403,
            detail="Esta cuenta no está habilitada para compras. Usa una cuenta de cliente.",
        )

    referencias: list[int] = []
    base = f"PED-{str(int(ahora().timestamp()))[-6:]}"
    try:
        cliente = obtener_o_crear_cliente(db, usuario)
        validar_venta(len(body.items), cliente.idCliente)  # B3 + B6
        venta = Venta(
            descuento=Decimal("0"),
            fechaVenta=ahora(),
            estado="pendiente",
            totalVenta=Decimal("0"),
            comprobantePago="",
            metodoPago="Por definir",
            cliente_idCliente=cliente.idCliente,
        )
        db.add(venta)
        db.flush()

        total = Decimal("0")
        for indice, item in enumerate(body.items, start=1):
            producto = _bloquear_producto(db, item.id_producto)
            precio = producto.precioVenta
            # B1 + B2 + B4 (y A6): cantidad > 0, precio >= 0, hay stock y no está agotado.
            validar_linea_venta(item.cantidad, precio, producto.stock, producto.nombre)
            subtotal = calcular_subtotal(item.cantidad, precio)  # función CalcularSubtotal
            total += subtotal
            detalle = DetalleVenta(
                subTotal=subtotal,
                cantidad=item.cantidad,
                precioUnitario=precio,
                venta_idVenta=venta.idVenta,
                inventario_codInventario=producto.id,
                codigo=f"{base}-{indice}",
                estado="pendiente",
            )
            db.add(detalle)
            db.flush()
            aplicar_movimiento(
                db, usuario, producto.id, "salida", item.cantidad,
                f"Venta en línea · Pedido {detalle.codigo} · {producto.nombre}",
                f"Cliente: {nombre_completo(usuario) or 'sin nombre'}",
                detalle_venta_id=detalle.idDetalleVenta,
            )
            referencias.append(detalle.idDetalleVenta)
        venta.totalVenta = total
        db.commit()
    except Exception:
        db.rollback()
        raise
    return [_fila_por_ref(db, "dv", numero) for numero in referencias]


@router.get("/historial/pedidos", summary="Mis pedidos")
@router.get("/pedidos/mios", include_in_schema=False)  # nombre alterno de la plantilla (sección 8)
def mis_pedidos(
    response: Response,
    orden: str | None = None,
    asc: bool = False,
    direccion: Literal["asc", "desc"] | None = None,
    paginacion: Paginacion = Depends(),
    db: Session = Depends(get_db),
    usuario: Usuario = Depends(get_current_user),
):
    """Solo los pedidos del cliente autenticado (el rol no basta: también tienen que ser suyos)."""
    if usuario.rol_idRol != int(UserRole.CLIENTE):
        raise HTTPException(status_code=403, detail="No tienes permiso para esta operación.")
    consulta = _consulta_dv().where(Usuario.identificacion == usuario.identificacion)
    filas: list[tuple[datetime | None, dict]] = [
        (venta.fechaVenta, _json_dv(dv, venta, producto, cliente))
        for dv, venta, producto, cliente in db.execute(consulta).all()
    ]
    filas.sort(key=lambda par: par[0] or datetime.min, reverse=not resolver_direccion(asc, direccion, False))
    return paginacion.aplicar([fila for _, fila in filas], response)
