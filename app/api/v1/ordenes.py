"""
Órdenes de compra.

    POST   /ordenes-compra              Generar órdenes a proveedores (una por material)
    GET    /ordenes-compra              Historial (filtrado según el rol)
    GET    /ordenes-compra/{ref}        Una orden
    PATCH  /ordenes-compra/{ref}/estado Confirmar o rechazar

El historial es una sola lista, pero en MySQL viven en dos tablas:
- `ordenesCompra`: órdenes del jefe a un proveedor (origen "interno").
- `ventas` + `detalleVentas`: compras de los clientes (origen "cliente").

Para no mezclar ids, cada fila lleva un prefijo: `oc-12` o `dv-34`.
Las compras de los clientes se crean en `tienda.py` (POST /pedidos).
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
    exigir_material_activo,
    Paginacion,
    a_iso,
    ahora,
    coincide_texto,
    es_staff,
    exigir_staff,
    nombre_completo,
    num,
    proveedor_de,
    resolver_direccion,
    siguiente_id,
)
from app.api.v1.movimientos import aplicar_movimiento
from app.domain.enums.user_role import UserRole
from app.domain.rules.usuarios import proveedor_gestiona_orden
from app.domain.rules.ordenes_compra import validar_observacion_rechazo, validar_orden
from app.infrastructure.database.session import get_db
from app.models.cliente import Cliente
from app.models.detalle_venta import DetalleVenta
from app.models.inventario import Inventario
from app.models.orden_compra import OrdenCompra
from app.models.proveedor import Proveedor
from app.models.usuario import Usuario
from app.models.venta import Venta

router = APIRouter(prefix="/ordenes-compra", tags=["Órdenes de compra"])


# ------------------------------------------------------------ consultas/json
def _consulta_oc():
    return (
        select(OrdenCompra, Inventario.nombre, Usuario)
        .join(Inventario, Inventario.id == OrdenCompra.inventario_codInventario)
        .join(Proveedor, Proveedor.idProveedor == OrdenCompra.proveedor_idProveedor)
        .join(Usuario, Usuario.identificacion == Proveedor.usuario_identificacion)
    )


def _consulta_dv():
    return (
        select(DetalleVenta, Venta, Inventario.nombre, Usuario)
        .join(Venta, Venta.idVenta == DetalleVenta.venta_idVenta)
        .join(Inventario, Inventario.id == DetalleVenta.inventario_codInventario)
        .join(Cliente, Cliente.idCliente == Venta.cliente_idCliente)
        .join(Usuario, Usuario.identificacion == Cliente.usuario_identificacion)
    )


def _json_oc(oc: OrdenCompra, producto: str, prov: Usuario) -> dict:
    return {
        "id": f"oc-{oc.idOrdenesCompra}",
        "codigo": oc.codigo,
        "producto_id": oc.inventario_codInventario,
        "producto_nombre": producto,
        "cantidad": oc.cantidad,
        "proveedor_id": oc.proveedor_idProveedor,
        "proveedor_nombre": nombre_completo(prov),
        "cliente_id": None,
        "cliente_nombre": None,
        "precio_unitario": num(oc.precioUnitario),
        "origen": "interno",
        "estado": oc.estado,
        "observacion": oc.observacion,
        "fecha": a_iso(oc.fechaOrden),
    }


def _json_dv(dv: DetalleVenta, venta: Venta, producto: str, cliente: Usuario) -> dict:
    return {
        "id": f"dv-{dv.idDetalleVenta}",
        "codigo": dv.codigo,
        "producto_id": dv.inventario_codInventario,
        "producto_nombre": producto,
        "cantidad": dv.cantidad,
        "proveedor_id": None,
        "proveedor_nombre": None,
        "cliente_id": cliente.identificacion,
        "cliente_nombre": nombre_completo(cliente),
        "precio_unitario": num(dv.precioUnitario),
        "origen": "cliente",
        "estado": dv.estado,
        "observacion": dv.observacion,
        "fecha": a_iso(venta.fechaVenta),
    }


def _fila_por_ref(db: Session, prefijo: str, numero: int) -> dict:
    if prefijo == "oc":
        fila = db.execute(_consulta_oc().where(OrdenCompra.idOrdenesCompra == numero)).first()
        if fila:
            return _json_oc(*fila)
    elif prefijo == "dv":
        fila = db.execute(_consulta_dv().where(DetalleVenta.idDetalleVenta == numero)).first()
        if fila:
            return _json_dv(*fila)
    raise HTTPException(status_code=404, detail="La orden no existe.")


def _separar_ref(ref: str) -> tuple[str, int]:
    prefijo, _, texto = ref.partition("-")
    if prefijo not in ("oc", "dv") or not texto.isdigit():
        raise HTTPException(status_code=404, detail="La orden no existe.")
    return prefijo, int(texto)


# ------------------------------------------------------------------- listar
def _puede_ver(db: Session, usuario: Usuario, fila: dict) -> bool:
    """Autorización por recurso: el rol no basta, la orden también tiene que ser suya."""
    if es_staff(usuario):
        return True
    if usuario.rol_idRol == int(UserRole.PROVEEDOR):
        propio = proveedor_de(db, usuario)
        return propio is not None and fila["origen"] == "interno" and fila["proveedor_id"] == propio.idProveedor
    if usuario.rol_idRol == int(UserRole.CLIENTE):
        return fila["origen"] == "cliente" and fila["cliente_id"] == usuario.identificacion
    return False


@router.get("", summary="Historial de órdenes (filtrado según el rol)")
def listar_ordenes(
    response: Response,
    proveedor_id: int | None = None,
    cliente_id: int | None = None,
    q: str | None = Query(default=None, description="Código, producto, proveedor o cliente."),
    estado: Literal["pendiente", "confirmada", "rechazada"] | None = None,
    orden: str | None = None,
    asc: bool = False,
    direccion: Literal["asc", "desc"] | None = None,
    paginacion: Paginacion = Depends(),
    db: Session = Depends(get_db),
    usuario: Usuario = Depends(get_current_user),
):
    incluir_oc = incluir_dv = True
    if es_staff(usuario):
        if proveedor_id is not None:
            incluir_dv = False
        if cliente_id is not None:
            incluir_oc = False
    elif usuario.rol_idRol == int(UserRole.PROVEEDOR):
        incluir_dv = False
        propio = proveedor_de(db, usuario)
        if propio is None:
            return []
        proveedor_id = propio.idProveedor  # un proveedor solo ve sus órdenes
    elif usuario.rol_idRol == int(UserRole.CLIENTE):
        incluir_oc = False
        cliente_id = usuario.identificacion  # un cliente solo ve sus pedidos
    else:
        raise HTTPException(status_code=403, detail="No tienes permiso para esta operación.")

    filas: list[tuple[datetime | None, dict]] = []
    if incluir_oc:
        consulta = _consulta_oc()
        if proveedor_id is not None:
            consulta = consulta.where(OrdenCompra.proveedor_idProveedor == proveedor_id)
        for oc, producto, prov in db.execute(consulta).all():
            filas.append((oc.fechaOrden, _json_oc(oc, producto, prov)))
    if incluir_dv:
        consulta = _consulta_dv()
        if cliente_id is not None:
            consulta = consulta.where(Usuario.identificacion == cliente_id)
        for dv, venta, producto, cliente in db.execute(consulta).all():
            filas.append((venta.fechaVenta, _json_dv(dv, venta, producto, cliente)))

    filas.sort(key=lambda par: par[0] or datetime.min, reverse=not resolver_direccion(asc, direccion, False))
    resultado = [
        fila for _, fila in filas
        if (estado is None or fila["estado"] == estado)
        and coincide_texto(q, fila["codigo"], fila["producto_nombre"], fila["proveedor_nombre"], fila["cliente_nombre"])
    ]
    return paginacion.aplicar(resultado, response)


@router.get("/{ref}", summary="Una orden por su id (oc-12 o dv-34)")
def consultar_orden(ref: str, db: Session = Depends(get_db), usuario: Usuario = Depends(get_current_user)):
    prefijo, numero = _separar_ref(ref)
    fila = _fila_por_ref(db, prefijo, numero)
    if not _puede_ver(db, usuario, fila):
        raise HTTPException(status_code=404, detail="La orden no existe.")  # no se revela que existe
    return fila


# -------------------------------------------------------------------- crear
class ItemOrdenIn(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    id_material: int = Field(validation_alias=AliasChoices("idMaterial", "id_material", "producto_id"))
    cantidad: int = Field(gt=0)
    id_proveedor: int = Field(validation_alias=AliasChoices("idProveedor", "id_proveedor", "proveedor_id"))
    precio_unitario: float | None = Field(
        default=None, ge=0, validation_alias=AliasChoices("precioUnitario", "precio_unitario")
    )
    codigo: str | None = Field(default=None, max_length=45)
    observacion: str | None = Field(default=None, max_length=255)


class OrdenesCompraIn(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    # `items` es el nombre de la plantilla; `filas` es el que mandaba el front antes.
    items: list[ItemOrdenIn] = Field(min_length=1, validation_alias=AliasChoices("items", "filas"))


def _bloquear_producto(db: Session, producto_id: int) -> Inventario:
    producto = db.execute(
        select(Inventario).where(Inventario.id == producto_id).with_for_update()
    ).scalar_one_or_none()
    if producto is None:
        raise HTTPException(status_code=404, detail="Uno de los materiales ya no existe.")
    exigir_material_activo(producto)  # desactivado: no se vende ni se pide a proveedores
    return producto


@router.post("", status_code=status.HTTP_201_CREATED, summary="Generar órdenes de compra a proveedores")
def crear_ordenes_compra(
    body: OrdenesCompraIn, db: Session = Depends(get_db), _=Depends(exigir_staff),
):
    """Una orden por material, con código único y estado «pendiente». Todo o nada."""
    referencias: list[int] = []
    codigos: set[str] = set()
    marca_tiempo = int(ahora().timestamp())
    try:
        for item in body.items:
            validar_orden(item.id_proveedor, [item.cantidad])  # C1 + C2 + C3
            proveedor = db.execute(
                select(Proveedor.idProveedor, Usuario.activo)
                .join(Usuario, Usuario.identificacion == Proveedor.usuario_identificacion)
                .where(Proveedor.idProveedor == item.id_proveedor)
            ).first()
            if proveedor is None:
                raise HTTPException(status_code=400, detail="El proveedor seleccionado no existe.")
            if not proveedor.activo:
                raise HTTPException(status_code=409, detail="El proveedor seleccionado está inactivo.")

            producto = _bloquear_producto(db, item.id_material)
            codigo = item.codigo or f"OC-{marca_tiempo}-{producto.id}"
            while codigo in codigos:  # mismo material dos veces en la misma solicitud
                codigo += "b"
            codigos.add(codigo)
            orden = OrdenCompra(
                idOrdenesCompra=siguiente_id(db, OrdenCompra.idOrdenesCompra),
                codigo=codigo[:45],
                fechaOrden=ahora(),
                cantidad=item.cantidad,
                precioUnitario=Decimal(str(item.precio_unitario if item.precio_unitario is not None else (producto.precioVenta or 0))),
                estado="pendiente",
                observacion=item.observacion,
                proveedor_idProveedor=item.id_proveedor,
                inventario_codInventario=producto.id,
            )
            db.add(orden)
            db.flush()
            referencias.append(orden.idOrdenesCompra)
        db.commit()
    except Exception:
        db.rollback()
        raise
    return [_fila_por_ref(db, "oc", numero) for numero in referencias]


# ---------------------------------------------------------------- actualizar
class EstadoOrdenIn(BaseModel):
    estado: Literal["pendiente", "confirmada", "rechazada"]
    observacion: str | None = Field(default=None, max_length=255)


@router.patch("/{ref}/estado", summary="Confirmar o rechazar una orden")
def cambiar_estado_orden(
    ref: str, body: EstadoOrdenIn,
    db: Session = Depends(get_db), usuario: Usuario = Depends(get_current_user),
):
    """
    - Orden a proveedor (oc-N): la confirma el proveedor dueño de la orden (el jefe solo puede rechazarla o
      dejarla pendiente). Al confirmarla, la cantidad pedida se SUMA al stock del material (entrada en el
      historial de movimientos). Una orden confirmada ya no cambia de estado, para no sumar dos veces.
    - Pedido de cliente (dv-N): lo gestiona el personal interno. Rechazarlo devuelve el
      material al inventario; reactivarlo lo vuelve a descontar.
    Rechazar exige una observación con el motivo.
    """
    prefijo, numero = _separar_ref(ref)
    validar_observacion_rechazo(body.estado, body.observacion)  # C7

    try:
        if prefijo == "oc":
            orden = db.get(OrdenCompra, numero)
            if orden is None:
                raise HTTPException(status_code=404, detail="La orden no existe.")
            propio = proveedor_de(db, usuario) if usuario.rol_idRol == int(UserRole.PROVEEDOR) else None
            if not (
                es_staff(usuario)
                or proveedor_gestiona_orden(propio.idProveedor if propio else None, orden.proveedor_idProveedor)
            ):  # E4
                if propio is None and not es_staff(usuario):
                    raise HTTPException(status_code=403, detail="No tienes permiso para esta operación.")
                raise HTTPException(status_code=404, detail="La orden no existe.")  # orden de otro proveedor
            anterior = orden.estado
            if anterior == "confirmada" and body.estado != "confirmada":
                raise HTTPException(
                    status_code=409,
                    detail="La orden ya fue confirmada por el proveedor y su cantidad ya está en el stock; no se puede cambiar.",
                )
            if body.estado == "confirmada" and anterior != "confirmada":
                if propio is None:
                    raise HTTPException(
                        status_code=403, detail="Solo el proveedor de la orden puede confirmarla."
                    )
                # El proveedor aceptó el pedido del jefe: la cantidad solicitada sube el stock del material.
                aplicar_movimiento(
                    db, usuario, orden.inventario_codInventario, "entrada", orden.cantidad,
                    f"Orden de compra confirmada por el proveedor · {orden.codigo}",
                    nombre_completo(usuario),
                )
            orden.estado = body.estado
            if body.observacion is not None:
                orden.observacion = body.observacion
        else:
            if not es_staff(usuario):
                raise HTTPException(status_code=403, detail="No tienes permiso para esta operación.")
            detalle = db.get(DetalleVenta, numero)
            if detalle is None:
                raise HTTPException(status_code=404, detail="La orden no existe.")
            nuevo = body.estado
            if nuevo != detalle.estado:
                if nuevo == "rechazada":
                    # Pedido rechazado: el material vuelve al inventario.
                    aplicar_movimiento(
                        db, usuario, detalle.inventario_codInventario, "entrada", detalle.cantidad,
                        f"Devolución por pedido rechazado · {detalle.codigo or detalle.idDetalleVenta}",
                        "Sistema", detalle_venta_id=detalle.idDetalleVenta,
                    )
                elif detalle.estado == "rechazada":
                    # Se reactiva un pedido rechazado: se descuenta de nuevo.
                    aplicar_movimiento(
                        db, usuario, detalle.inventario_codInventario, "salida", detalle.cantidad,
                        f"Pedido reactivado · {detalle.codigo or detalle.idDetalleVenta}",
                        "Sistema", detalle_venta_id=detalle.idDetalleVenta,
                    )
                detalle.estado = nuevo
            if body.observacion is not None:
                detalle.observacion = body.observacion
        db.commit()
    except Exception:
        db.rollback()
        raise

    return _fila_por_ref(db, prefijo, numero)
