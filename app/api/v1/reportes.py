"""
Reportes.

    GET    /reportes/previsualizacion      Vista previa de un reporte (sin guardarlo)
    POST   /reportes/criticos              Generar y guardar el reporte de materiales críticos
    POST   /reportes                       Guardar un reporte en el historial
    GET    /reportes                       Historial (page, limit)
    GET    /reportes/{id}/exportacion      Exportar un reporte guardado a CSV o PDF
    DELETE /reportes/{id}                  Eliminar un reporte del historial
    GET    /reportes/abastecimiento        Informe de abastecimiento en PDF o Excel (tiempo real)
"""

import csv
import io
import json
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import AliasChoices, BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.v1.common import Paginacion, a_iso, exigir_staff, nombre_completo, num, ordenar, resolver_direccion
from app.domain.enums.estados import EstadoStock
from app.domain.exceptions import ReglaDeNegocioError
from app.domain.rules.inventario import calcular_estado_stock, calcular_valor_inventario, normalizar_texto
from app.infrastructure.database.session import get_db
from app.models.categoria import Categoria
from app.models.inventario import Inventario
from app.models.movimiento import Movimiento
from app.models.reporte_generado import ReporteGenerado
from app.models.usuario import Usuario
from app.services.informes_service import (
    FilaAbastecimiento,
    generar_pdf_abastecimiento,
    generar_pdf_tabla,
    generar_xlsx_abastecimiento,
)

router = APIRouter(prefix="/reportes", tags=["Reportes"])


def reporte_json(r: ReporteGenerado) -> dict:
    try:
        filtros = json.loads(r.filtros) if r.filtros else {}
    except ValueError:
        filtros = {}
    return {
        "id": r.idReporte,
        "tipo": r.tipo,
        "categoria": r.categoria,
        "cantidad": r.cantidad,
        "filtros": filtros,
        "valor_total": num(r.valorTotal),
        "fecha": a_iso(r.fecha),
    }


class ReporteIn(BaseModel):
    tipo: str = Field(min_length=1, max_length=80)
    categoria: str | None = Field(default=None, max_length=80)
    id_categoria: int | None = Field(default=None, validation_alias=AliasChoices("idCategoria", "id_categoria"))
    cantidad: int | None = Field(default=None, ge=0)
    filtros: dict | None = None
    valor_total: float | None = Field(default=None, ge=0)


# Tipos de reporte de la plantilla: general, reabastecer, agotados, valorización, movimientos (+ críticos).
def _resolver_tipo(texto: str) -> str:
    clave = normalizar_texto(texto)
    for palabra, tipo in (
        ("critic", "reabastecer"), ("reabastec", "reabastecer"), ("agotad", "agotados"),
        ("valoriz", "valorizacion"), ("movimiento", "movimientos"), ("general", "general"),
        ("inventario", "general"),
    ):
        if palabra in clave:
            return tipo
    raise HTTPException(
        status_code=400,
        detail="Tipo de reporte no válido. Usa: general, reabastecer, agotados, valorizacion o movimientos.",
    )


def _datos_reporte(
    db: Session, tipo: str, id_categoria: int | None = None, desde: date | None = None, hasta: date | None = None
) -> tuple[list[str], list[list], float | None]:
    """Columnas, filas y valor total del reporte. Mismos datos para la vista previa y la exportación."""
    if tipo == "movimientos":
        consulta = (
            select(Movimiento, Inventario.nombre)
            .join(Inventario, Inventario.id == Movimiento.inventario_codInventario)
            .order_by(Movimiento.fechaMovimiento.desc())
        )
        if desde:
            consulta = consulta.where(Movimiento.fechaMovimiento >= datetime.combine(desde, time.min))
        if hasta:
            consulta = consulta.where(Movimiento.fechaMovimiento < datetime.combine(hasta, time.min) + timedelta(days=1))
        filas = [
            [a_iso(m.fechaMovimiento), "entrada" if m.tipoMovimiento == 1 else "salida", nombre, m.cantidad,
             m.responsable or "", m.motivo or ""]
            for m, nombre in db.execute(consulta).all()
        ]
        return ["Fecha", "Tipo", "Material", "Cantidad", "Responsable", "Motivo"], filas, None

    consulta = select(Inventario, Categoria.nombreCategoria).join(
        Categoria, Categoria.idCategoria == Inventario.categoria_idCategoria
    ).where(Inventario.activo.is_(True)).order_by(Inventario.nombre.asc())
    if id_categoria is not None:
        consulta = consulta.where(Inventario.categoria_idCategoria == id_categoria)
    materiales = db.execute(consulta).all()

    if tipo == "valorizacion":
        por_categoria: dict[str, list] = {}
        for p, categoria in materiales:
            fila = por_categoria.setdefault(categoria, [categoria, 0, 0, Decimal("0")])
            fila[1] += 1
            fila[2] += p.stock
            fila[3] += calcular_valor_inventario(p.stock, p.precioVenta)
        filas = [[c, f[1], f[2], num(f[3])] for c, f in sorted(por_categoria.items())]
        return ["Categoría", "Materiales", "Unidades", "Valor total"], filas, sum(f[3] for f in filas)

    seleccion = []
    for p, categoria in materiales:
        estado = calcular_estado_stock(p.stock, p.umbralMinimo).value
        if tipo == "reabastecer" and estado not in ("bajo", "agotado"):
            continue
        if tipo == "agotados" and estado != "agotado":
            continue
        seleccion.append([p.codigo, p.nombre, categoria, p.stock, p.umbralMinimo, num(p.precioVenta),
                          num(calcular_valor_inventario(p.stock, p.precioVenta)), estado])
    valor = sum(f[6] for f in seleccion)
    return ["Código", "Material", "Categoría", "Stock", "Mínimo", "Precio", "Valor total", "Estado"], seleccion, valor


