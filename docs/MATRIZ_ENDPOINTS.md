# Matriz de endpoints (plantilla «Matriz Endpoints Taller») frente al backend

Rutas bajo `/api/v1`. La documentación interactiva está en `/docs`. «Alias» = el flujo ya existía con otro
nombre y se dejó la ruta de la plantilla apuntando a la misma lógica.

| ID | Método y ruta | Estado | Archivo |
|---|---|---|---|
| E-001 | POST /auth/register | existía | cuenta.py |
| E-002 | POST /auth/login | existía | auth.py |
| E-003 | POST /auth/logout | existía | auth.py |
| E-004 | POST /auth/password/recovery (202) | alias de /auth/forgot-password | cuenta.py |
| E-005 | POST /auth/password/reset (token en `Authorization: Bearer`, cuerpo `password` + `confirmacion`) | alias de /auth/reset-password | cuenta.py |
| E-006 | PATCH /auth/email y POST /auth/email/confirmation | alias de /auth/change-email y /auth/confirm-email | cuenta.py |
| E-008 | PATCH /perfiles/me | alias de PATCH /auth/me | cuenta.py |
| E-009 | POST /movimientos/entradas | **nuevo** (reemplaza a POST /movimientos tipo entrada) | movimientos.py |
| E-010 | POST /movimientos/salidas (409 si no hay stock) | **nuevo** (reemplaza a POST /movimientos tipo salida) | movimientos.py |
| E-011 | GET /materiales (q, idCategoria, orden, direccion, page, limit) | **nuevo** (antes GET /productos) | inventario.py |
| E-012 | GET /materiales/{id} | **nuevo** | inventario.py |
| E-013 | PATCH /materiales/{id} | **nuevo** (antes PATCH /productos/{id}) | inventario.py |
| E-014 | PATCH /materiales/{id}/activo ({"activo": bool}) | **cambió**: el material no se elimina, se activa o desactiva (antes DELETE /materiales/{id}) | inventario.py |
| E-015 | PATCH /materiales/{id}/umbral | **nuevo** | inventario.py |
| E-016 | GET /materiales/alertas (estado=bajo\|agotado) | **nuevo** | inventario.py |
| E-017 | GET /movimientos (desde, hasta, tipo, page, limit) | existía; ahora solo lectura + filtros | movimientos.py |
| E-018 | GET /reportes/previsualizacion | **nuevo** | reportes.py |
| E-019 | POST /reportes/criticos (409 sin alertas) | **nuevo** | reportes.py |
| E-020 | POST /reportes (201) | existía | reportes.py |
| E-021 | GET /reportes (page, limit) | existía; + paginación | reportes.py |
| E-022 | GET /reportes/{id}/exportacion?formato=csv\|pdf | **nuevo** | reportes.py |
| E-023 | DELETE /reportes/{id} (204) | existía | reportes.py |
| E-024 | GET /categorias | existía; ahora en su propio archivo | categorias.py |
| E-025 | POST /categorias (409 si se repite ignorando mayúsculas, tildes y espacios) | existía | categorias.py |
| E-026 | PATCH /categorias/{id}/activo ({"activo": bool}) | **cambió**: la categoría no se elimina, se activa o desactiva (al desactivarla sus materiales pasan a «Sin categoría»). GET /categorias lista solo activas (`?activo=false` las desactivadas) | categorias.py |
| E-027 | GET /materiales?q= | **nuevo** (misma ruta de E-011) | inventario.py |
| E-028 | GET /proveedores (q, activo, page, limit) | existía; + filtros | proveedores.py |
| E-029 | GET /proveedores/{id} | **nuevo** | proveedores.py |
| E-030 | POST /proveedores/registrar | **nuevo** (reemplaza a POST /proveedores; NIT, teléfono, correo y contraseña (mín. 12, se guarda cifrada con Argon2id) obligatorios, NIT único) | proveedores.py |
| E-031 | PATCH /proveedores/{id} | existía; **la contraseña ya no se puede cambiar aquí** (403 si se envía): el jefe solo la define al registrar; después solo el proveedor la cambia (Mi perfil o «Olvidé mi contraseña») | proveedores.py |
| E-032 | PATCH /proveedores/{id}/activo ({"activo": bool}) | **cambió**: el proveedor no se elimina, se activa o desactiva (antes DELETE /proveedores/{id}) | proveedores.py |
| E-033 | PATCH /proveedores/{id}/perfil | **nuevo** | proveedores.py |
| E-034 | POST /ordenes-compra (`items`; acepta también `filas`) | existía; ya no crea pedidos de clientes | ordenes.py |
| E-035 | GET /ordenes-compra (q, estado, page, limit) | existía; + filtros | ordenes.py |
| E-036 | GET /ordenes-compra/{id} (oc-N o dv-N) | **nuevo** | ordenes.py |
| E-037 | PATCH /ordenes-compra/{id}/estado (rechazar exige observación) | **nuevo** (reemplaza a PATCH /ordenes-compra/{id}) | ordenes.py |
| E-038 | POST /garantias | existía (cuerpo `filas` con los campos del proyecto, no el de la plantilla) | garantias.py |
| E-039 | GET /garantias (estado, q, page, limit) | existía; + filtros | garantias.py |
| E-040 | GET /garantias/{id} | **nuevo** | garantias.py |
| E-041b | PATCH /garantias/{id}/activo ({"activo": bool}) | **cambió**: la garantía no se elimina, se activa o desactiva (antes DELETE /garantias/{id}). GET /garantias lista solo activas | garantias.py |
| E-041 | PATCH /garantias/{id}/estado | **nuevo** (reglas D7-D9). PATCH /garantias/{id} sigue para editar el contenido y aplica las mismas reglas si cambia el estado | garantias.py |
| E-042 | GET /garantias/{id}/bitacora | **nuevo** | garantias.py |
| E-043 | GET /productos (público) | existía; ahora solo datos públicos (sin umbral ni ubicación) | tienda.py |
| E-044 | POST /pedidos | **nuevo** (reemplaza a POST /ordenes-compra con origen cliente) | tienda.py |
| E-045 | GET /historial/pedidos (también /pedidos/mios) | **nuevo** | tienda.py |

