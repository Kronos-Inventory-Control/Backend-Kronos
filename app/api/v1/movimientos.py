"""
Movimientos de inventario: registrar entradas y salidas de material y consultar su historial.

    POST   /movimientos/entradas   Registrar entrada (suma stock o da de alta el material)
    POST   /movimientos/salidas    Registrar salida  (descuenta stock)
    GET    /movimientos            Historial (desde, hasta, tipo, page, limit)
"""

from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import AliasChoices, BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.dependencies import get_current_user
from app.api.v1.common import (
    Paginacion,
    a_iso,
    ahora,
    buscar_material_por_nombre,
    exigir_material_activo,
    exigir_staff,
    fila_material,
    nombre_completo,
    num,
    obtener_o_crear_marca,
    obtener_o_crear_unidad,
    ordenar,
    resolver_direccion,
    siguiente_id,
)
from app.domain.rules.inventario import (
    aplicar_entrada,
    aplicar_salida,
    normalizar_texto,
    requiere_alerta,
    validar_material_nuevo,
)
from app.infrastructure.database.session import get_db
from app.models.alerta import Alerta
from app.models.categoria import Categoria
from app.models.inventario import Inventario
from app.models.movimiento import Movimiento
from app.models.usuario import Usuario

router = APIRouter(prefix="/movimientos", tags=["Movimientos"])

TIPOS = {"entrada": 1, "salida": 2}
ORDEN_MOV = {"fecha": Movimiento.fechaMovimiento, "cantidad": Movimiento.cantidad}


def movimiento_json(m: Movimiento, producto_nombre: str | None) -> dict:
    return {
        "id": m.idMovimiento,
        "producto_id": m.inventario_codInventario,
        "producto_nombre": producto_nombre,
        "tipo": "entrada" if m.tipoMovimiento == TIPOS["entrada"] else "salida",
        "cantidad": m.cantidad,
        "motivo": m.motivo,
        "responsable": m.responsable,
        "fecha": a_iso(m.fechaMovimiento),
    }


def aplicar_movimiento(
    db: Session,
    usuario: Usuario,
    producto_id: int,
    tipo: str,
    cantidad: int,
    motivo: str | None,
    responsable: str | None,
    detalle_venta_id: int | None = None,
) -> Movimiento:
    """
    Descuenta o suma stock y registra el movimiento en la MISMA transacción.
    Bloquea la fila del producto para que dos operaciones simultáneas no
    trabajen sobre el mismo stock viejo. No hace commit: lo hace quien llama.
    """
    producto = db.execute(
        select(Inventario).where(Inventario.id == producto_id).with_for_update()
    ).scalar_one_or_none()
    if producto is None:
        raise HTTPException(status_code=404, detail="El producto no existe.")

    # Reglas A1-A5 (app/domain): cantidad > 0, sin stock negativo, entradas suman, salidas restan.
    if tipo == "salida":
        producto.stock = aplicar_salida(producto.stock, cantidad, producto.nombre)
    else:
        producto.stock = aplicar_entrada(producto.stock, cantidad)

    movimiento = Movimiento(
        fechaMovimiento=ahora(),
        precioUnitario=producto.precioVenta,
        cantidad=cantidad,
        subtotal=producto.precioVenta * cantidad,
        tipoMovimiento=TIPOS[tipo],
        usuario_identificacion=usuario.identificacion,
        inventario_codInventario=producto.id,
        detalleVenta_idDetalleVenta=detalle_venta_id,
        motivo=(motivo or "")[:255],
        responsable=(responsable or nombre_completo(usuario))[:120],
    )
    db.add(movimiento)
    db.flush()
    actualizar_alertas(db, producto)
    return movimiento


def actualizar_alertas(db: Session, producto: Inventario) -> None:
    """
    Regla A9: al alcanzar el nivel mínimo se genera UNA alerta pendiente por
    producto; cuando el stock se recupera, las alertas pendientes se marcan atendidas.
    """
    pendientes = db.execute(
        select(Alerta).where(
            Alerta.inventario_codInventario == producto.id, Alerta.estado == "pendiente"
        )
    ).scalars().all()

    if requiere_alerta(producto.stock, producto.umbralMinimo):
        if not pendientes:
            mensaje = f"Stock mínimo: {producto.nombre}"
            db.add(
                Alerta(
                    idalertas=siguiente_id(db, Alerta.idalertas),
                    estado="pendiente",
                    mensaje=mensaje[:45],
                    fechaAlerta=ahora(),
                    inventario_codInventario=producto.id,
                )
            )
            db.flush()
    else:
        for alerta in pendientes:
            alerta.estado = "atendida"


