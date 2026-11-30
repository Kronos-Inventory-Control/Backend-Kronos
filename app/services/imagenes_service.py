"""
Imágenes en Cloudinary (productos y evidencias de garantía).

La subida se hace desde el backend con firma: el secreto de la API nunca llega al navegador.
Antes de subir se valida el archivo: tipo real (por sus bytes, no por la extensión) y tamaño.
"""

import io
import logging
from urllib.parse import unquote, urlparse

from fastapi import UploadFile

from app.core.config import settings
from app.domain.exceptions import ImagenInvalidaError

logger = logging.getLogger("kronos.imagenes")

CARPETA_PRODUCTOS = "kronos/productos"
CARPETA_GARANTIAS = "kronos/garantias"
FORMATOS_PERMITIDOS = ("jpg", "png", "webp")


def _configurar() -> None:
    """Carga las credenciales de CLOUDINARY_URL (cloudinary://API_KEY:API_SECRET@CLOUD_NAME)."""
    import cloudinary

    datos = urlparse(settings.cloudinary_url or "")
    # El nombre de la nube se toma del texto original (urlparse().hostname lo pasaría a minúsculas).
    nube = datos.netloc.rpartition("@")[2]
    if datos.scheme != "cloudinary" or not (datos.username and datos.password and nube):
        raise ImagenInvalidaError(
            "El servicio de imágenes no está configurado. Agrega CLOUDINARY_URL al archivo .env del backend."
        )
    cloudinary.config(
        cloud_name=nube, api_key=unquote(datos.username), api_secret=unquote(datos.password), secure=True
    )


def leer_y_validar(archivo: UploadFile) -> bytes:
    """Lee el archivo subido y comprueba que sea JPG, PNG o WebP dentro del tamaño permitido."""
    limite = settings.imagen_max_mb * 1024 * 1024
    contenido = archivo.file.read(limite + 1)
    if not contenido:
        raise ImagenInvalidaError("El archivo está vacío.")
    if len(contenido) > limite:
        raise ImagenInvalidaError(f"La imagen supera el máximo de {settings.imagen_max_mb} MB.")
    es_jpg = contenido.startswith(b"\xff\xd8\xff")
    es_png = contenido.startswith(b"\x89PNG\r\n\x1a\n")
    es_webp = contenido[:4] == b"RIFF" and contenido[8:12] == b"WEBP"
    if not (es_jpg or es_png or es_webp):
        raise ImagenInvalidaError("El archivo no es una imagen válida. Usa JPG, PNG o WebP.")
    return contenido


def subir_imagen(contenido: bytes, carpeta: str) -> tuple[str, str]:
    """Sube la imagen y devuelve (url_segura, public_id)."""
    _configurar()
    import cloudinary.uploader
    from cloudinary.exceptions import Error as CloudinaryError

    try:
        resultado = cloudinary.uploader.upload(
            io.BytesIO(contenido),
            folder=carpeta,
            resource_type="image",
            allowed_formats=list(FORMATOS_PERMITIDOS),
            use_filename=False,
            unique_filename=True,
            overwrite=False,
        )
    except CloudinaryError as error:
        logger.warning("Cloudinary rechazó la subida: %s", error)
        raise ImagenInvalidaError("No se pudo subir la imagen. Inténtalo de nuevo con otro archivo.") from error
    return resultado["secure_url"], resultado["public_id"]


def borrar_imagen(public_id: str | None) -> None:
    """Elimina la imagen de Cloudinary. Si falla no interrumpe la operación (solo queda registrado)."""
    if not public_id:
        return
    try:
        _configurar()
        import cloudinary.uploader

        cloudinary.uploader.destroy(public_id, invalidate=True)
    except Exception:  # la imagen huérfana no debe romper el borrado del registro
        logger.warning("No se pudo borrar la imagen %s de Cloudinary", public_id, exc_info=True)


def url_optimizada(url: str | None, ancho: int | None = None) -> str | None:
    """Agrega a la URL formato/calidad automáticos (f_auto,q_auto) y, si se pide, un ancho máximo."""
    if not url or "/upload/" not in url:
        return url
    transformacion = "f_auto,q_auto" + (f",w_{ancho},c_limit" if ancho else "")
    return url.replace("/upload/", f"/upload/{transformacion}/", 1)