## Dónde está el carrito
El carrito **no tiene endpoints**: vive en el navegador, en el estado `carrito` de
`FrontEnd-Kronos/src/pages/clients/M_index.jsx` (agregar, quitar, cambiar cantidad y calcular el total).
Solo al pulsar «Confirmar compra» se envía a `POST /pedidos` (`confirmarCompraApi` en `src/api/inventarioApi.js`).
La columna `clientes.carritoActivo` existe en MySQL pero no se usa.

## Pendiente o distinto a la plantilla
- `GET /productos`: el filtro `ofertas` / `destacados` no existe (el modelo no guarda ese dato).
- `estado` de un material: se mantiene `disponible | bajo | agotado` (lo que ya usa el front); la plantilla dice `estable`.
- `PATCH /auth/email`: pide cédula y contraseña (no sesión) para poder cambiar el correo si se perdió el acceso al anterior.
- `POST /garantias`: conserva el cuerpo actual del proyecto.
- Vigencia de 90 días de la garantía y umbral 0 (¿se admite?): decisiones abiertas en la plantilla, sin aplicar.
- La plantilla tiene dos numeraciones para E-029/E-030 y dos rutas para E-045; aquí se siguió la matriz de la sección 4.

- `PATCH /ordenes-compra/{id}/estado`: cuando el **proveedor** confirma una orden del jefe (`oc-N`), la cantidad pedida se suma al stock del material (movimiento de entrada). Una orden confirmada ya no cambia de estado (409) y el jefe no puede confirmarla en nombre del proveedor (403).
