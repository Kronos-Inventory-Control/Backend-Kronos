"""
Solicitudes de garantía.

    GET    /garantias                  Listar (cliente: las suyas; proveedor: las de sus órdenes; jefe: todas)
    GET    /garantias/{id}             Detalle (solo si es del usuario o su rol lo permite)
    GET    /garantias/{id}/bitacora    Bitácora de la solicitud (solo lectura)
    POST   /garantias                  Radicar
    PATCH  /garantias/{id}/estado      Cambiar el estado (cliente cancela, proveedor aprueba/rechaza, jefe gestiona)
    PATCH  /garantias/{id}             Editar el contenido de la solicitud (motivo, observación, imagen)
    PATCH  /garantias/{id}/activo      Activar o desactivar (una garantía NO se elimina; personal interno)
    POST   /garantias/{id}/evidencia   Subir la foto de evidencia
"""

import json
from datetime import timedelta

from fastapi import APIRouter, Depends, File, HTTPException, Query, Response, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.dependencies import get_current_user
from app.api.v1.common import (
    Paginacion,
    a_iso,
    ahora,
    coincide_texto,
    es_staff,
    exigir_staff,
    ordenar,
    proveedor_de,
    resolver_direccion,
)
from app.domain.enums.user_role import UserRole
from app.domain.rules.garantias import (
    ESTADOS_SOLICITUD,
    normalizar_estado_solicitud,
    validar_cambio_estado_solicitud,
    validar_creacion,
    validar_detalle_existente,
)
from app.infrastructure.database.session import get_db
from app.models.detalle_venta import DetalleVenta
from app.models.garantia import Garantia
from app.models.orden_compra import OrdenCompra
from app.models.usuario import Usuario
from app.services.imagenes_service import (
    CARPETA_GARANTIAS,
    borrar_imagen,
    leer_y_validar,
    subir_imagen,
    url_optimizada,
)

router = APIRouter(prefix="/garantias", tags=["Garantías"])

ORDEN_GAR = {"fecha": Garantia.fechaInicio, "estado": Garantia.estado}


def _lista(texto: str | None) -> list:
    try:
        valor = json.loads(texto) if texto else []
    except ValueError:
        return []
    return valor if isinstance(valor, list) else []


def garantia_json(g: Garantia) -> dict:
    return {
        "id": g.idGarantia,
        "orden_id": g.ordenRef,
        "numero_orden": g.numeroOrden,
        "cliente_id": g.clienteId,
        "cliente_nombre": g.clienteNombre,
        "cliente_destino": g.clienteNombre,
        "correo": g.correo,
        "producto": g.producto,
        "motivo": g.motivo,
        "estado": g.estado,
        "observacion": g.observacion,
        "imagen_nombre": g.imagenNombre,
        "evidencia_url": url_optimizada(g.evidenciaUrl, 1000),
        "evidencia_miniatura": url_optimizada(g.evidenciaUrl, 240),
        "observaciones": _lista(g.observaciones),
        "bitacora": _lista(g.bitacora),
        "fecha": a_iso(g.fechaInicio),
        "activo": bool(g.activo),
    }


def _refs_del_proveedor(db: Session, usuario: Usuario) -> list[str]:
    propio = proveedor_de(db, usuario)
    if propio is None:
        return []
    ids = db.execute(
        select(OrdenCompra.idOrdenesCompra).where(OrdenCompra.proveedor_idProveedor == propio.idProveedor)
    ).scalars().all()
    return [f"oc-{i}" for i in ids]


def _puede_ver(db: Session, usuario: Usuario, g: Garantia) -> bool:
    if es_staff(usuario):
        return True
    if usuario.rol_idRol == int(UserRole.CLIENTE):
        return g.clienteId == usuario.identificacion
    if usuario.rol_idRol == int(UserRole.PROVEEDOR):
        return g.ordenRef in _refs_del_proveedor(db, usuario)
    return False


