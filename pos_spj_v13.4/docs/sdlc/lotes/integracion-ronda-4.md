# Integración ronda 4 (rama `fix/integracion-ronda-4`, base `db98a3f0`)

Bitácora viva: se actualiza tras cada paso (puede cortarse por límites de uso).

Los 8 lotes salen de `e70ae22a`; la base `db98a3f0` sólo agrega `BACKLOG.md` y el intent de SDLC-CORE-014 (`89ed7700`, `db98a3f0`). Ningún lote toca `BACKLOG.md`.

Entorno: Python 3.13.12; `PYTHONPATH` con rutas `C:/...` al worktree (`pos_spj_v13.4` y la raíz); se comprobó que `whatsapp_service` y `backend` se cargan del worktree. `QT_QPA_PLATFORM=offscreen`, `-p no:cacheprovider`.

Nota de entorno: el equipo se suspendió ~5 h durante la verificación del lote 27 (corrida iniciada 07:44, reanudada hacia las 12:44); las corridas en curso se reanudaron solas.

## Fase A — merges

| Orden | Rama | Commit de merge | Conflictos | Verificación |
|---|---|---|---|---|
| 1 | `fix/lote-25` | `11e2a687` | ninguno | compileall rc=0; `test_standalone_migrations_registered` + `test_known_failures_only_shrink`: 4 passed. Focales (unit SALES-004/002, IDEM-005, suspensión, reserva, `tests/unit/pricing`; `tests/integration/pricing`, `tests/integration/sales`, migraciones 525–527): 550 passed, 3 failed — los 3 de `test_pricing_write_layer.py` (`no such column: sucursal_id`) que el lote 25 ya reportó como preexistentes en `e70ae22a` |
| 2 | `fix/lote-26` | `064a01e5` | `engine.py` (525–527 vs 490) | registro 485, 490, 525, 526, 527 en orden numérico. `MIGRATION_LOG.md` se fusionó solo (el lote 26 puso su entrada de 490 al principio del log; 525–527 al final; cada una una vez). compileall rc=0; registro + known_failures + `test_490_…`: 7 passed. `whatsapp_service/tests` completo: **1077 passed** (= lo que reportó el lote 26 tras sus ajustes; ya no hay los 13 fallos de la línea base de la ronda 3) |
| 3 | `fix/lote-27` | `26b70266` | `engine.py` (490+525–527 vs 495–500), `MIGRATION_LOG.md` (525–527 vs 495–500, mismo punto del archivo) | registro 490, 495–500, 525–527; log: bloque 495–500 antes de 525–527, cada entrada una vez (ninguno de los dos lados se tomó entero: se concatenaron en orden numérico). compileall rc=0; registro + known_failures: 4 passed. Focales (`tests/unit/assets`, `tests/integration/test_asset*.py`, `test_assets_*.py`, composición del shell, `test_event_names_integrity`): **533 passed** |
| 4 | `fix/lote-28` | `a64c018f` | `engine.py` (490–527 vs 486) | registro 485, 486, 490, …; `MIGRATION_LOG.md` se fusionó solo (entrada 486 arriba, junto a la 490: ambos lotes escribieron en la cabecera del log). compileall rc=0. Focales (registro + known_failures, `tests/integration/payments`, `tests/unit/domain/payments`, `test_processor_settlement.py`, ventas con pago electrónico, arranque/outbox, redacción, configuración/integraciones de PAY-022, `tests/integration/integrations`): **493 passed** |
| 5 | `fix/lote-29` | `683ae5d3` | `engine.py` (486–527 vs 505–507), `MIGRATION_LOG.md` (495–527 vs 505/506 y 507), y **modify/delete** en `tests/integration/integrations/test_mercadopago_credential_resolver.py` (lote 28 lo borró; lote 29 le quitó la clase de `services/mercado_pago_service.py`) | registro 486, 490, 495–500, 505–507 (con sus comentarios), 525–527; log en el mismo orden, cada entrada una vez. **Borrado de la prueba (se tomó el lado del lote 28), justificado:** las 4 pruebas que el lote 29 conservó importan `resolve_mercadopago_secret_name`, que el lote 28 eliminó del resolvedor (SDLC-PAY-022, fuente única del token; queda `resolve_mercadopago_credential`); con la versión del lote 29 la recolección falla (`1 error during collection`). El lote 29 ya había señalado que esa función no tenía llamadores; su cobertura pasó a `tests/integration/configuracion/test_mercadopago_credential_lifecycle.py` (lote 28). `git grep resolve_mercadopago_secret_name` fuera de `docs/`: sin resultados. compileall rc=0. Focales (registro ampliado de CORE-004 + known_failures, `test_sdlc_core005_dead_code_removed`, `test_uuid_cutover_migration_gated`, `test_orders_single_pipeline_ratchet`, `test_configuracion_module_architecture`, `test_hr_architecture`, `test_frontend_infrastructure_imports_ratchet`, `test_505_506_…`, `test_507_…`, `test_migration_audit`, direcciones, `tests/integration/pricing`, `test_pricing_channels_validity_minimum`, mermas born-clean, CORE-006 unit, `tests/integration/finance`, `tests/unit/finance`): **712 passed, 2 failed**. Los 2 fallos (`test_pricing_channels_validity_minimum.py::test_otro_usuario_con_permiso_y_motivo_autoriza_y_queda_auditado` y `::test_bajo_el_minimo_sin_motivo_no_se_autoriza`, «no tiene el permiso POS.descuento.sobrescribir») **no los causa la integración**: fallan igual en la punta de `fix/lote-29` (worktree temporal: 2 failed, 18 passed) y en `db98a3f0` (árbol extraído: 3 failed, 17 passed). El lote 29 arregló la tercera (fixture con `sucursal_id`); estas dos fallan ahora por otra causa (permiso del autorizador) |
| 6 | `fix/lote-30` | `71b1ca5a` | ninguno | compileall rc=0. Registro + known_failures, `tests/unit/logistics`, `test_mobile_api_host_32cfbf`, `test_mobile_api`, `test_driver_pwa_api`, `test_analytics_api`, `test_no_int_id_casts`, `test_station_never_talks_to_postgresql`, `test_permission_codes_contract`, `test_security_writes_publish`: **71 passed** |
| 7 | `fix/lote-31` | `18c674b6` | ninguno (`desktop_shell_window_composition.py`, tocado por 27, 28 y 31, se fusionó solo) | compileall rc=0. Registro + known_failures, `test_switch_session_branch`, `tests/unit/shell/sidebar`, sidebar UI/integración, navegación de Mermas, catálogo de permisos vs menú, sesión/shell (seguir sucursal, bloqueo, contexto, barra superior, controles, ventana, contratos), `test_branchless_session`, enlaces profundos, composición del shell: **219 passed** |
| 8 | `fix/lote-32` | `a7c15d23` | `MIGRATION_LOG.md` (cabecera: 490 vs p009) | ambas entradas, p009 (2026-12-08) arriba de 490 (2026-12-07), como el resto de la cabecera (más reciente primero). `PG_MIGRATIONS` se fusionó solo: p001…p008, **p009** (ningún otro lote agrega `pg`). compileall rc=0. Registro + known_failures, `tests/unit/security`, `tests/unit/central_sync`, `tests/integration/central_sync`, `tests/integration/central_pg` (saltadas sin PG), recuperación/transporte de replicación, `test_schema_versions`: **428 passed, 8 skipped** |

