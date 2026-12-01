"""
Proveedores. Cada proveedor es un usuario con rol PROVEEDOR más su ficha.

    GET    /proveedores                  Listar y buscar (q, activo, page, limit)
    GET    /proveedores/{id}             Consultar uno
    POST   /proveedores/registrar        Registrar (crea la cuenta y la ficha; pide contraseña, se guarda cifrada)
    PATCH  /proveedores/{id}             Editar datos (la contraseña NO se puede cambiar desde aquí)
    PATCH  /proveedores/{id}/perfil      Enlazar la ficha con otra cuenta de rol proveedor
    PATCH  /proveedores/{id}/activo      Activar o desactivar (un proveedor NO se elimina)
"""

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import AliasChoices, BaseModel, Field
from sqlalchemy import select, update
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
    resolver_direccion,
    siguiente_identificacion,
)
from app.core.security import MIN_PASSWORD_LENGTH, hash_password
from app.domain.enums.user_role import UserRole
from app.infrastructure.database.session import get_db
from app.models.direccion import Direccion
from app.models.proveedor import Proveedor
from app.models.sesion_usuario import SesionUsuario
from app.models.usuario import Usuario

router = APIRouter(prefix="/proveedores", tags=["Proveedores"])

ORDEN_PROV = {"nombre": Usuario.nombre, "fecha": Usuario.fechaCreacion}


def proveedor_json(p: Proveedor, u: Usuario, d: Direccion) -> dict:
    return {
        "id": p.idProveedor,
        "perfil_id": u.identificacion,
        "nombre": f"{u.nombre} {u.apellidos}".strip(),
        "nit": p.nit,
        "telefono": u.telefono,
        "direccion": d.direccionCompleta,
        "correo": u.correoElectronico,
        "tipo_producto": p.tipoProducto,
        "activo": bool(u.activo),
        "creado_en": a_iso(u.fechaCreacion),
    }


def _consulta():
    return (
        select(Proveedor, Usuario, Direccion)
        .join(Usuario, Usuario.identificacion == Proveedor.usuario_identificacion)
        .join(Direccion, Direccion.idDireccion == Usuario.direccion_idDireccion)
    )


def _cargar(db: Session, proveedor_id: int):
    fila = db.execute(_consulta().where(Proveedor.idProveedor == proveedor_id)).first()
    if fila is None:
        raise HTTPException(status_code=404, detail="El proveedor no existe.")
    return fila


class ProveedorIn(BaseModel):
    nombre: str = Field(min_length=1, max_length=45)
    nit: str | None = Field(default=None, max_length=30)
    telefono: str | None = Field(default=None, max_length=20)
    direccion: str | None = Field(default=None, max_length=200)
    correo: str | None = Field(default=None, max_length=120)
    tipo_producto: str | None = Field(default=None, max_length=45)
    # Contraseña inicial que define el jefe; se guarda cifrada (Argon2id), nunca en texto plano.
    password: str | None = Field(default=None, min_length=MIN_PASSWORD_LENGTH, max_length=128)
    activo: bool = True


class ProveedorPatch(BaseModel):
    nombre: str | None = Field(default=None, min_length=1, max_length=45)
    nit: str | None = Field(default=None, max_length=30)
    telefono: str | None = Field(default=None, max_length=20)
    direccion: str | None = Field(default=None, max_length=200)
    correo: str | None = Field(default=None, max_length=120)
    tipo_producto: str | None = Field(default=None, max_length=45)
    # La contraseña NO se edita aquí: si llega, se rechaza (403). El jefe solo la define al crear al
    # proveedor; después solo el proveedor la cambia (Mi perfil, o «Olvidé mi contraseña» en el login).
    password: str | None = Field(default=None, max_length=128)
    activo: bool | None = None


def _correo_ocupado(db: Session, correo: str, excepto: int | None = None) -> bool:
    consulta = select(Usuario.identificacion).where(Usuario.correoElectronico == correo)
    if excepto is not None:
        consulta = consulta.where(Usuario.identificacion != excepto)
    return db.execute(consulta).first() is not None