# ------------------------------------------------------------------- entradas
class EntradaIn(BaseModel):
    """
    Si `nombre` ya existe (o se indica `idMaterial`) se suma al stock.
    Si no existe se da de alta como material nuevo y entonces son obligatorios
    precioUnitario, ubicacion e idCategoria.
    """

    model_config = ConfigDict(populate_by_name=True)

    id_material: int | None = Field(default=None, validation_alias=AliasChoices("idMaterial", "id_material"))
    nombre: str = Field(min_length=1, max_length=120)
    unidad: str | None = Field(default=None, max_length=45)
    marca: str | None = Field(default=None, max_length=45)
    modelo: str | None = Field(default=None, max_length=45)
    id_categoria: int | None = Field(default=None, validation_alias=AliasChoices("idCategoria", "id_categoria"))
    categoria: str | None = Field(default=None, max_length=45)  # alternativa a idCategoria: el nombre
    cantidad: int = Field(gt=0)
    precio_unitario: float | None = Field(
        default=None, ge=0, validation_alias=AliasChoices("precioUnitario", "precio_unitario")
    )
    ubicacion: str | None = Field(default=None, max_length=100)
    codigo: str | None = Field(default=None, max_length=45)
    motivo: str | None = Field(default=None, max_length=255)
    responsable: str | None = Field(default=None, max_length=120)


def _motivo_entrada(body: EntradaIn, material: Inventario) -> str:
    if body.motivo:
        return body.motivo
    partes = ["Entrada de material"]
    if body.marca:
        partes.append(f"Marca: {body.marca.strip()}")
    if body.modelo:
        partes.append(f"Modelo: {body.modelo.strip()}")
    partes.append(f"Precio unitario: ${num(material.precioVenta):,.0f}")
    if material.ubicacion:
        partes.append(f"Ubicación: {material.ubicacion}")
    return " · ".join(partes)[:255]


@router.post("/entradas", status_code=status.HTTP_201_CREATED, summary="Registrar entrada de material")
def registrar_entrada(
    body: EntradaIn,
    db: Session = Depends(get_db),
    usuario: Usuario = Depends(get_current_user),
    _=Depends(exigir_staff),
):
    """
    TODO en UNA transacción: si el material no existe se crea, se suma la
    cantidad al stock y se guarda el movimiento «entrada». Si algo falla no
    queda nada a medias (por ejemplo, un material nuevo sin su entrada).
    Si el material ya existe se conservan su precio y su ubicación.
    """
    try:
        if body.id_material is not None:
            material = db.get(Inventario, body.id_material)
            if material is None:
                raise HTTPException(status_code=404, detail="El material no existe.")
        else:
            material = buscar_material_por_nombre(db, body.nombre)
        if material is not None:
            exigir_material_activo(material)  # un material desactivado no recibe entradas

        creado = material is None
        if creado:
            categoria = None
            if body.id_categoria is not None:
                categoria = db.get(Categoria, body.id_categoria)
            elif (body.categoria or "").strip():
                clave = normalizar_texto(body.categoria)
                categoria = next(
                    (c for c in db.execute(select(Categoria)).scalars().all()
                     if normalizar_texto(c.nombreCategoria) == clave),
                    None,
                )
            # A12: precio, ubicación y categoría son obligatorios en un material nuevo.
            validar_material_nuevo(
                body.precio_unitario,
                body.ubicacion,
                categoria.idCategoria if categoria is not None else body.id_categoria,
            )
            if categoria is None:
                raise HTTPException(status_code=404, detail="La categoría no existe.")
            marca = obtener_o_crear_marca(db, (body.marca or "").strip() or "Genérica")
            unidad = obtener_o_crear_unidad(db, (body.unidad or "").strip() or "Unidad")
            material = Inventario(
                id=siguiente_id(db, Inventario.id),
                codigo=(body.codigo or "").strip(),
                nombre=" ".join(body.nombre.split()),
                stock=0,  # lo suma el movimiento, así queda registrado
                umbralMinimo=5,
                precioVenta=Decimal(str(body.precio_unitario)),
                modelo=(body.modelo or "").strip(),
                imagenProducto=None,
                ubicacion=(body.ubicacion or "").strip(),
                unidadMedida_idUnidadMedida=unidad.idUnidadVenta,
                marca_idMarca=marca.idMarca,
                categoria_idCategoria=categoria.idCategoria,
            )
            db.add(material)
            db.flush()

        movimiento = aplicar_movimiento(  # A3 + A5: suma al stock y crea el movimiento
            db, usuario, material.id, "entrada", body.cantidad,
            _motivo_entrada(body, material), body.responsable,
        )
        db.commit()
    except Exception:
        db.rollback()
        raise

    ficha = fila_material(db, material.id)
    return {
        "idMovimiento": movimiento.idMovimiento,
        "tipo": "entrada",
        "cantidad": movimiento.cantidad,
        "responsable": movimiento.responsable,
        "fecha": a_iso(movimiento.fechaMovimiento),
        "stock_actual": ficha["stock_actual"],
        "material_creado": creado,
        "material": ficha,
    }