Registro SQLite final (desde 485): 485, 486, 490, 495–500, 505–507, 525–527; sin versiones repetidas (lo exige ya la guardia ampliada por el lote 29, que pasa). Carril `pg`: p001–p009.

### Detectores de pérdida (tras los 8 merges, HEAD `c9991f7f`)

- **Líneas agregadas por cada rama ausentes en HEAD** (diff `e70ae22a`→rama, `-U0`, cada línea agregada no vacía buscada en el archivo de HEAD): **0 en las 8 ramas**. Único archivo de una rama que no existe en HEAD: `tests/integration/integrations/test_mercadopago_credential_resolver.py` (lote 29), el borrado justificado arriba.
- **Archivos borrados por una rama que reaparecen en HEAD:** 0 (lote 26 borró 3, lote 28 borró 2, lote 29 borró 25; ninguno volvió).
- **Marcadores de conflicto** (`git grep` de `<<<<<<<`/`>>>>>>>` en HEAD): 0.
- **Nombres sin definir (F821)** en los 247 `.py` agregados/modificados por los lotes (sin pyflakes/ruff en el venv: detector con `symtable`, probado con un archivo con dos nombres sin definir, que detecta): **0 en HEAD** (0 también en esos archivos en `db98a3f0`).
- **Conflictos resueltos:** `engine.py` (lotes 26, 27, 28, 29) y `MIGRATION_LOG.md` (27, 29, 32): siempre ambos lados, en orden numérico (registro) o por fecha en la cabecera del log; el único lado tomado entero es el borrado de la prueba del resolvedor de Mercado Pago (justificado en la fila del lote 29).

### Migraciones (motor oficial `backend/infrastructure/db/migrations/engine.py::up`, bases temporales en el directorio temporal, `PRAGMA foreign_keys=ON`)

