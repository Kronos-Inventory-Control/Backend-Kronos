"""Generación de informes PDF y Excel (no necesita base de datos)."""

import io
import zipfile
from datetime import datetime

from openpyxl import load_workbook

from app.services.informes_service import (
    FilaAbastecimiento,
    generar_pdf_abastecimiento,
    generar_xlsx_abastecimiento,
    resumen,
)

FILAS = [
    FilaAbastecimiento("HER-001", "Taladro inalámbrico 20V", "Herramientas", "Pasillo A", 0, 10, "agotado"),
    FilaAbastecimiento("TOR-004", "Arandela plana 1/2 pulg", "Tornillería", "Pasillo C", 4, 10, "bajo"),
]
FECHA = datetime(2026, 11, 26, 17, 30)


def test_resumen_cuenta_agotados_bajos_y_faltantes():
    assert resumen(FILAS) == {"materiales": 2, "agotados": 1, "bajos": 1, "unidades_faltantes": 16}


def test_pdf_es_un_documento_valido():
    pdf = generar_pdf_abastecimiento(FILAS, "Evert Arias", FECHA)
    assert pdf.startswith(b"%PDF-") and len(pdf) > 1500


def test_excel_tiene_los_datos_y_las_formulas():
    contenido = generar_xlsx_abastecimiento(FILAS, "Evert Arias", FECHA)
    assert zipfile.is_zipfile(io.BytesIO(contenido))
    hoja = load_workbook(io.BytesIO(contenido))["Abastecimiento"]
    assert hoja["A6"].value == "Código"
    assert hoja["B7"].value == "Taladro inalámbrico 20V"
    assert hoja["G7"].value == "=MAX(F7-E7,0)"
    assert hoja["H7"].value == "AGOTADO" and hoja["H8"].value == "STOCK BAJO"


def test_informe_con_muchas_filas_genera_varias_paginas():
    muchas = FILAS * 40
    assert generar_pdf_abastecimiento(muchas, "Sistema", FECHA).startswith(b"%PDF-")
