"""
Inventario: materiales (stock), umbral mínimo, alertas, activación y la imagen del material.

Las entradas y salidas de stock se registran en `movimientos.py`
(POST /movimientos/entradas y POST /movimientos/salidas).

    GET    /materiales                 Listar stock con búsqueda, filtros y estado
    GET    /materiales/alertas         Bajo stock y agotados (solo materiales activos)
    GET    /materiales/{id}            Ficha técnica
    PATCH  /materiales/{id}            Editar material
    PATCH  /materiales/{id}/umbral     Configurar el umbral mínimo
    PATCH  /materiales/{id}/activo     Activar o desactivar (un material NO se elimina)

    POST   /productos/{id}/imagen      Subir o reemplazar la imagen (Cloudinary)
    DELETE /productos/{id}/imagen      Quitar la imagen

Las categorías están en `categorias.py`; el catálogo público de la tienda, en
`tienda.py`. Las reglas de negocio (A1 a A12) están en `app/domain/rules/inventario.py`.
"""

from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, File, HTTPException, Query, Response, UploadFile
from pydantic import AliasChoices, BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.api.v1.common import (
    Paginacion,
    coincide_texto,
    consulta_materiales,
    exigir_staff,
    fila_material,
    material_json,
    obtener_o_crear_categoria,
    ordenar,
    resolver_direccion,
)
from app.api.v1.movimientos import actualizar_alertas
from app.domain.rules.inventario import validar_umbral
from app.infrastructure.database.session import get_db
from app.models.categoria import Categoria
from app.models.inventario import Inventario
from app.services.imagenes_service import (
    CARPETA_PRODUCTOS,
    borrar_imagen,
    leer_y_validar,
    subir_imagen,
)

router = APIRouter(tags=["Inventario"])

ORDEN_MATERIALES = {
    "codigo": Inventario.codigo,
    "nombre": Inventario.nombre,
    "stock": Inventario.stock,
    "stock_actual": Inventario.stock,
    "precio": Inventario.precioVenta,
}


# ------------------------------------------------------------------ materiales
@router.get("/materiales", summary="Listar stock con búsqueda y filtros")
def listar_materiales(
    response: Response,
    q: str | None = Query(default=None, description="Texto a buscar en cualquier dato del material."),
    id_categoria: list[int] = Query(default=[], alias="idCategoria", description="Una o varias categorías."),
    activo: bool | None = Query(default=None, description="true solo activos; false solo desactivados."),
    orden: str | None = Query(default=None, description="codigo, nombre, stock o precio."),
    asc: bool | None = None,
    direccion: Literal["asc", "desc"] | None = None,
    paginacion: Paginacion = Depends(),
    db: Session = Depends(get_db),
    _=Depends(exigir_staff),
):
    consulta = consulta_materiales()
    if activo is not None:
        consulta = consulta.where(Inventario.activo.is_(activo))
    if id_categoria:
        consulta = consulta.where(Inventario.categoria_idCategoria.in_(id_categoria))
    consulta = ordenar(consulta, ORDEN_MATERIALES, orden, resolver_direccion(asc, direccion, True), Inventario.id)

    filas = []
    for p, categoria, marca, unidad in db.execute(consulta).all():
        if coincide_texto(q, p.codigo, p.nombre, categoria, marca, p.modelo, p.ubicacion):
            filas.append(material_json(p, categoria, marca, unidad))
    return paginacion.aplicar(filas, response)


@router.get("/materiales/alertas", summary="Materiales con bajo stock o agotados")
def listar_alertas(
    estado: Literal["bajo", "agotado"] | None = Query(default=None, description="Si se omite, trae ambos."),
    db: Session = Depends(get_db),
    _=Depends(exigir_staff),
):
    # Esta ruta va ANTES de /materiales/{material_id}: si no, «alertas» se leería como un id.
    alertas = []
    for p, categoria, marca, unidad in db.execute(
        consulta_materiales().where(Inventario.activo.is_(True)).order_by(Inventario.stock.asc())
    ).all():
        ficha = material_json(p, categoria, marca, unidad)
        if ficha["estado"] in ("bajo", "agotado") and estado in (None, ficha["estado"]):
            alertas.append(ficha)
    return alertas


@router.get("/materiales/{material_id}", summary="Ficha técnica de un material")
def consultar_material(material_id: int, db: Session = Depends(get_db), _=Depends(exigir_staff)):
    return fila_material(db, material_id)


