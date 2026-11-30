"""materiales: columna activo (se desactivan en vez de eliminarse)

Revision ID: f6b0c4d8e2a3
Revises: e5a9b3c7d1f2
Create Date: 2026-11-30 20:00:00.000000

Qué hace:
- inventarios: columna `activo` (por defecto verdadero). Un material desactivado conserva su historial
  (movimientos, ventas, órdenes) pero ya no se vende ni genera alertas ni informes.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'f6b0c4d8e2a3'
down_revision: Union[str, Sequence[str], None] = 'e5a9b3c7d1f2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        'inventarios',
        sa.Column('activo', sa.Boolean(), nullable=False, server_default=sa.true()),
    )


def downgrade() -> None:
    op.drop_column('inventarios', 'activo')