@router.get("", summary="Listar y buscar proveedores")
def listar_proveedores(
    response: Response,
    q: str | None = Query(default=None, description="Nombre, NIT, tipo de producto, correo o teléfono."),
    activo: bool | None = Query(default=None, description="true solo activos; false solo inactivos."),
    perfil_id: int | None = None,
    orden: str | None = None,
    asc: bool | None = None,
    direccion: str | None = None,
    paginacion: Paginacion = Depends(),
    db: Session = Depends(get_db),
    usuario: Usuario = Depends(get_current_user),
):
    if es_staff(usuario):
        pass
    elif usuario.rol_idRol == int(UserRole.PROVEEDOR):
        perfil_id = usuario.identificacion  # un proveedor solo ve su propia ficha
    else:
        raise HTTPException(status_code=403, detail="No tienes permiso para esta operación.")

    consulta = _consulta()
    if perfil_id is not None:
        consulta = consulta.where(Usuario.identificacion == perfil_id)
    if activo is not None:
        consulta = consulta.where(Usuario.activo.is_(activo))
    consulta = ordenar(consulta, ORDEN_PROV, orden, resolver_direccion(asc, direccion, True), Proveedor.idProveedor)
    filas = [
        proveedor_json(*fila)
        for fila in db.execute(consulta).all()
        if coincide_texto(q, fila[1].nombre, fila[0].nit, fila[0].tipoProducto, fila[1].correoElectronico, fila[1].telefono)
    ]
    return paginacion.aplicar(filas, response)


@router.get("/{proveedor_id}", summary="Consultar un proveedor")
def consultar_proveedor(proveedor_id: int, db: Session = Depends(get_db), _=Depends(exigir_staff)):
    return proveedor_json(*_cargar(db, proveedor_id))


@router.post("/registrar", status_code=status.HTTP_201_CREATED, summary="Registrar proveedor")
def registrar_proveedor(body: ProveedorIn, db: Session = Depends(get_db), _=Depends(exigir_staff)):
    """Crea la cuenta (rol proveedor), su dirección y su ficha en una sola transacción."""
    nit = (body.nit or "").strip()
    telefono = (body.telefono or "").strip()
    if not nit or not telefono:
        raise HTTPException(status_code=422, detail="El NIT y el teléfono son obligatorios.")
    correo_ingresado = (body.correo or "").strip().lower()
    if not correo_ingresado:
        raise HTTPException(status_code=422, detail="El correo es obligatorio: el proveedor inicia sesión con él.")
    if not body.password:
        raise HTTPException(
            status_code=422,
            detail=f"La contraseña es obligatoria y debe tener al menos {MIN_PASSWORD_LENGTH} caracteres.",
        )
    if db.execute(select(Proveedor.idProveedor).where(Proveedor.nit == nit)).first() is not None:
        raise HTTPException(status_code=409, detail="Ya existe un proveedor con ese NIT.")

    try:
        identificacion = siguiente_identificacion(db)
        correo = correo_ingresado
        if _correo_ocupado(db, correo):
            raise HTTPException(status_code=409, detail="Ya existe un usuario con ese correo.")

        direccion = Direccion(barrio="", ciudad="", localidad="", direccionCompleta=(body.direccion or "").strip())
        db.add(direccion)
        db.flush()

        usuario = Usuario(
            identificacion=identificacion,
            nombre=body.nombre.strip(),
            apellidos="",
            correoElectronico=correo,
            telefono=telefono,
            # Contraseña definida por el jefe, guardada cifrada (Argon2id).
            contrasena=hash_password(body.password),
            rol_idRol=int(UserRole.PROVEEDOR),
            direccion_idDireccion=direccion.idDireccion,
            activo=body.activo,
        )
        db.add(usuario)
        db.flush()

        proveedor = Proveedor(
            tipoProducto=(body.tipo_producto or "").strip(),
            nit=nit,
            usuario_identificacion=identificacion,
        )
        db.add(proveedor)
        db.flush()
        proveedor_id = proveedor.idProveedor
        db.commit()
    except Exception:
        db.rollback()
        raise
    return proveedor_json(*_cargar(db, proveedor_id))