@router.get("/previsualizacion", summary="Vista previa de un reporte (no se guarda)")
def previsualizar_reporte(
    tipo: str = Query(description="general, reabastecer, agotados, valorizacion o movimientos."),
    id_categoria: int | None = Query(default=None, alias="idCategoria"),
    desde: date | None = Query(default=None, description="Solo para movimientos. AAAA-MM-DD."),
    hasta: date | None = Query(default=None, description="Solo para movimientos. AAAA-MM-DD."),
    db: Session = Depends(get_db),
    _=Depends(exigir_staff),
):
    if desde and hasta and desde > hasta:
        raise HTTPException(status_code=422, detail="La fecha inicial no puede ser posterior a la final.")
    tipo_normal = _resolver_tipo(tipo)
    columnas, filas, valor = _datos_reporte(db, tipo_normal, id_categoria, desde, hasta)
    return {"tipo": tipo_normal, "columnas": columnas, "cantidad": len(filas), "valor_total": valor, "filas": filas}


@router.post("/criticos", status_code=status.HTTP_201_CREATED, summary="Generar y guardar el reporte de materiales críticos")
def generar_reporte_criticos(db: Session = Depends(get_db), usuario: Usuario = Depends(exigir_staff)):
    """Materiales en o por debajo del mínimo. Sin alertas no hay reporte (409). Para descargarlo: GET /reportes/abastecimiento."""
    _, filas, valor = _datos_reporte(db, "reabastecer")
    if not filas:
        raise HTTPException(status_code=409, detail="No hay materiales en alerta: no se genera el reporte de críticos.")
    reporte = ReporteGenerado(
        tipo="Materiales Críticos",
        categoria="criticos",
        cantidad=len(filas),
        filtros=json.dumps({"criterio": "stock <= mínimo", "generado_por": nombre_completo(usuario) or "Sistema"}, ensure_ascii=False),
        valorTotal=Decimal(str(valor or 0)),
    )
    db.add(reporte)
    db.commit()
    db.refresh(reporte)
    return reporte_json(reporte)


@router.get("", summary="Historial de reportes")
def listar_reportes(
    response: Response,
    orden: str | None = None,
    asc: bool | None = None,
    direccion: str | None = None,
    paginacion: Paginacion = Depends(),
    db: Session = Depends(get_db),
    _=Depends(exigir_staff),
):
    consulta = ordenar(select(ReporteGenerado), {"fecha": ReporteGenerado.fecha}, orden,
                       resolver_direccion(asc, direccion, False), ReporteGenerado.idReporte)
    return paginacion.aplicar([reporte_json(r) for r in db.execute(consulta).scalars().all()], response)


@router.post("", status_code=status.HTTP_201_CREATED, summary="Guardar un reporte en el historial")
def crear_reporte(body: ReporteIn, db: Session = Depends(get_db), _=Depends(exigir_staff)):
    filtros = dict(body.filtros or {})
    if body.id_categoria is not None:
        filtros["idCategoria"] = body.id_categoria
    reporte = ReporteGenerado(
        tipo=body.tipo,
        categoria=body.categoria,
        cantidad=body.cantidad,
        filtros=json.dumps(filtros, ensure_ascii=False),
        valorTotal=Decimal(str(body.valor_total)) if body.valor_total is not None else None,
    )
    db.add(reporte)
    db.commit()
    db.refresh(reporte)
    return reporte_json(reporte)