@router.get("", summary="Garantías visibles para el usuario")
def listar_garantias(
    response: Response,
    estado: str | None = Query(default=None, description="pendiente, en_revision, aprobada, rechazada o cancelada."),
    q: str | None = Query(default=None, description="Número de orden, cliente, producto o motivo."),
    activo: bool = Query(default=True, description="true (por defecto) solo activas; false solo desactivadas (personal interno)."),
    orden: str | None = None,
    asc: bool = False,
    direccion: str | None = None,
    paginacion: Paginacion = Depends(),
    db: Session = Depends(get_db),
    usuario: Usuario = Depends(get_current_user),
):
    consulta = select(Garantia)
    if not activo and not es_staff(usuario):
        raise HTTPException(status_code=403, detail="No tienes permiso para esta operación.")
    consulta = consulta.where(Garantia.activo.is_(activo))
    if es_staff(usuario):
        pass
    elif usuario.rol_idRol == int(UserRole.CLIENTE):
        consulta = consulta.where(Garantia.clienteId == usuario.identificacion)
    elif usuario.rol_idRol == int(UserRole.PROVEEDOR):
        refs = _refs_del_proveedor(db, usuario)
        if not refs:
            return []
        consulta = consulta.where(Garantia.ordenRef.in_(refs))
    else:
        raise HTTPException(status_code=403, detail="No tienes permiso para esta operación.")
    if estado:
        consulta = consulta.where(Garantia.estado == normalizar_estado_solicitud(estado))
    consulta = ordenar(consulta, ORDEN_GAR, orden, resolver_direccion(asc, direccion, False), Garantia.idGarantia)
    filas = [
        garantia_json(g)
        for g in db.execute(consulta).scalars().all()
        if coincide_texto(q, g.numeroOrden, g.clienteNombre, g.producto, g.motivo)
    ]
    return paginacion.aplicar(filas, response)


def _garantia_visible(db: Session, usuario: Usuario, garantia_id: int) -> Garantia:
    """404 tanto si no existe como si es de otra persona: no se revela que existe."""
    garantia = db.get(Garantia, garantia_id)
    if garantia is None or not _puede_ver(db, usuario, garantia):
        raise HTTPException(status_code=404, detail="La garantía no existe.")
    return garantia


@router.get("/{garantia_id}", summary="Detalle de una garantía")
def consultar_garantia(
    garantia_id: int, db: Session = Depends(get_db), usuario: Usuario = Depends(get_current_user)
):
    return garantia_json(_garantia_visible(db, usuario, garantia_id))


@router.get("/{garantia_id}/bitacora", summary="Bitácora de una garantía")
def consultar_bitacora(
    garantia_id: int, db: Session = Depends(get_db), usuario: Usuario = Depends(get_current_user)
):
    return _lista(_garantia_visible(db, usuario, garantia_id).bitacora)


class GarantiaIn(BaseModel):
    orden_id: str | None = Field(default=None, max_length=20)
    numero_orden: str | None = Field(default=None, max_length=60)
    cliente_id: int | None = None
    cliente_nombre: str | None = Field(default=None, max_length=120)
    correo: str | None = Field(default=None, max_length=120)
    producto: str | None = Field(default=None, max_length=120)
    motivo: str = Field(min_length=1)
    observacion: str | None = None
    imagen_nombre: str | None = Field(default=None, max_length=255)
    estado: str = Field(default="pendiente", max_length=45)
    observaciones: list = Field(default_factory=list)
    bitacora: list = Field(default_factory=list)


class GarantiasIn(BaseModel):
    filas: list[GarantiaIn] = Field(min_length=1)


class GarantiaPatch(BaseModel):
    estado: str | None = Field(default=None, max_length=45)
    observacion: str | None = None
    motivo: str | None = None
    imagen_nombre: str | None = Field(default=None, max_length=255)
    observaciones: list | None = None
    bitacora: list | None = None


