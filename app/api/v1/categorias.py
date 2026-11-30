"""
Categorías de materiales (antes dentro de `catalogo.py`).

    GET    /categorias        Listar categorías con su conteo de materiales
    POST   /categorias        Crear categoría (sin duplicados)
    PATCH  /categorias/{id}/activo   Activar o desactivar (una categoría NO se elimina)
"""

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.api.v1.common import (
    SIN_CATEGORIA,
    exigir_staff,
    obtener_o_crear_categoria,
    ordenar,
    resolver_direccion,
    siguiente_id,
)
from app.domain.rules.inventario import normalizar_texto
from app.infrastructure.database.session import get_db
from app.models.categoria import Categoria
from app.models.inventario import Inventario

router = APIRouter(prefix="/categorias", tags=["Categorías"])


def categoria_json(c: Categoria, total_materiales: int = 0) -> dict:
    return {
        "id": c.idCategoria,
        "nombre": c.nombreCategoria,
        "descripcion": c.descripcion,
        "icono": c.icono,
        "activo": bool(c.activo),
        "total_materiales": total_materiales,
    }


@router.get("", summary="Listar categorías")
def listar_categorias(
    orden: str | None = Query(default=None, description="nombre"),
    asc: bool | None = None,
    direccion: str | None = None,
    activo: bool = Query(default=True, description="true (por defecto) solo activas; false solo desactivadas."),
    db: Session = Depends(get_db),
    _=Depends(exigir_staff),
):
    conteos = dict(
        db.execute(
            select(Inventario.categoria_idCategoria, func.count(Inventario.id)).group_by(
                Inventario.categoria_idCategoria
            )
        ).all()
    )
    consulta = ordenar(
        select(Categoria).where(Categoria.activo.is_(activo)),
        {"nombre": Categoria.nombreCategoria},
        orden,
        resolver_direccion(asc, direccion, True),
        Categoria.idCategoria,
    )
    return [categoria_json(c, conteos.get(c.idCategoria, 0)) for c in db.execute(consulta).scalars().all()]


class CategoriaIn(BaseModel):
    nombre: str = Field(min_length=1, max_length=45)
    descripcion: str | None = Field(default=None, max_length=255)
    icono: str = Field(min_length=1, max_length=45)


@router.post("", status_code=status.HTTP_201_CREATED, summary="Crear categoría")
def crear_categoria(body: CategoriaIn, db: Session = Depends(get_db), _=Depends(exigir_staff)):
    nombre = " ".join(body.nombre.split())
    # «Tornillos», «tornillos » y «TÓRNILLOS» son la misma categoría.
    clave = normalizar_texto(nombre)
    for existente in db.execute(select(Categoria)).scalars().all():
        if normalizar_texto(existente.nombreCategoria) == clave:
            if not existente.activo:
                # Estaba desactivada: crearla de nuevo la reactiva en vez de duplicarla.
                existente.activo = True
                existente.descripcion = body.descripcion
                existente.icono = body.icono
                db.commit()
                return categoria_json(existente, 0)
            raise HTTPException(status_code=409, detail=f'Ya existe una categoría llamada "{existente.nombreCategoria}".')

    categoria = Categoria(
        idCategoria=siguiente_id(db, Categoria.idCategoria),
        nombreCategoria=nombre,
        descripcion=body.descripcion,
        icono=body.icono,
    )
    db.add(categoria)
    db.commit()
    return categoria_json(categoria, 0)


class ActivoIn(BaseModel):
    activo: bool


@router.patch("/{categoria_id}/activo", summary="Activar o desactivar una categoría")
def cambiar_activo_categoria(
    categoria_id: int, body: ActivoIn, db: Session = Depends(get_db), _=Depends(exigir_staff)
):
    """
    Una categoría no se elimina: se desactiva y se puede volver a activar. Al desactivarla, en UNA
    transacción, sus materiales pasan a «Sin categoría» (así ningún material queda en una categoría
    que ya no se muestra). Si algo falla, no cambia nada.
    """
    categoria = db.get(Categoria, categoria_id)
    if categoria is None:
        raise HTTPException(status_code=404, detail="La categoría no existe.")
    if categoria.nombreCategoria == SIN_CATEGORIA and not body.activo:
        raise HTTPException(status_code=400, detail="La categoría «Sin categoría» no se puede desactivar.")
    try:
        total = 0
        if not body.activo and categoria.activo:
            destino = obtener_o_crear_categoria(db, SIN_CATEGORIA)
            total = db.execute(
                update(Inventario)
                .where(Inventario.categoria_idCategoria == categoria_id)
                .values(categoria_idCategoria=destino.idCategoria)
            ).rowcount or 0
        categoria.activo = body.activo
        db.commit()
    except Exception:
        db.rollback()
        raise
    return categoria_json(categoria, 0) | {"materiales_movidos": total}