class MaterialPatch(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    codigo: str | None = Field(default=None, max_length=45)
    nombre: str | None = Field(default=None, min_length=1, max_length=120)
    categoria: str | None = Field(default=None, max_length=45)
    id_categoria: int | None = Field(default=None, validation_alias=AliasChoices("idCategoria", "id_categoria"))
    stock_actual: int | None = Field(default=None, ge=0, validation_alias=AliasChoices("stock_actual", "stock"))
    umbral_minimo: int | None = Field(default=None, ge=0, validation_alias=AliasChoices("umbral_minimo", "umbral"))
    ubicacion: str | None = Field(default=None, max_length=100)
    precio: float | None = Field(default=None, ge=0)


@router.patch("/materiales/{material_id}", summary="Editar un material")
def editar_material(
    material_id: int, body: MaterialPatch, db: Session = Depends(get_db), _=Depends(exigir_staff)
):
    material = db.get(Inventario, material_id)
    if material is None:
        raise HTTPException(status_code=404, detail="El material no existe.")

    datos = body.model_dump(exclude_unset=True)
    if datos.get("nombre"):
        material.nombre = " ".join(datos["nombre"].split())
    if "codigo" in datos:
        material.codigo = datos["codigo"] or ""
    if datos.get("stock_actual") is not None:
        material.stock = datos["stock_actual"]
    if datos.get("umbral_minimo") is not None:
        material.umbralMinimo = datos["umbral_minimo"]
    if "ubicacion" in datos:
        material.ubicacion = datos["ubicacion"]
    if datos.get("precio") is not None:
        material.precioVenta = Decimal(str(datos["precio"]))
    if datos.get("id_categoria") is not None:
        categoria = db.get(Categoria, datos["id_categoria"])
        if categoria is None:
            raise HTTPException(status_code=404, detail="La categoría no existe.")
        material.categoria_idCategoria = categoria.idCategoria
    elif datos.get("categoria"):
        material.categoria_idCategoria = obtener_o_crear_categoria(db, datos["categoria"]).idCategoria

    db.flush()
    actualizar_alertas(db, material)  # si cambió el stock o el umbral, las alertas se ajustan
    db.commit()
    return fila_material(db, material_id)


class UmbralIn(BaseModel):
    umbral: int = Field(ge=0)


@router.patch("/materiales/{material_id}/umbral", summary="Configurar el umbral mínimo")
def configurar_umbral(
    material_id: int, body: UmbralIn, db: Session = Depends(get_db), _=Depends(exigir_staff)
):
    validar_umbral(body.umbral)  # A11
    material = db.get(Inventario, material_id)
    if material is None:
        raise HTTPException(status_code=404, detail="El material no existe.")
    material.umbralMinimo = body.umbral
    db.flush()
    actualizar_alertas(db, material)
    db.commit()
    return fila_material(db, material_id)


class ActivoIn(BaseModel):
    activo: bool


@router.patch("/materiales/{material_id}/activo", summary="Activar o desactivar un material")
def cambiar_activo_material(
    material_id: int, body: ActivoIn, db: Session = Depends(get_db), _=Depends(exigir_staff)
):
    """
    Un material no se elimina: se desactiva. Conserva sus movimientos, ventas y órdenes, pero deja de
    mostrarse en la tienda, de generar alertas y de entrar en los informes. Se puede volver a activar.
    """
    material = db.get(Inventario, material_id)
    if material is None:
        raise HTTPException(status_code=404, detail="El material no existe.")
    material.activo = body.activo
    db.commit()
    return fila_material(db, material_id)


# ----------------------------------------------------------- imagen (Cloudinary)
@router.post("/productos/{producto_id}/imagen", summary="Subir o reemplazar la imagen de un material")
def subir_imagen_producto(
    producto_id: int, archivo: UploadFile = File(...),
    db: Session = Depends(get_db), _=Depends(exigir_staff),
):
    """Recibe la imagen (JPG, PNG o WebP), la sube a Cloudinary y guarda su URL en el material."""
    producto = db.get(Inventario, producto_id)
    if producto is None:
        raise HTTPException(status_code=404, detail="El material no existe.")
    contenido = leer_y_validar(archivo)
    url, public_id = subir_imagen(contenido, CARPETA_PRODUCTOS)
    anterior = producto.imagenPublicId
    producto.imagenUrl = url
    producto.imagenPublicId = public_id
    db.commit()
    borrar_imagen(anterior)  # la imagen vieja ya no se usa
    return fila_material(db, producto_id)


@router.delete("/productos/{producto_id}/imagen", summary="Quitar la imagen de un material")
def quitar_imagen_producto(producto_id: int, db: Session = Depends(get_db), _=Depends(exigir_staff)):
    producto = db.get(Inventario, producto_id)
    if producto is None:
        raise HTTPException(status_code=404, detail="El material no existe.")
    anterior = producto.imagenPublicId
    producto.imagenUrl = None
    producto.imagenPublicId = None
    db.commit()
    borrar_imagen(anterior)
    return fila_material(db, producto_id)
