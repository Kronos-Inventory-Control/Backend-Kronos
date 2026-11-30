"""F. Proveedores."""

from app.domain.exceptions import ProveedorConHistorialError


def validar_proveedor_eliminable(cantidad_ordenes: int) -> None:
    """
    Trigger evitarEliminarProveedor: un proveedor con órdenes de compra registradas
    no se elimina (se desactiva), para no perder el historial de abastecimiento.
    """
    if cantidad_ordenes > 0:
        raise ProveedorConHistorialError(
            "No se puede eliminar el proveedor porque tiene órdenes de compra registradas. "
            "Desactívalo en su lugar."
        )
