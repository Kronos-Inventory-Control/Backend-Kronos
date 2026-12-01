"""Reglas de dominio que usan los endpoints nuevos (entradas, umbral, garantías, órdenes)."""

import pytest

from app.domain.enums.user_role import UserRole as R
from app.domain.exceptions import (
    CantidadInvalidaError,
    MaterialIncompletoError,
    PermisoDenegadoError,
    SolicitudInvalidaError,
    TransicionInvalidaError,
)
from app.domain.rules.garantias import normalizar_estado_solicitud, validar_cambio_estado_solicitud
from app.domain.rules.inventario import (
    etiqueta_estado_stock,
    normalizar_texto,
    validar_material_nuevo,
    validar_umbral,
)
from app.domain.rules.ordenes_compra import validar_observacion_rechazo


def test_nombres_se_comparan_sin_mayusculas_tildes_ni_espacios():
    assert normalizar_texto("  Tornillo  Ñandú M8 ") == "tornillo nandu m8"
    assert normalizar_texto("TORNILLOS") == normalizar_texto("tornillos ")


def test_estado_del_stock():
    assert etiqueta_estado_stock(0, 5) == "agotado"
    assert etiqueta_estado_stock(5, 5) == "bajo"
    assert etiqueta_estado_stock(6, 5) == "estable"


@pytest.mark.parametrize("valor", [-1, "abc", None, True])
def test_umbral_invalido(valor):
    with pytest.raises(CantidadInvalidaError):
        validar_umbral(valor)


def test_umbral_valido():
    validar_umbral(0)
    validar_umbral(7)


def test_material_nuevo_exige_precio_ubicacion_y_categoria():
    with pytest.raises(MaterialIncompletoError):
        validar_material_nuevo(None, "", None)
    validar_material_nuevo(0, "A1", 3)


def test_estado_de_garantia_acepta_varias_escrituras():
    assert normalizar_estado_solicitud("en revisión") == "en_revision"
    with pytest.raises(SolicitudInvalidaError):
        normalizar_estado_solicitud("inventado")


def test_cliente_solo_cancela_si_esta_pendiente():
    assert validar_cambio_estado_solicitud(R.CLIENTE, "pendiente", "cancelada") == "cancelada"
    with pytest.raises(PermisoDenegadoError):
        validar_cambio_estado_solicitud(R.CLIENTE, "pendiente", "aprobada")
    with pytest.raises(TransicionInvalidaError):
        validar_cambio_estado_solicitud(R.CLIENTE, "en_revision", "cancelada")


def test_proveedor_aprueba_o_rechaza_con_motivo():
    assert validar_cambio_estado_solicitud(R.PROVEEDOR, "en_revision", "aprobada") == "aprobada"
    with pytest.raises(PermisoDenegadoError):
        validar_cambio_estado_solicitud(R.PROVEEDOR, "pendiente", "en_revision")
    with pytest.raises(SolicitudInvalidaError):
        validar_cambio_estado_solicitud(R.PROVEEDOR, "pendiente", "rechazada", "  ")


def test_estados_finales_no_cambian_y_el_jefe_gestiona():
    with pytest.raises(TransicionInvalidaError):
        validar_cambio_estado_solicitud(R.PROVEEDOR, "aprobada", "rechazada", "x")
    assert validar_cambio_estado_solicitud(R.JEFE, "pendiente", "en_revision") == "en_revision"
    with pytest.raises(TransicionInvalidaError):
        validar_cambio_estado_solicitud(R.JEFE, "en_revision", "pendiente")


def test_rechazar_una_orden_exige_observacion():
    with pytest.raises(SolicitudInvalidaError):
        validar_observacion_rechazo("rechazada", " ")
    validar_observacion_rechazo("rechazada", "Sin existencias")
    validar_observacion_rechazo("confirmada", None)