@router.post("", summary="Radicar solicitudes de garantía")
def crear_garantias(
    body: GarantiasIn, db: Session = Depends(get_db), usuario: Usuario = Depends(get_current_user),
):
    es_cliente = usuario.rol_idRol == int(UserRole.CLIENTE)
    if not (es_cliente or es_staff(usuario)):
        raise HTTPException(status_code=403, detail="No tienes permiso para esta operación.")

    creadas = []
    try:
        for f in body.filas:
            inicio = ahora()
            validar_creacion(f.orden_id, inicio)  # D1 + D2: ligada a una compra y con fecha
            detalle_id = None
            if f.orden_id.startswith("dv-"):
                # Trigger garantias_BEFORE_INSERT: el detalle de venta debe existir.
                detalle = db.get(DetalleVenta, int(f.orden_id[3:])) if f.orden_id[3:].isdigit() else None
                validar_detalle_existente(detalle is not None)
                detalle_id = detalle.idDetalleVenta
            garantia = Garantia(
                fechaInicio=inicio,
                fechaFin=inicio + timedelta(days=365),
                estado=f.estado,
                observacion=f.observacion or "",
                motivo=f.motivo,
                tipoFalla=(f.motivo.split(":")[0].strip()[:45] if ":" in f.motivo else ""),
                evidenciaImg=None,
                detalleventa_idDetalleVenta=detalle_id,
                ordenRef=f.orden_id,
                numeroOrden=f.numero_orden,
                clienteId=usuario.identificacion if es_cliente else f.cliente_id,
                clienteNombre=f.cliente_nombre,
                correo=f.correo,
                producto=f.producto,
                imagenNombre=f.imagen_nombre,
                observaciones=json.dumps(f.observaciones, ensure_ascii=False),
                bitacora=json.dumps(f.bitacora, ensure_ascii=False),
            )
            db.add(garantia)
            db.flush()
            creadas.append(garantia)
        db.commit()
    except Exception:
        db.rollback()
        raise
    return [garantia_json(g) for g in creadas]


_AUTOR_POR_ROL = {
    int(UserRole.CLIENTE): "Cliente",
    int(UserRole.PROVEEDOR): "Proveedor",
}


def _aplicar_cambio_estado(garantia: Garantia, usuario: Usuario, nuevo: str, observacion: str | None) -> str:
    """Valida el cambio con las reglas D7-D9, lo guarda y deja constancia en la bitácora."""
    actual = garantia.estado if garantia.estado in ESTADOS_SOLICITUD else "pendiente"
    nuevo = validar_cambio_estado_solicitud(UserRole(usuario.rol_idRol), actual, nuevo, observacion)
    fecha = a_iso(ahora())
    autor = _AUTOR_POR_ROL.get(usuario.rol_idRol, "Jefe de Garantías")

    bitacora = _lista(garantia.bitacora)
    bitacora.append(
        {
            "id": f"bit-{int(ahora().timestamp() * 1000)}",
            "accion": "Cambio de estado",
            "estado": nuevo,
            "responsable": autor,
            "fecha": fecha,
            "observacion": (observacion or "").strip(),
        }
    )
    garantia.bitacora = json.dumps(bitacora, ensure_ascii=False)
    if (observacion or "").strip():
        observaciones = _lista(garantia.observaciones)
        observaciones.append(
            {"id": f"obs-{int(ahora().timestamp() * 1000)}", "texto": observacion.strip(), "autor": autor, "fecha": fecha}
        )
        garantia.observaciones = json.dumps(observaciones, ensure_ascii=False)
        garantia.observacion = observacion.strip()
    garantia.estado = nuevo
    return nuevo


class EstadoGarantiaIn(BaseModel):
    estado: str = Field(max_length=45)
    observacion: str | None = Field(default=None, max_length=1000)


@router.patch("/{garantia_id}/estado", summary="Cambiar el estado de una garantía")
def cambiar_estado_garantia(
    garantia_id: int, body: EstadoGarantiaIn,
    db: Session = Depends(get_db), usuario: Usuario = Depends(get_current_user),
):
    """
    Cliente: solo cancela (y solo si está pendiente). Proveedor: aprueba o rechaza.
    Jefe, empleado o administrador: gestionan cualquier estado. Aprobada, rechazada y
    cancelada son finales (409). Rechazar exige el motivo. Cada cambio queda en la bitácora.
    """
    garantia = _garantia_visible(db, usuario, garantia_id)
    _aplicar_cambio_estado(garantia, usuario, body.estado, body.observacion)
    db.commit()
    return garantia_json(garantia)


