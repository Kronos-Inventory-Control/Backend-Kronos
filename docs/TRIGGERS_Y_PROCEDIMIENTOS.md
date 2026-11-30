# Triggers, procedimientos y funciones: cómo quedaron en el esquema actual

El esquema anterior (`kronosv2`) resolvía estas reglas dentro de MySQL. En el esquema actual (SQLAlchemy +
FastAPI) cada una vive en el **backend** (capa `app/domain/rules`, probada con `pytest`) y, donde aplica,
también como **CHECK** en MySQL (migración `e5a9b3c7d1f2`) para proteger la base aunque alguien la toque directo.

## Triggers
| Trigger anterior | Ahora |
|---|---|
| `trg_validar_movimiento_before_insert` (cantidad > 0, precio >= 0, tipo válido) | Regla A5 `validar_cantidad_positiva`; el tipo es `entrada`/`salida` (validado por Pydantic); CHECK `ck_movimientos_*` |
| `trg_actualizar_stock_after_insert_entrada` | `aplicar_entrada` en `POST /movimientos/entradas` (`movimientos.py` -> `aplicar_movimiento`) |
| `movimientos_BEFORE_INSERT` (salida: valida y descuenta) | `aplicar_salida` en `POST /movimientos/salidas` y en `POST /pedidos` (venta en línea) |
| `inventario_BEFORE_INSERT` (stock no negativo) | `validar_stock_no_negativo` (el stock inicial de un material nuevo lo suma la entrada: `POST /movimientos/entradas`) + CHECK `ck_inventarios_stock_no_negativo` |
| `garantias_BEFORE_INSERT` (detalle de venta existe, estado inicial) | `validar_detalle_existente` + `validar_creacion` en `POST /garantias`; estado inicial `pendiente` |
| `evitarEliminarProveedor` | Los proveedores ya no se eliminan: `PATCH /proveedores/{id}/activo` los desactiva y conserva sus órdenes (la regla `validar_proveedor_eliminable` queda como referencia) |

## Procedimientos
| Procedimiento anterior | Ahora |
|---|---|
| `RegistrarEntrada` / `RegistrarEntradaI` (salida) | `POST /movimientos/entradas` y `POST /movimientos/salidas` (cada una con su endpoint; las dos pasan por `aplicar_movimiento`, así el stock se ajusta una sola vez: el esquema anterior sumaba dos veces) |
| `RegistrarVenta` + `AgregarProductoDetalle` | `POST /pedidos` (crea la venta, sus detalles y las salidas de stock en una transacción) |
| `RegistrarGarantia` | `POST /garantias` |

## Funciones
| Función anterior | Ahora |
|---|---|
| `fn_obtener_stock_producto` | campo `stock_actual` de `GET /materiales` |
| `fn_calcular_valor_total_inventario` | `calcular_valor_inventario` -> campo `valor_total` de `GET /materiales` |
| `ObtenerEstadoInv` | `calcular_estado_stock` -> campo `estado` (`disponible` / `bajo` / `agotado`) |
| `CalcularSubtotalDetalle` | `calcular_subtotal` (usada al crear los detalles de venta) |