# --------------------------------------------------------------------- salidas
class SalidaIn(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    id_material: int = Field(validation_alias=AliasChoices("idMaterial", "id_material"))
    cantidad: int = Field(gt=0)
    responsable: str | None = Field(default=None, max_length=120)
    motivo: str | None = Field(default=None, max_length=255)


@router.post("/salidas", status_code=status.HTTP_201_CREATED, summary="Registrar salida de material")
def registrar_salida(
    body: SalidaIn,
    db: Session = Depends(get_db),
    usuario: Usuario = Depends(get_current_user),
    _=Depends(exigir_staff),
):
    """
    Descuenta stock y guarda el movimiento «salida» en la misma transacción.
    La fila del material se bloquea, así dos salidas simultáneas no descuentan
    sobre el mismo stock. Si la cantidad supera lo disponible responde 409.
    El responsable por defecto es el usuario autenticado.
    """
    try:
        material = db.get(Inventario, body.id_material)
        if material is None:
            raise HTTPException(status_code=404, detail="El material no existe.")
        exigir_material_activo(material)  # un material desactivado no tiene salidas
        movimiento = aplicar_movimiento(  # A2 + A4: no supera el stock y lo descuenta
            db, usuario, body.id_material, "salida", body.cantidad,
            body.motivo or "Salida de material", body.responsable,
        )
        db.commit()
    except Exception:
        db.rollback()
        raise

    return {
        "idMovimiento": movimiento.idMovimiento,
        "tipo": "salida",
        "cantidad": movimiento.cantidad,
        "responsable": movimiento.responsable,
        "fecha": a_iso(movimiento.fechaMovimiento),
        "stock_actual": fila_material(db, body.id_material)["stock_actual"],
    }


@router.get("", summary="Historial de movimientos")
def listar_movimientos(
    response: Response,
    desde: date | None = Query(default=None, description="Fecha inicial AAAA-MM-DD."),
    hasta: date | None = Query(default=None, description="Fecha final AAAA-MM-DD."),
    tipo: Literal["entrada", "salida"] | None = None,
    orden: str | None = None,
    asc: bool | None = None,
    direccion: Literal["asc", "desc"] | None = None,
    paginacion: Paginacion = Depends(),
    db: Session = Depends(get_db),
    _=Depends(exigir_staff),
):
    """
    Historial de entradas y salidas (incluye las ventas en línea y las devoluciones).
    Las entradas y salidas nuevas se registran en POST /movimientos/entradas y
    POST /movimientos/salidas.
    """
    if desde and hasta and desde > hasta:
        raise HTTPException(status_code=422, detail="La fecha inicial no puede ser posterior a la final.")

    consulta = select(Movimiento, Inventario.nombre).join(
        Inventario, Inventario.id == Movimiento.inventario_codInventario
    )
    if tipo:
        consulta = consulta.where(Movimiento.tipoMovimiento == TIPOS[tipo])
    if desde:
        consulta = consulta.where(Movimiento.fechaMovimiento >= datetime.combine(desde, time.min))
    if hasta:  # incluye todo el día final
        consulta = consulta.where(
            Movimiento.fechaMovimiento < datetime.combine(hasta, time.min) + timedelta(days=1)
        )
    consulta = ordenar(consulta, ORDEN_MOV, orden, resolver_direccion(asc, direccion, True), Movimiento.idMovimiento)
    filas = [movimiento_json(m, nombre) for m, nombre in db.execute(consulta).all()]
    return paginacion.aplicar(filas, response)
