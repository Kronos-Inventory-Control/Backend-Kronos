"""Reglas que reemplazan los triggers, procedimientos y funciones del esquema anterior."""

from decimal import Decimal

import pytest

from app.domain.exceptions import (
    CantidadInvalidaError,
    GarantiaInvalidaError,
    ImagenInvalidaError,
    PrecioInvalidoError,
    ProveedorConHistorialError,
    StockNegativoError,
)
from app.domain.rules.garantias import validar_creacion, validar_detalle_existente
from app.domain.rules.inventario import (
    aplicar_entrada,
    aplicar_salida,
    calcular_estado_stock,
    calcular_valor_inventario,
)
from app.domain.rules.proveedores import validar_proveedor_eliminable
from app.domain.rules.ventas import calcular_subtotal


def test_valor_total_del_inventario():
    assert calcular_valor_inventario(10, Decimal("2500.50")) == Decimal("25005.00")
    with pytest.raises(StockNegativoError):
        calcular_valor_inventario(-1, 100)


def test_subtotal_es_cantidad_por_precio():
    assert calcular_subtotal(3, Decimal("1500")) == Decimal("4500")
    with pytest.raises(CantidadInvalidaError):
        calcular_subtotal(0, 100)
    with pytest.raises(PrecioInvalidoError):
        calcular_subtotal(1, -5)


def test_estado_del_stock():
    assert calcular_estado_stock(0, 5).value == "agotado"
    assert calcular_estado_stock(3, 5).value == "bajo"
    assert calcular_estado_stock(5, 5).value == "bajo"
    assert calcular_estado_stock(6, 5).value == "disponible"


def test_entradas_y_salidas_ajustan_el_stock():
    assert aplicar_entrada(10, 5) == 15
    assert aplicar_salida(10, 4) == 6


def test_garantia_exige_compra_y_detalle_existente():
    from datetime import datetime

    validar_creacion("dv-3", datetime.now())
    with pytest.raises(GarantiaInvalidaError):
        validar_creacion("", datetime.now())
    with pytest.raises(GarantiaInvalidaError):
        validar_detalle_existente(False)
    validar_detalle_existente(True)


def test_proveedor_con_ordenes_no_se_elimina():
    validar_proveedor_eliminable(0)
    with pytest.raises(ProveedorConHistorialError):
        validar_proveedor_eliminable(2)


def test_excepcion_de_imagen_es_regla_de_negocio():
    from app.domain.exceptions import ReglaDeNegocioError

    assert issubclass(ImagenInvalidaError, ReglaDeNegocioError)  # se responde como 400