@router.patch("/{garantia_id}", summary="Actualizar una garantía")
def actualizar_garantia(
    garantia_id: int, body: GarantiaPatch,
    db: Session = Depends(get_db), usuario: Usuario = Depends(get_current_user),
):
    garantia = db.get(Garantia, garantia_id)
    if garantia is None or not _puede_ver(db, usuario, garantia):
        raise HTTPException(status_code=404, detail="La garantía no existe.")

    datos = body.model_dump(exclude_unset=True)
    rol = usuario.rol_idRol
    if rol == int(UserRole.PROVEEDOR):
        datos = {k: v for k, v in datos.items() if k in ("estado", "observacion")}

    # Si el estado cambia, se aplican las mismas reglas que en PATCH /garantias/{id}/estado
    # (quién puede, flujo permitido, motivo al rechazar). Si solo se edita el contenido, no.
    if datos.get("estado"):
        nuevo = normalizar_estado_solicitud(datos["estado"])
        actual = garantia.estado if garantia.estado in ESTADOS_SOLICITUD else "pendiente"
        if nuevo != actual:
            validar_cambio_estado_solicitud(
                UserRole(rol), actual, nuevo, datos.get("observacion") or garantia.observacion
            )
        garantia.estado = nuevo
    if "observacion" in datos:
        garantia.observacion = datos["observacion"] or ""
    if datos.get("motivo"):
        garantia.motivo = datos["motivo"]
    if "imagen_nombre" in datos:
        garantia.imagenNombre = datos["imagen_nombre"]
    if datos.get("observaciones") is not None:
        garantia.observaciones = json.dumps(datos["observaciones"], ensure_ascii=False)
    if datos.get("bitacora") is not None:
        garantia.bitacora = json.dumps(datos["bitacora"], ensure_ascii=False)

    db.commit()
    return garantia_json(garantia)


class ActivoGarantiaIn(BaseModel):
    activo: bool


@router.patch("/{garantia_id}/activo", summary="Activar o desactivar una garantía")
def cambiar_activo_garantia(
    garantia_id: int, body: ActivoGarantiaIn, db: Session = Depends(get_db), _=Depends(exigir_staff)
):
    """Una garantía no se elimina: se desactiva (deja de listarse) y conserva su historial y evidencia."""
    garantia = db.get(Garantia, garantia_id)
    if garantia is None:
        raise HTTPException(status_code=404, detail="La garantía no existe.")
    garantia.activo = body.activo
    db.commit()
    return garantia_json(garantia)


@router.post("/{garantia_id}/evidencia", summary="Subir o reemplazar la foto de evidencia")
def subir_evidencia(
    garantia_id: int, archivo: UploadFile = File(...),
    db: Session = Depends(get_db), usuario: Usuario = Depends(get_current_user),
):
    """Recibe la foto (JPG, PNG o WebP), la sube a Cloudinary y la asocia a la garantía."""
    garantia = db.get(Garantia, garantia_id)
    if garantia is None or not _puede_ver(db, usuario, garantia):
        raise HTTPException(status_code=404, detail="La garantía no existe.")
    if usuario.rol_idRol == int(UserRole.PROVEEDOR):
        raise HTTPException(status_code=403, detail="No tienes permiso para esta operación.")

    contenido = leer_y_validar(archivo)
    url, public_id = subir_imagen(contenido, CARPETA_GARANTIAS)

    anterior = garantia.evidenciaPublicId
    garantia.evidenciaUrl = url
    garantia.evidenciaPublicId = public_id
    garantia.imagenNombre = (archivo.filename or "evidencia")[:255]
    db.commit()
    borrar_imagen(anterior)
    return garantia_json(garantia)
