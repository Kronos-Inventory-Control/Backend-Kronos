
"""Cambiar identificacion usuario a BigInteger

Revision ID: 09670e768f9a
Revises: a7c3e9d5f1b4
Create Date: 2026-12-01 16:22:32.334062
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "09670e768f9a"
down_revision: Union[str, Sequence[str], None] = "a7c3e9d5f1b4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _cambiar_tipo_identificacion(tipo_anterior, tipo_nuevo):
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    tablas = inspector.get_table_names()

    claves_foraneas = []
    columnas_dependientes = {}

    # Encontrar todas las claves foráneas que apuntan a
    # usuarios.identificacion.
    for tabla in tablas:
        for fk in inspector.get_foreign_keys(tabla):
            tabla_referenciada = fk.get("referred_table")

            if not tabla_referenciada:
                continue

            if tabla_referenciada.lower() != "usuarios":
                continue

            columnas_locales = fk.get("constrained_columns") or []
            columnas_remotas = fk.get("referred_columns") or []

            if fk.get("name") is None:
                raise RuntimeError(
                    f"La clave foránea de {tabla} no tiene nombre. "
                    "No se puede modificar de forma segura."
                )

            columnas_fk = []

            for local, remota in zip(columnas_locales, columnas_remotas):
                if remota.lower() == "identificacion":
                    columnas_fk.append(local)

            if columnas_fk:
                claves_foraneas.append((tabla, fk))

                columnas_tabla = {
                    columna["name"]: columna
                    for columna in inspector.get_columns(tabla)
                }

                for nombre_columna in columnas_fk:
                    info = columnas_tabla[nombre_columna]
                    columnas_dependientes[(tabla, nombre_columna)] = info

    # Retirar temporalmente las claves foráneas.
    for tabla, fk in claves_foraneas:
        op.drop_constraint(
            fk["name"],
            tabla,
            type_="foreignkey",
        )

    # Cambiar primero las columnas que dependen de la identificación.
    for (tabla, nombre_columna), info in columnas_dependientes.items():
        op.alter_column(
            tabla,
            nombre_columna,
            existing_type=info["type"],
            type_=tipo_nuevo,
            existing_nullable=info["nullable"],
        )

    # Cambiar la llave primaria del usuario.
    op.alter_column(
        "usuarios",
        "identificacion",
        existing_type=tipo_anterior,
        type_=tipo_nuevo,
        existing_nullable=False,
        autoincrement=False,
    )

    # Restaurar las claves foráneas originales.
    for tabla, fk in claves_foraneas:
        opciones = dict(fk.get("options") or {})

        for clave in ("ondelete", "onupdate", "match"):
            if fk.get(clave) is not None:
                opciones[clave] = fk[clave]

        if fk.get("deferrable") is not None:
            opciones["deferrable"] = fk["deferrable"]

        if fk.get("initially") is not None:
            opciones["initially"] = fk["initially"]

        op.create_foreign_key(
            fk["name"],
            tabla,
            fk["referred_table"],
            fk["constrained_columns"],
            fk["referred_columns"],
            referent_schema=fk.get("referred_schema"),
            **opciones,
        )


def upgrade() -> None:
    """Ampliar identificacion de usuario a BIGINT."""

    _cambiar_tipo_identificacion(
        tipo_anterior=sa.Integer(),
        tipo_nuevo=sa.BigInteger(),
    )


def downgrade() -> None:
    """Volver identificacion de usuario a INTEGER."""

    _cambiar_tipo_identificacion(
        tipo_anterior=sa.BigInteger(),
        tipo_nuevo=sa.Integer(),
    )