@router.get("/{reporte_id}/exportacion", summary="Exportar un reporte guardado a CSV o PDF")
def exportar_reporte(
    reporte_id: int,
    formato: Literal["csv", "pdf"] = Query(description="csv o pdf."),
    db: Session = Depends(get_db),
    usuario: Usuario = Depends(exigir_staff),
):
    """Vuelve a calcular el reporte con los datos de hoy y lo entrega como descarga."""
    reporte = db.get(ReporteGenerado, reporte_id)
    if reporte is None:
        raise HTTPException(status_code=404, detail="El reporte no existe.")
    filtros = reporte_json(reporte)["filtros"]
    columnas, filas, _valor = _datos_reporte(
        db, _resolver_tipo(reporte.tipo), filtros.get("idCategoria") if isinstance(filtros, dict) else None
    )
    fecha = datetime.now(HORA_COLOMBIA)
    nombre = f"reporte_{reporte_id}_{fecha:%Y%m%d_%H%M}"
    if formato == "csv":
        salida = io.StringIO()
        escritor = csv.writer(salida)
        escritor.writerow(columnas)
        escritor.writerows(filas)
        contenido = ("\ufeff" + salida.getvalue()).encode("utf-8")  # BOM: Excel abre bien las tildes
        tipo_mime, extension = "text/csv; charset=utf-8", "csv"
    else:
        contenido = generar_pdf_tabla(reporte.tipo, columnas, filas, nombre_completo(usuario) or "Sistema", fecha)
        tipo_mime, extension = "application/pdf", "pdf"
    return Response(
        content=contenido,
        media_type=tipo_mime,
        headers={"Content-Disposition": f'attachment; filename="{nombre}.{extension}"', "Cache-Control": "no-store"},
    )


@router.delete("/{reporte_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Eliminar un reporte del historial")
def eliminar_reporte(reporte_id: int, db: Session = Depends(get_db), _=Depends(exigir_staff)):
    reporte = db.get(ReporteGenerado, reporte_id)
    if reporte is None:
        raise HTTPException(status_code=404, detail="El reporte no existe.")
    db.delete(reporte)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ------------------------------------------------- informe de abastecimiento
HORA_COLOMBIA = timezone(timedelta(hours=-5))  # Colombia no tiene horario de verano
TIPOS_ARCHIVO = {
    "pdf": ("application/pdf", "pdf"),
    "excel": ("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "xlsx"),
}


@router.get("/abastecimiento", summary="Informe de abastecimiento en PDF o Excel (datos en tiempo real)")
def informe_abastecimiento(
    formato: Literal["pdf", "excel", "xlsx"] = "pdf",
    registrar: bool = True,
    db: Session = Depends(get_db),
    usuario: Usuario = Depends(exigir_staff),
):
    """
    Arma el informe con los materiales que hoy están en alerta (stock en o por debajo del mínimo)
    y lo devuelve como descarga. Cada vez que se genera queda registrado en el historial de reportes
    (salvo `registrar=false`, que usa el historial al volver a descargar un informe ya listado).
    """
    formato = "excel" if formato == "xlsx" else formato

    consulta = (
        select(Inventario, Categoria.nombreCategoria)
        .join(Categoria, Categoria.idCategoria == Inventario.categoria_idCategoria)
        .where(Inventario.stock <= Inventario.umbralMinimo, Inventario.activo.is_(True))
        .order_by(Inventario.stock.asc(), Inventario.nombre.asc())
    )
    filas = [
        FilaAbastecimiento(
            codigo=p.codigo,
            nombre=p.nombre,
            categoria=categoria,
            ubicacion=p.ubicacion or "",
            stock=p.stock,
            minimo=p.umbralMinimo,
            estado="agotado" if calcular_estado_stock(p.stock, p.umbralMinimo) == EstadoStock.AGOTADO else "bajo",
        )
        for p, categoria in db.execute(consulta).all()
    ]
    if not filas:
        raise ReglaDeNegocioError("No hay materiales en alerta activa: no se emite informe de abastecimiento.")

    fecha = datetime.now(HORA_COLOMBIA)
    quien = nombre_completo(usuario) or "Sistema"
    if formato == "pdf":
        contenido = generar_pdf_abastecimiento(filas, quien, fecha)
    else:
        contenido = generar_xlsx_abastecimiento(filas, quien, fecha)

    if registrar:
        db.add(
            ReporteGenerado(
                tipo="Materiales Críticos",
                categoria=formato,
                cantidad=len(filas),
                filtros=json.dumps({"criterio": "stock <= mínimo", "generado_por": quien}, ensure_ascii=False),
            )
        )
        db.commit()

    tipo_mime, extension = TIPOS_ARCHIVO[formato]
    nombre = f"informe_abastecimiento_{fecha:%Y%m%d_%H%M}.{extension}"
    return Response(
        content=contenido,
        media_type=tipo_mime,
        headers={"Content-Disposition": f'attachment; filename="{nombre}"', "Cache-Control": "no-store"},
    )
