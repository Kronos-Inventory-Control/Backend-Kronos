"""imagenes en Cloudinary y restricciones de integridad

Revision ID: e5a9b3c7d1f2
Revises: d4f1a7c9e2b5
Create Date: 2026-11-26 18:00:00.000000

Qué hace:
- inventarios: imagenUrl e imagenPublicId (imagen del producto en Cloudinary).
- garantias: evidenciaUrl y evidenciaPublicId (foto de evidencia en Cloudinary).
- CHECK en la base de datos (equivalen a los triggers de validación del esquema anterior):
  stock, umbral y precios no negativos; cantidades de movimientos, ventas y órdenes mayores que cero.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'e5a9b3c7d1f2'
down_revision: Union[str, Sequence[str], None] = 'd4f1a7c9e2b5'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

CHECKS = (
    ('ck_inventarios_stock_no_negativo', 'inventarios', 'stock >= 0'),
    ('ck_inventarios_umbral_no_negativo', 'inventarios', 'umbralMinimo >= 0'),
    ('ck_inventarios_precio_no_negativo', 'inventarios', 'precioVenta >= 0'),
    ('ck_movimientos_cantidad_positiva', 'movimientos', 'cantidad > 0'),
    ('ck_movimientos_precio_no_negativo', 'movimientos', 'precioUnitario >= 0'),
    ('ck_detalleventas_cantidad_positiva', 'detalleVentas', 'cantidad > 0'),
    ('ck_detalleventas_precio_no_negativo', 'detalleVentas', 'precioUnitario >= 0'),
    ('ck_ordenescompra_cantidad_positiva', 'ordenesCompra', 'cantidad > 0'),
    ('ck_ordenescompra_precio_no_negativo', 'ordenesCompra', 'precioUnitario >= 0'),
)


def upgrade() -> None:
    op.add_column('inventarios', sa.Column('imagenUrl', sa.String(500), nullable=True))
    op.add_column('inventarios', sa.Column('imagenPublicId', sa.String(200), nullable=True))
    op.add_column('garantias', sa.Column('evidenciaUrl', sa.String(500), nullable=True))
    op.add_column('garantias', sa.Column('evidenciaPublicId', sa.String(200), nullable=True))
    for nombre, tabla, condicion in CHECKS:
        op.create_check_constraint(nombre, tabla, condicion)


def downgrade() -> None:
    for nombre, tabla, _ in reversed(CHECKS):
        op.drop_constraint(nombre, tabla, type_='check')
    op.drop_column('garantias', 'evidenciaPublicId')
    op.drop_column('garantias', 'evidenciaUrl')
    op.drop_column('inventarios', 'imagenPublicId')
    op.drop_column('inventarios', 'imagenUrl')
