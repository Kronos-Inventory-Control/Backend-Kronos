"""
Informes descargables (PDF y Excel) generados en tiempo real.

Este módulo solo arma los archivos a partir de filas ya calculadas: no toca la base de datos
ni FastAPI, así que se puede probar solo. El endpoint está en app/api/v1/reportes.py.
"""

import io
from dataclasses import dataclass
from datetime import datetime

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas as pdf_canvas
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

# Paleta de Kronos
NARANJA = colors.HexColor("#E8600C")
OSCURO = colors.HexColor("#1A1D23")
GRIS_TEXTO = colors.HexColor("#4A5058")
GRIS_ZEBRA = colors.HexColor("#F4F5F7")
GRIS_LINEA = colors.HexColor("#D9DCE1")
ROJO = colors.HexColor("#C0392B")
ROJO_SUAVE = colors.HexColor("#FDECEA")
AMBAR = colors.HexColor("#B7791F")
AMBAR_SUAVE = colors.HexColor("#FEF3DC")

ESTADO_TEXTO = {"agotado": "AGOTADO", "bajo": "STOCK BAJO"}
COLUMNAS = ["Código", "Material", "Categoría", "Ubicación", "Stock", "Mínimo", "Faltante", "Estado"]


@dataclass
class FilaAbastecimiento:
    codigo: str
    nombre: str
    categoria: str
    ubicacion: str
    stock: int
    minimo: int
    estado: str  # "agotado" | "bajo"

    @property
    def faltante(self) -> int:
        return max(self.minimo - self.stock, 0)


def resumen(filas: list[FilaAbastecimiento]) -> dict:
    return {
        "materiales": len(filas),
        "agotados": sum(1 for f in filas if f.estado == "agotado"),
        "bajos": sum(1 for f in filas if f.estado == "bajo"),
        "unidades_faltantes": sum(f.faltante for f in filas),
    }


