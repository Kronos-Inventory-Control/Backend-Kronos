"""D. Garantías."""

from collections.abc import Sequence
from datetime import datetime

from app.domain.enums.estados import EstadoGarantia
from app.domain.enums.user_role import UserRole
from app.domain.exceptions import PermisoDenegadoError, SolicitudInvalidaError
from app.domain.exceptions import GarantiaInvalidaError, TransicionInvalidaError

# D5: enviado -> en revisión -> resuelto. Una garantía resuelta no vuelve a revisión (D4).
TRANSICIONES: dict[EstadoGarantia, frozenset[EstadoGarantia]] = {
    EstadoGarantia.ENVIADO: frozenset({EstadoGarantia.EN_REVISION}),
    EstadoGarantia.EN_REVISION: frozenset({EstadoGarantia.RESUELTO}),
    EstadoGarantia.RESUELTO: frozenset(),
}


def normalizar_estado(valor: str | EstadoGarantia) -> EstadoGarantia:
    try:
        return EstadoGarantia(valor)
    except ValueError:
        permitidos = ", ".join(e.value for e in EstadoGarantia)
        raise TransicionInvalidaError(
            f'Estado de garantía no permitido: "{valor}". Estados válidos: {permitidos}.'
        ) from None


def validar_creacion(referencia_compra: str | int | None, fecha_solicitud: datetime | None) -> None:
    """D1 + D2: ligada a una compra/producto adquirido y con fecha de solicitud."""
    if referencia_compra is None or str(referencia_compra).strip() == "":
        raise GarantiaInvalidaError(
            "Una garantía debe estar relacionada con una compra o producto adquirido."
        )
    if fecha_solicitud is None:
        raise GarantiaInvalidaError("Una garantía debe tener una fecha de solicitud.")


def validar_transicion(actual: str | EstadoGarantia, nuevo: str | EstadoGarantia) -> None:
    """D3 + D4 + D5."""
    actual, nuevo = normalizar_estado(actual), normalizar_estado(nuevo)
    if nuevo not in TRANSICIONES[actual]:
        raise TransicionInvalidaError(
            f"No se puede pasar una garantía de «{actual.value}» a «{nuevo.value}»."
        )


def validar_observaciones_conservadas(previas: Sequence, nuevas: Sequence | None) -> None:
    """D6: una actualización puede agregar observaciones, nunca borrar las anteriores."""
    if nuevas is None:
        return
    if list(nuevas[: len(previas)]) != list(previas):
        raise GarantiaInvalidaError(
            "No se pueden eliminar ni modificar las observaciones ya registradas."
        )


def validar_detalle_existente(existe: bool) -> None:
    """Trigger garantias_BEFORE_INSERT: el detalle de venta de la garantía debe existir."""
    if not existe:
        raise GarantiaInvalidaError("El detalle de venta especificado no existe.")


# --- D7-D9: estados de la solicitud que ven las pantallas (endpoint PATCH /garantias/:id/estado) ---
ESTADOS_SOLICITUD = ("pendiente", "en_revision", "aprobada", "rechazada", "cancelada")
ESTADOS_FINALES = frozenset({"aprobada", "rechazada", "cancelada"})
ROLES_STAFF_GARANTIA = frozenset({UserRole.JEFE, UserRole.EMPLEADO, UserRole.SUPER_ADMIN})


def normalizar_estado_solicitud(valor: str | None) -> str:
    """Acepta «en revisión», «en revision» y «en_revision»; devuelve el valor guardado."""
    texto = (valor or "").strip().lower().replace("ó", "o").replace(" ", "_")
    if texto not in ESTADOS_SOLICITUD:
        raise SolicitudInvalidaError(
            f"Estado no permitido: «{valor}». Estados válidos: {', '.join(ESTADOS_SOLICITUD)}."
        )
    return texto


def validar_cambio_estado_solicitud(
    rol: UserRole, actual: str, nuevo: str, observacion: str | None = None
) -> str:
    """
    D7: quién puede cambiar el estado de una solicitud y hacia dónde.
      - Cliente: solo cancela, y solo si está pendiente.
      - Proveedor: aprueba o rechaza (las de sus órdenes).
      - Jefe, empleado o administrador: gestionan cualquier estado.
    D8: aprobada, rechazada y cancelada son estados finales.
    D9: rechazar exige el motivo.
    Primero se revisa el permiso (403), luego el flujo (409) y al final los datos (400).
    Devuelve el estado nuevo normalizado.
    """
    actual = normalizar_estado_solicitud(actual)
    nuevo = normalizar_estado_solicitud(nuevo)

    if rol == UserRole.CLIENTE:
        if nuevo != "cancelada":
            raise PermisoDenegadoError("Solo puedes cancelar tu solicitud.")
    elif rol == UserRole.PROVEEDOR:
        if nuevo not in ("aprobada", "rechazada"):
            raise PermisoDenegadoError("El proveedor solo puede aprobar o rechazar la garantía.")
    elif rol not in ROLES_STAFF_GARANTIA:
        raise PermisoDenegadoError("No tienes permiso para esta operación.")

    if nuevo != actual:
        if actual in ESTADOS_FINALES:
            raise TransicionInvalidaError(
                f"La garantía ya está «{actual}» y no admite cambios de estado."
            )
        if rol == UserRole.CLIENTE and actual != "pendiente":
            raise TransicionInvalidaError("Solo puedes cancelar una solicitud que esté pendiente.")
        if nuevo == "pendiente":
            raise TransicionInvalidaError("Una garantía no puede volver a «pendiente».")

    if nuevo == "rechazada" and not (observacion or "").strip():
        raise SolicitudInvalidaError("Para rechazar debes indicar el motivo.")
    return nuevo