| Base | Resultado |
|---|---|
| Migrada con el árbol de `db98a3f0` (`git archive`) | 370 versiones, 1718 objetos, sha `2fe5886eb791`; `integrity_check` ok, `foreign_key_check` vacío; target 485 |
| La anterior + motor de HEAD | corren **486, 490, 495, 496, 497, 498, 499, 500, 505, 506, 507, 525, 526, 527** (14); 384 versiones, 1767 objetos, sha `feb744fe3d5f`; integridad ok, FK vacío; target 527 |
| Segunda corrida sobre la anterior | 0 migraciones, mismo sha `feb744fe3d5f` |
| Nueva con el motor de HEAD | 384 versiones, 1767 objetos, sha `ec82884999cf`; integridad ok, FK vacío |
| Segunda corrida sobre la nueva | 0 migraciones, mismo sha `ec82884999cf` |
| Registro | 384 entradas, sin versiones repetidas; carril `pg`: p001–p009 |

**Diferencia de sha entre migrada y nueva, explicada:** el único objeto con SQL distinto es `sales_outbox`: en la base migrada la 526 agrega `attempt_count`/`last_error` con `ALTER TABLE ... ADD COLUMN` (SQLite guarda `..., dispatched_at TEXT , attempt_count INTEGER NOT NULL DEFAULT 0, last_error TEXT)`), y en la nueva la tabla nace con esas columnas en su `CREATE TABLE`. Mismos objetos (ninguno sólo en una), y el sha estructural (`table_xinfo` + `foreign_key_list` + `index_list` de cada tabla) coincide: **`11f83c35f12f` en ambas** (`3cae7e05c6bc` en la base de `db98a3f0`). Es el patrón esperado de una columna agregada (como la 356); no es deriva.

`p009` sólo se registra: sin `SPJ_TEST_PG_DSN` no se corrió (queda para el job `central-postgres`).

## Pruebas de cierre (HEAD de la rama, en curso)

Comparación de fallos: punta del lote sospechoso en un `git worktree` temporal (`spj-wt/tmp-r4`, se retira al terminar) y árbol de `db98a3f0` extraído con `git archive`.

| Área | Rutas | Resultado | Fallos y origen |
|---|---|---|---|
| WhatsApp `whatsapp_service/tests` | completo | **1077 passed** | — |
| WhatsApp lado ERP | `test_wa003/029/034/035/038`, `test_whatsapp_startup_regression`, `test_490_…` | **31 passed** | — |
| Ventas/POS | `tests/unit/sales_pos`, `tests/unit/test_sales*.py`, `test_core012_sale_*`, IDEM-005, `tests/unit/pricing`, `tests/integration/sales`, `tests/integration/pricing`, `test_sales_checkout_settles_everything`, `test_pricing_channels_validity_minimum`, `test_sales_pos_reverse_reconstruction` | **1098 passed, 5 failed, 1 xpassed** | Ninguno lo causa la integración (los 4 últimos fallan igual en la punta de `fix/lote-29`, `23033ec6`). (1) `test_sales_payment.py::…test_credit_approved_records_payment_and_registers_cxc`: preexistente, falla igual en `db98a3f0`. (2) `test_sales_ticket_snapshot.py::test_the_reprint_is_the_original_ticket_marked`: **lo introduce el lote 29** (pasa en `db98a3f0`): SDLC-CORE-006 hizo que el payload del ticket lleve `Decimal`, y la reimpresión sale del snapshot JSON (texto), así que `reprint["payload"] == original["payload"]` ya no se cumple (`'1'` vs `Decimal('1')`). (3) `test_sales_checkout_settles_everything.py::test_con_autorizacion_y_motivo_se_cobra_y_queda_negativo_y_auditado`: en `db98a3f0` era xfail (`known_failures.txt`, SDLC-CORE-011); el lote 29 retiró su línea y ahora falla por otra causa («no tiene el permiso POS.venta.sin_existencia»). (4)(5) `test_pricing_channels_validity_minimum.py::test_otro_usuario_con_permiso_y_motivo_autoriza_y_queda_auditado` y `::test_bajo_el_minimo_sin_motivo_no_se_autoriza`: preexistentes (en `db98a3f0` fallan 3; el lote 29 arregló una), ahora por «POS.descuento.sobrescribir». No se tocaron: no son de la integración (pregunta abierta 1) |
| Pagos | `tests/integration/payments`, `tests/unit/domain/payments` | **88 passed** | — |
| Finanzas | `tests/integration/finance`, `tests/unit/finance`, CORE-006 unit | **430 passed** | — |
