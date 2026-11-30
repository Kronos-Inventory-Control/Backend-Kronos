"""categorías y garantías: columna activo (se desactivan en vez de eliminarse)

Revision ID: a7c3e9d5f1b4
Revises: f6b0c4d8e2a3
Create Date: 2026-11-30 21:00:00.000000

Qué hace:
- categorias: columna `activo` (por defecto verdadero).
- garantias: columna `activo` (por defecto verdadero).
Ninguna de las dos se elimina; desactivarlas las oculta pero conserva el historial.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'a7c3e9d5f1b4'
down_revision: Union[str, Sequence[str], None] = 'f6b0c4d8e2a3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('categorias', sa.Column('activo', sa.Boolean(), nullable=False, server_default=sa.true()))
    op.add_column('garantias', sa.Column('activo', sa.Boolean(), nullable=False, server_default=sa.true()))


def downgrade() -> None:
    op.drop_column('garantias', 'activo')
    op.drop_column('categorias', 'activo')
