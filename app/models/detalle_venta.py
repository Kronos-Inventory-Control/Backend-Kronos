"""Tabla `detalleVentas`: cada producto de un pedido de cliente, con su estado."""

from decimal import Decimal

from sqlalchemy import CheckConstraint, ForeignKey, Integer, Numeric, String
from sqlalchemy.orm import Mapped, mapped_column

from app.infrastructure.database.base import Base


class DetalleVenta(Base):
    __tablename__ = "detalleVentas"
    __table_args__ = (
        CheckConstraint("cantidad > 0", name="ck_detalleventas_cantidad_positiva"),
        CheckConstraint("precioUnitario >= 0", name="ck_detalleventas_precio_no_negativo"),
    )

    idDetalleVenta: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
        autoincrement=True,
        comment="Llave primaria. Código numérico único para identificar de forma individual cada renglón o artículo dentro de una orden de compra.",
    )

    subTotal: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        nullable=False,
        comment="Monto parcial calculado para este artículo en específico.",
    )

    cantidad: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        comment="Número de unidades vendidas de este artículo específico en esta venta.",
    )

    precioUnitario: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        nullable=False,
        comment="Precio al que se vendió cada unidad del artículo en ese momento.",
    )

    venta_idVenta: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("ventas.idVenta", name="fk_detalleVenta_venta1"),
        nullable=False,
        comment="Clave foránea que agrupa este detalle dentro del código de venta general.",
    )

    inventario_codInventario: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("inventarios.id", name="fk_detalleVenta_inventario1"),
        nullable=False,
        comment="Clave foránea que descuenta el producto del inventario.",
    )

    codigo: Mapped[str | None] = mapped_column(
        String(45),
        nullable=True,
        comment="Código del pedido del cliente (ej. PED-123456-1).",
    )
    estado: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="pendiente",
        server_default="pendiente",
        comment="Estado del pedido: pendiente, confirmada o rechazada.",
    )
    observacion: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
        comment="Observación del jefe al confirmar o rechazar el pedido.",
    )