# --------------------------------------------------------------------------- PDF
class _LienzoNumerado(pdf_canvas.Canvas):
    """Canvas que dibuja «Página X de Y» y el pie de página en todas las hojas."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._paginas: list[dict] = []

    def showPage(self):
        self._paginas.append(dict(self.__dict__))
        self._startPage()

    def save(self):
        total = len(self._paginas)
        for estado in self._paginas:
            self.__dict__.update(estado)
            self._pie(total)
            super().showPage()
        super().save()

    def _pie(self, total: int):
        ancho, _ = self._pagesize
        self.setStrokeColor(GRIS_LINEA)
        self.setLineWidth(0.6)
        self.line(15 * mm, 13 * mm, ancho - 15 * mm, 13 * mm)
        self.setFont("Helvetica", 8)
        self.setFillColor(GRIS_TEXTO)
        self.drawString(15 * mm, 8.5 * mm, "Kronos Inventory Control · Documento generado automáticamente")
        self.drawRightString(ancho - 15 * mm, 8.5 * mm, f"Página {self._pageNumber} de {total}")


def _encabezado_pdf(canvas, doc, titulo: str, generado_por: str, fecha: datetime):
    """Banda superior oscura con acento naranja, título y datos de emisión."""
    ancho, alto = landscape(A4)
    canvas.saveState()
    canvas.setFillColor(OSCURO)
    canvas.rect(0, alto - 26 * mm, ancho, 26 * mm, stroke=0, fill=1)
    canvas.setFillColor(NARANJA)
    canvas.rect(0, alto - 27.2 * mm, ancho, 1.2 * mm, stroke=0, fill=1)
    canvas.setFillColor(colors.white)
    canvas.setFont("Helvetica-Bold", 18)
    canvas.drawString(15 * mm, alto - 14 * mm, titulo)
    canvas.setFont("Helvetica", 9)
    canvas.setFillColor(colors.HexColor("#C9CDD3"))
    canvas.drawString(15 * mm, alto - 20.5 * mm, "Materiales con stock bajo o agotado, listos para gestionar su reposición")
    canvas.setFont("Helvetica-Bold", 10)
    canvas.setFillColor(NARANJA)
    canvas.drawRightString(ancho - 15 * mm, alto - 12 * mm, "KRONOS INVENTORY CONTROL")
    canvas.setFont("Helvetica", 8.5)
    canvas.setFillColor(colors.HexColor("#C9CDD3"))
    canvas.drawRightString(ancho - 15 * mm, alto - 17.5 * mm, f"Emitido: {fecha:%d/%m/%Y %H:%M}")
    canvas.drawRightString(ancho - 15 * mm, alto - 22 * mm, f"Generado por: {generado_por}")
    canvas.restoreState()


def _tarjeta_kpi(valor, etiqueta, color):
    estilo_valor = ParagraphStyle("kv", fontName="Helvetica-Bold", fontSize=20, leading=22, textColor=color)
    estilo_etq = ParagraphStyle("ke", fontName="Helvetica", fontSize=8.5, leading=10, textColor=GRIS_TEXTO)
    return [Paragraph(str(valor), estilo_valor), Paragraph(etiqueta, estilo_etq)]


def generar_pdf_abastecimiento(filas: list[FilaAbastecimiento], generado_por: str, fecha: datetime) -> bytes:
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer, pagesize=landscape(A4),
        leftMargin=15 * mm, rightMargin=15 * mm, topMargin=34 * mm, bottomMargin=18 * mm,
        title="Informe de Abastecimiento", author="Kronos Inventory Control",
    )
    ancho_util = landscape(A4)[0] - 30 * mm
    r = resumen(filas)

    # Tarjetas de resumen
    tarjetas = [
        _tarjeta_kpi(r["materiales"], "Materiales en alerta", OSCURO),
        _tarjeta_kpi(r["agotados"], "Agotados", ROJO),
        _tarjeta_kpi(r["bajos"], "Con stock bajo", AMBAR),
        _tarjeta_kpi(r["unidades_faltantes"], "Unidades faltantes al mínimo", NARANJA),
    ]
    ancho_t = ancho_util / 4
    kpis = Table([tarjetas], colWidths=[ancho_t] * 4)
    kpis.setStyle(TableStyle([
        ("BOX", (0, 0), (-1, -1), 0.6, GRIS_LINEA),
        ("INNERGRID", (0, 0), (-1, -1), 0.6, GRIS_LINEA),
        ("BACKGROUND", (0, 0), (-1, -1), GRIS_ZEBRA),
        ("LEFTPADDING", (0, 0), (-1, -1), 10), ("TOPPADDING", (0, 0), (-1, -1), 8),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 8), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LINEBEFORE", (0, 0), (0, -1), 3, NARANJA),
    ]))

    # Tabla de materiales
    estilo_celda = ParagraphStyle("c", fontName="Helvetica", fontSize=8.5, leading=10.5, textColor=OSCURO)
    estilo_cab = ParagraphStyle("h", fontName="Helvetica-Bold", fontSize=8.5, leading=10, textColor=colors.white)
    datos = [[Paragraph(c, estilo_cab) for c in COLUMNAS]]
    for f in filas:
        datos.append([
            Paragraph(f.codigo or "—", estilo_celda),
            Paragraph(f.nombre, estilo_celda),
            Paragraph(f.categoria or "—", estilo_celda),
            Paragraph(f.ubicacion or "—", estilo_celda),
            str(f.stock), str(f.minimo), str(f.faltante),
            ESTADO_TEXTO.get(f.estado, f.estado.upper()),
        ])
    anchos = [24 * mm, 82 * mm, 42 * mm, 42 * mm, 18 * mm, 18 * mm, 20 * mm, 22 * mm]
    escala = ancho_util / sum(anchos)
    tabla = Table(datos, colWidths=[a * escala for a in anchos], repeatRows=1)
    estilos = [
        ("BACKGROUND", (0, 0), (-1, 0), OSCURO),
        ("LINEBELOW", (0, 0), (-1, 0), 2, NARANJA),
        ("FONTNAME", (0, 1), (-1, -1), "Helvetica"), ("FONTSIZE", (0, 1), (-1, -1), 8.5),
        ("TEXTCOLOR", (0, 1), (-1, -1), OSCURO),
        ("ALIGN", (4, 0), (6, -1), "RIGHT"), ("ALIGN", (7, 0), (7, -1), "CENTER"),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ("LEFTPADDING", (0, 0), (-1, -1), 6), ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ("LINEBELOW", (0, 1), (-1, -1), 0.4, GRIS_LINEA),
        ("FONTNAME", (7, 1), (7, -1), "Helvetica-Bold"),
    ]
    for i, f in enumerate(filas, start=1):
        if i % 2 == 0:
            estilos.append(("BACKGROUND", (0, i), (-1, i), GRIS_ZEBRA))
        fondo, texto = (ROJO_SUAVE, ROJO) if f.estado == "agotado" else (AMBAR_SUAVE, AMBAR)
        estilos += [("BACKGROUND", (7, i), (7, i), fondo), ("TEXTCOLOR", (7, i), (7, i), texto)]
    tabla.setStyle(TableStyle(estilos))

    historia = [kpis, Spacer(1, 7 * mm), tabla]
    doc.build(
        historia,
        onFirstPage=lambda c, d: _encabezado_pdf(c, d, "Informe de Abastecimiento", generado_por, fecha),
        onLaterPages=lambda c, d: _encabezado_pdf(c, d, "Informe de Abastecimiento", generado_por, fecha),
        canvasmaker=_LienzoNumerado,
    )
    return buffer.getvalue()


# ------------------------------------------------------------------------- Excel
def generar_xlsx_abastecimiento(filas: list[FilaAbastecimiento], generado_por: str, fecha: datetime) -> bytes:
    libro = Workbook()
    hoja = libro.active
    hoja.title = "Abastecimiento"
    hoja.sheet_view.showGridLines = False

    naranja, oscuro = "E8600C", "1A1D23"
    borde = Border(bottom=Side(style="thin", color="D9DCE1"))
    n_cols = len(COLUMNAS)

    # Banda de título
    hoja.merge_cells(start_row=1, start_column=1, end_row=1, end_column=n_cols)
    hoja["A1"] = "Informe de Abastecimiento"
    hoja["A1"].font = Font(name="Calibri", size=18, bold=True, color="FFFFFF")
    hoja["A1"].fill = PatternFill("solid", fgColor=oscuro)
    hoja["A1"].alignment = Alignment(vertical="center", indent=1)
    hoja.row_dimensions[1].height = 34
    hoja.merge_cells(start_row=2, start_column=1, end_row=2, end_column=n_cols)
    hoja["A2"] = "Materiales con stock bajo o agotado · Kronos Inventory Control"
    hoja["A2"].font = Font(name="Calibri", size=10, color="C9CDD3")
    hoja["A2"].fill = PatternFill("solid", fgColor=oscuro)
    hoja["A2"].alignment = Alignment(indent=1)
    for col in range(1, n_cols + 1):
        hoja.cell(row=3, column=col).fill = PatternFill("solid", fgColor=naranja)
    hoja.row_dimensions[3].height = 4

    hoja["A4"] = f"Emitido: {fecha:%d/%m/%Y %H:%M}   ·   Generado por: {generado_por}"
    hoja["A4"].font = Font(name="Calibri", size=9, italic=True, color="4A5058")

    # Encabezado de la tabla (fila 6)
    fila_cab = 6
    for i, nombre in enumerate(COLUMNAS, start=1):
        c = hoja.cell(row=fila_cab, column=i, value=nombre)
        c.font = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor=oscuro)
        c.alignment = Alignment(horizontal="center" if i >= 5 else "left", vertical="center", indent=0 if i >= 5 else 1)
    hoja.row_dimensions[fila_cab].height = 24

    # Datos
    for n, f in enumerate(filas, start=1):
        fila = fila_cab + n
        valores = [f.codigo or "—", f.nombre, f.categoria or "—", f.ubicacion or "—", f.stock, f.minimo,
                   f"=MAX(F{fila}-E{fila},0)", ESTADO_TEXTO.get(f.estado, f.estado.upper())]
        for i, v in enumerate(valores, start=1):
            c = hoja.cell(row=fila, column=i, value=v)
            c.font = Font(name="Calibri", size=10, color=oscuro)
            c.border = borde
            c.alignment = Alignment(horizontal="center" if i >= 5 else "left", vertical="center", indent=0 if i >= 5 else 1, wrap_text=(i == 2))
            if n % 2 == 0:
                c.fill = PatternFill("solid", fgColor="F4F5F7")
        estado = hoja.cell(row=fila, column=8)
        if f.estado == "agotado":
            estado.fill, estado.font = PatternFill("solid", fgColor="FDECEA"), Font(name="Calibri", size=10, bold=True, color="C0392B")
        else:
            estado.fill, estado.font = PatternFill("solid", fgColor="FEF3DC"), Font(name="Calibri", size=10, bold=True, color="B7791F")
        hoja.row_dimensions[fila].height = 20 if len(f.nombre) <= 60 else 32

    # Totales con fórmulas (se actualizan si el usuario edita la hoja)
    primera, ultima = fila_cab + 1, fila_cab + len(filas)
    fila_tot = ultima + 2
    etiquetas = [
        ("Materiales en alerta", f"=COUNTA(B{primera}:B{ultima})"),
        ("Agotados", f'=COUNTIF(H{primera}:H{ultima},"AGOTADO")'),
        ("Con stock bajo", f'=COUNTIF(H{primera}:H{ultima},"STOCK BAJO")'),
        ("Unidades faltantes al mínimo", f"=SUM(G{primera}:G{ultima})"),
    ]
    for i, (etq, formula) in enumerate(etiquetas):
        a = hoja.cell(row=fila_tot + i, column=1, value=etq)
        a.font = Font(name="Calibri", size=10, bold=True, color=oscuro)
        hoja.merge_cells(start_row=fila_tot + i, start_column=1, end_row=fila_tot + i, end_column=3)
        v = hoja.cell(row=fila_tot + i, column=4, value=formula)
        v.font = Font(name="Calibri", size=11, bold=True, color=naranja)
        v.alignment = Alignment(horizontal="left")

    # Formato de hoja
    for i, ancho in enumerate([14, 58, 26, 26, 10, 10, 11, 16], start=1):
        hoja.column_dimensions[get_column_letter(i)].width = ancho
    hoja.freeze_panes = hoja.cell(row=fila_cab + 1, column=1)
    hoja.auto_filter.ref = f"A{fila_cab}:{get_column_letter(n_cols)}{ultima}"
    hoja.page_setup.orientation = "landscape"
    hoja.page_setup.fitToWidth = 1
    hoja.page_setup.fitToHeight = 0
    hoja.sheet_properties.pageSetUpPr.fitToPage = True
    hoja.print_title_rows = f"{fila_cab}:{fila_cab}"

    salida = io.BytesIO()
    libro.save(salida)
    return salida.getvalue()


def generar_pdf_tabla(titulo: str, columnas: list[str], filas: list[list], generado_por: str, fecha: datetime) -> bytes:
    """PDF sencillo con una tabla (reportes guardados que no son el informe de abastecimiento)."""
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=landscape(A4), leftMargin=14 * mm, rightMargin=14 * mm,
                            topMargin=14 * mm, bottomMargin=14 * mm, title=titulo)
    estilo_celda = ParagraphStyle("celda", fontSize=8, leading=10)
    estilo_titulo = ParagraphStyle("titulo", fontSize=15, leading=19, textColor=OSCURO, spaceAfter=3)
    estilo_sub = ParagraphStyle("sub", fontSize=8.5, leading=11, textColor=GRIS_TEXTO, spaceAfter=8)
    datos = [[Paragraph(f"<b>{c}</b>", estilo_celda) for c in columnas]]
    datos += [[Paragraph(str("" if v is None else v), estilo_celda) for v in fila] for fila in filas]
    tabla = Table(datos, repeatRows=1)
    tabla.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#F3E3D7")),
        ("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#CFCFCF")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
    ]))
    doc.build([
        Paragraph(titulo, estilo_titulo),
        Paragraph(f"Generado por {generado_por} · {fecha:%d/%m/%Y %H:%M} · {len(filas)} registro(s)", estilo_sub),
        tabla if filas else Paragraph("Sin registros para mostrar.", estilo_sub),
        Spacer(1, 4 * mm),
    ])
    return buffer.getvalue()