@router.patch("/{proveedor_id}", summary="Actualizar un proveedor")
def actualizar_proveedor(
    proveedor_id: int, body: ProveedorPatch,
    db: Session = Depends(get_db), actual: Usuario = Depends(get_current_user),
):
    proveedor, usuario, direccion = _cargar(db, proveedor_id)
    es_el_mismo = usuario.identificacion == actual.identificacion
    if not (es_staff(actual) or es_el_mismo):
        raise HTTPException(status_code=403, detail="No tienes permiso para esta operación.")

    datos = body.model_dump(exclude_unset=True)
    if datos.pop("password", None) is not None:
        raise HTTPException(
            status_code=403,
            detail="La contraseña del proveedor no se puede cambiar desde aquí. Solo el proveedor puede cambiarla.",
        )
    if not es_staff(actual):
        datos.pop("activo", None)  # un proveedor no se activa ni desactiva solo

    if datos.get("nombre"):
        usuario.nombre = datos["nombre"].strip()
        usuario.apellidos = ""
    if "nit" in datos:
        proveedor.nit = (datos["nit"] or "").strip() or None
    if "telefono" in datos:
        usuario.telefono = (datos["telefono"] or "").strip()
    if "direccion" in datos:
        direccion.direccionCompleta = (datos["direccion"] or "").strip()
    if datos.get("correo"):
        correo = datos["correo"].strip().lower()
        if _correo_ocupado(db, correo, excepto=usuario.identificacion):
            raise HTTPException(status_code=409, detail="Ya existe un usuario con ese correo.")
        usuario.correoElectronico = correo
    if "tipo_producto" in datos:
        proveedor.tipoProducto = (datos["tipo_producto"] or "").strip()
    if "activo" in datos and datos["activo"] is not None:
        usuario.activo = datos["activo"]
    db.commit()
    return proveedor_json(*_cargar(db, proveedor_id))


class ActivoIn(BaseModel):
    activo: bool


@router.patch("/{proveedor_id}/activo", summary="Activar o desactivar un proveedor")
def cambiar_activo_proveedor(
    proveedor_id: int, body: ActivoIn, db: Session = Depends(get_db), _=Depends(exigir_staff)
):
    """
    Un proveedor no se elimina: se desactiva. Conserva su ficha y sus órdenes de compra, pero su cuenta
    deja de poder iniciar sesión (y se cierran las sesiones abiertas). Se puede volver a activar.
    """
    _proveedor, usuario, _direccion = _cargar(db, proveedor_id)
    usuario.activo = body.activo
    if not body.activo:
        db.execute(
            update(SesionUsuario)
            .where(SesionUsuario.usuario_identificacion == usuario.identificacion, SesionUsuario.activa.is_(True))
            .values(activa=False, fechaRevocacion=ahora())
        )
    db.commit()
    return proveedor_json(*_cargar(db, proveedor_id))


class PerfilProveedorIn(BaseModel):
    id_perfil: int = Field(validation_alias=AliasChoices("idPerfil", "id_perfil"))


@router.patch("/{proveedor_id}/perfil", summary="Enlazar la ficha con una cuenta de rol proveedor")
def enlazar_cuenta(
    proveedor_id: int, body: PerfilProveedorIn, db: Session = Depends(get_db), _=Depends(exigir_staff)
):
    """La cuenta debe existir, tener rol proveedor y no estar ya enlazada a otra ficha."""
    proveedor, _usuario, _direccion = _cargar(db, proveedor_id)
    cuenta = db.get(Usuario, body.id_perfil)
    if cuenta is None:
        raise HTTPException(status_code=404, detail="La cuenta indicada no existe.")
    if cuenta.rol_idRol != int(UserRole.PROVEEDOR):
        raise HTTPException(status_code=400, detail="La cuenta indicada no tiene rol de proveedor.")
    otra = db.execute(
        select(Proveedor.idProveedor).where(
            Proveedor.usuario_identificacion == cuenta.identificacion,
            Proveedor.idProveedor != proveedor_id,
        )
    ).first()
    if otra is not None:
        raise HTTPException(status_code=409, detail="Esa cuenta ya está enlazada a otro proveedor.")
    proveedor.usuario_identificacion = cuenta.identificacion
    db.commit()
    return proveedor_json(*_cargar(db, proveedor_id))
