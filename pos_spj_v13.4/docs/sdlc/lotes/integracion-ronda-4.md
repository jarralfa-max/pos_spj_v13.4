# Integración ronda 4 (rama `fix/integracion-ronda-4`, base `db98a3f0`)

Bitácora viva: se actualiza tras cada paso (puede cortarse por límites de uso).

Los 8 lotes salen de `e70ae22a`; la base `db98a3f0` sólo agrega `BACKLOG.md` y el intent de SDLC-CORE-014 (`89ed7700`, `db98a3f0`). Ningún lote toca `BACKLOG.md`.

Entorno: Python 3.13.12; `PYTHONPATH` con rutas `C:/...` al worktree (`pos_spj_v13.4` y la raíz); se comprobó que `whatsapp_service` y `backend` se cargan del worktree. `QT_QPA_PLATFORM=offscreen`, `-p no:cacheprovider`.

Nota de entorno: el equipo se suspendió ~5 h durante la verificación del lote 27 (corrida iniciada 07:44, reanudada hacia las 12:44); las corridas en curso se reanudaron solas. Volvió a suspenderse de 13:13 a 15:14 (eventos Kernel-Power 42 / Power-Troubleshooter 1 del registro del sistema). Desde las 15:17 corre un proceso temporal de PowerShell que pide `SetThreadExecutionState(ES_CONTINUOUS|ES_SYSTEM_REQUIRED)` (máx. 6 h; se termina al cerrar la integración) para que el equipo no se suspenda durante las pruebas; no cambia la configuración de energía.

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

## Pruebas de cierre (HEAD de la rama)

Comparación de fallos: punta del lote sospechoso en un `git worktree` temporal (`spj-wt/tmp-r4`, se retira al terminar) y árbol de `db98a3f0` extraído con `git archive`.

| Área | Rutas | Resultado | Fallos y origen |
|---|---|---|---|
| WhatsApp `whatsapp_service/tests` | completo | **1077 passed** | — |
| WhatsApp lado ERP | `test_wa003/029/034/035/038`, `test_whatsapp_startup_regression`, `test_490_…` | **31 passed** | — |
| Ventas/POS | `tests/unit/sales_pos`, `tests/unit/test_sales*.py`, `test_core012_sale_*`, IDEM-005, `tests/unit/pricing`, `tests/integration/sales`, `tests/integration/pricing`, `test_sales_checkout_settles_everything`, `test_pricing_channels_validity_minimum`, `test_sales_pos_reverse_reconstruction` | **1098 passed, 5 failed, 1 xpassed** | Ninguno lo causa la integración (los 4 últimos fallan igual en la punta de `fix/lote-29`, `23033ec6`). (1) `test_sales_payment.py::…test_credit_approved_records_payment_and_registers_cxc`: preexistente, falla igual en `db98a3f0`. (2) `test_sales_ticket_snapshot.py::test_the_reprint_is_the_original_ticket_marked`: **lo introduce el lote 29** (pasa en `db98a3f0`): SDLC-CORE-006 hizo que el payload del ticket lleve `Decimal`, y la reimpresión sale del snapshot JSON (texto), así que `reprint["payload"] == original["payload"]` ya no se cumple (`'1'` vs `Decimal('1')`). (3) `test_sales_checkout_settles_everything.py::test_con_autorizacion_y_motivo_se_cobra_y_queda_negativo_y_auditado`: en `db98a3f0` era xfail (`known_failures.txt`, SDLC-CORE-011); el lote 29 retiró su línea y ahora falla por otra causa («no tiene el permiso POS.venta.sin_existencia»). (4)(5) `test_pricing_channels_validity_minimum.py::test_otro_usuario_con_permiso_y_motivo_autoriza_y_queda_auditado` y `::test_bajo_el_minimo_sin_motivo_no_se_autoriza`: preexistentes (en `db98a3f0` fallan 3; el lote 29 arregló una), ahora por «POS.descuento.sobrescribir». No se tocaron: no son de la integración (pregunta abierta 1) |
| Pagos | `tests/integration/payments`, `tests/unit/domain/payments` | **88 passed** | — |
| Finanzas | `tests/integration/finance`, `tests/unit/finance`, CORE-006 unit | **430 passed** | — |
| Activos + shell | `tests/unit/assets`, `tests/integration/test_asset*.py`, `test_assets_*.py`, `tests/integration/shell`, `tests/unit/shell` | **954 passed** | — |
| UI / sidebar / sesión | `tests/ui/shell`, `test_side_nav_deep_link_reveals_group`, `test_login_window`, `test_authentication_coordinator` | **158 passed** | — |
| Núcleo / configuración | `tests/integration/configuracion`, `tests/unit/configuracion`, `tests/integration/bootstrap`, `tests/unit/bootstrap`, `tests/integration/migrations`, `tests/test_migration_audit.py`, `tests/integration/integrations`, `tests/integration/settings`, `tests/unit/settings` | **1219 passed** (8191 s: incluye las 2 h de suspensión del equipo) | — |
| Sync / central / seguridad / logística | `tests/unit/security`, `tests/integration/security`, `tests/unit/central_sync`, `tests/integration/central_sync`, `tests/integration/central_pg` (saltadas sin PG), `tests/integration/sync`, `tests/integration/offline`, `tests/unit/offline`, `tests/unit/logistics`, `tests/integration/logistics` | **795 passed, 2 failed, 8 skipped** | Preexistentes, ninguno de la integración: (1) `test_logistics_qr_secret_store.py::test_dead_configuration_keys_are_retired_and_nothing_reads_them` falla igual en `db98a3f0` (el mismo de las rondas anteriores). (2) `test_container_labels_qr_20261017.py::test_preview_decodes_with_the_same_reader_the_phone_uses` (`TIMEOUT` del lector en el navegador): intermitente y dependiente de la carga del equipo; en `db98a3f0` pasó 2 de 3 veces y falló 1 con el mismo `TIMEOUT`; en HEAD falló en la corrida del área y en su repetición |
| Inventario | `tests/unit/inventory`, `tests/integration/inventory` | **869 passed** | — |

### `tests/architecture` archivo por archivo

Los 279 archivos `test_*.py`, cada uno en su propio proceso con tope de 600 s, en dos procesos en paralelo. **Ninguno pasó del tope** (el más lento: `test_clean_birth_guardrails.py`, 268 s; `test_uuidv7_cutover_protection.py` y `test_no_schema_changes_outside_migrations.py` corrieron dentro de pytest: 10 s y 8 s). Suma: **984 passed, 18 xfailed, 1 xpassed, 4 failed**. Los 18 xfailed son los de `known_failures.txt`; el xpassed es `test_whatsapp_runtime_imports::test_import_is_independent_of_desktop…` (el mismo de la ronda 3: su línea de `known_failures.txt` puede retirarse). `test_known_failures_only_shrink` y `test_standalone_migrations_registered` pasan.

Los 4 fallos **no los causa la integración**: cada uno pasa en `db98a3f0` (árbol extraído) y falla igual en la punta del lote que lo introduce (worktree temporal):

| Guardia | Lote | Detalle |
|---|---|---|
| `test_no_schema_changes_outside_migrations.py::test_no_create_or_alter_table_outside_migrations` | 25 (`74ba95e2`) | `pricing_schema.py`: 10 `CREATE TABLE`, permitido 9 — la tabla nueva `product_price_revision` (SDLC-PRICE-001, migración 525) no subió su conteo en `tests/architecture/allowlists.py` (el lote 27 sí lo hizo para Activos) |
| `test_sales_single_completion_path.py::test_use_cases_load_sales_only_through_the_branch_scoped_loader` | 25 (`74ba95e2`) | `backend/application/sales/use_cases/suspension_sweep_use_cases.py` (SDLC-SALES-004) carga ventas con `uow.sales.get(` en vez del cargador con alcance de sucursal de `_base.py` |
| `test_no_monetary_real_schema.py::test_legacy_migration_baseline_is_not_stale` | 29 (`23033ec6`) | trinquete desactualizado por avance: real 340, base 369 (SDLC-CORE-004 borró migraciones legacy con columnas `REAL`); pide bajar `_MIGRATIONS_LEGACY_BASELINE` a 340 |
| `test_no_monetary_float.py::test_baseline_has_no_stale_entries` | 29 (`23033ec6`) | trinquete desactualizado por avance: `backend` real 5, base 16 (SDLC-CORE-006); pide bajar la base a 5 |

Los lotes 25 y 29 no completaron `tests/architecture` en su máquina (sus reportes lo dicen), por eso no los vieron.

## Commits de arreglo de la integración

En las pruebas de cierre ningún fallo lo causó la integración (todos fallan igual en `db98a3f0` o en la punta del lote que los introduce). Después, el orquestador pidió arreglar en esta rama los rojos de los lotes 25 y 29: ver «Fase B» al final.

## Limpieza

- Worktree temporal `spj-wt/tmp-r4` retirado (`git worktree remove` + `prune`).
- Proceso temporal anti-suspensión detenido.
- Bases temporales, árbol extraído de `db98a3f0` y bitácoras de pytest: sólo en el directorio temporal de la sesión.
- `BACKLOG.md` sin cambios (ningún lote lo tocó).

## Preguntas abiertas (para el responsable)

1. **Fallos introducidos por lotes (no por la integración), sin arreglar aquí:**
   - Lote 25: (a) subir a 10 el conteo de `pricing_schema.py` en `tests/architecture/allowlists.py` (la tabla es DDL canónico de Precios creado por la 525); (b) `suspension_sweep_use_cases.py` debe cargar la venta por el cargador con alcance de sucursal (o justificarse en la guardia: el barrido corre en nombre de quien suspendió).
   - Lote 29: (c) bajar los trinquetes `_MIGRATIONS_LEGACY_BASELINE` (369→340) y la base de `backend` en `test_no_monetary_float` (16→5); (d) `test_sales_ticket_snapshot.py::test_the_reprint_is_the_original_ticket_marked`: con CORE-006 el payload impreso lleva `Decimal` y el de la reimpresión (snapshot JSON) texto; hay que decidir si el snapshot se compara normalizado o si el payload se serializa igual en ambos caminos; (e) `test_sales_checkout_settles_everything.py::test_con_autorizacion_y_motivo_se_cobra_y_queda_negativo_y_auditado` salió de `known_failures.txt` pero ahora falla por el permiso `POS.venta.sin_existencia` del autorizador; y (f) siguen 2 de `test_pricing_channels_validity_minimum.py` (permiso `POS.descuento.sobrescribir`), que ya fallaban en `db98a3f0`.
   ¿Se arreglan en un commit de seguimiento sobre esta rama de integración o vuelven a sus lotes? → **Respuesta del orquestador (2026-12-09): en esta rama.** Hecho en la Fase B, salvo (f), que se deja anotada.
2. **Lote 29, pregunta 7 (versión de esquema de estación):** con la numeración de lotes fusionada, el target queda en **527** y una base migrada desde `db98a3f0` corre 486–527 de una vez (verificado arriba); el máximo numérico es el que compara el actualizador. Sin efecto observado en esta integración, pero la decisión sigue abierta.
3. **`test_whatsapp_runtime_imports` (xpassed):** su entrada de `known_failures.txt` puede retirarse (igual que en la ronda 3). → Retirada en la Fase B (SDLC-CORE-013, decisión del 2026-12-02).
4. `p009` no se corrió contra PostgreSQL (sin `SPJ_TEST_PG_DSN`): queda para el job `central-postgres`.
5. Las preguntas de cada lote (25: PRICE-002; 26: WA-019/036; 27: ASSET-019 y supuestos; 28; 29: 1–7; 31: UI-017; 32) siguen en sus reportes `docs/sdlc/lotes/lote-N.md`; la integración no las resuelve.

## Fase B — arreglos en esta rama (orden del orquestador, 2026-12-09)

Un commit por arreglo, `fix(<área>): … [integración ronda 4]`. Las ramas `fix/lote-N` no se tocaron.

| # | Commit | Qué | Antes | Después |
|---|---|---|---|---|
| 1 | `d3e65a8c` | `tests/architecture/allowlists.py`: `pricing_schema.py` 9 → 10 por `product_price_revision`. Verificado: `create_pricing_schema` sólo lo llaman las migraciones registradas 149, 150, 259 y 525 | `test_no_schema_changes_outside_migrations`: 1 failed (10 violaciones, permitido 9) | 1 passed |
| 2 | `046331b8` | Barrido de suspendidas (SDLC-SALES-004). **Se eligió la excepción nombrada en lugar de `_load_sale`.** `_load_sale` exige usuario y verificador de sesión, y el barrido no tiene ninguno: `ExpireSuspendedSalesUseCase()` en el ciclo periódico y en `CASH_SHIFT_CLOSED`, y así también en sus 4 pruebas. Usar como actor a quien suspendió, con `AuthorizerPermissionChecker`, dejaría sin expirar —y con su reserva— las ventas de un usuario dado de baja o cambiado de sucursal, contra la decisión del 2026-11-02. La guardia tiene ahora `NAMED_EXCEPTIONS`: archivo → número exacto de `uow.sales.get(` tolerados + motivo; una llamada más vuelve a fallar. Otra prueba fija la comparación de sucursal: el barrido compara la venta recargada con la sucursal a la que se acotó (cierre de caja). Prueba nueva `test_la_venta_recargada_de_otra_sucursal_no_se_expira`: sin la comparación, 1 failed; con ella, 1 passed | `test_sales_single_completion_path`: 1 failed, 2 passed | 4 passed; SALES-004 + suspensión + cableado de lealtad: 36 passed |
| 3 | `489de28b` | Trinquetes: `_MIGRATIONS_LEGACY_BASELINE` 369 → 340; `backend` en `test_no_monetary_float` 16 → 5 (sólo encogen) | 2 failed («Baseline desactualizado») | 9 passed |
| 4 | `1823ab9d` | Foto del ticket (`receipt_snapshot_repository.py`): cada `Decimal` se guarda etiquetado (`{"$decimal": "100.00"}`) y se lee como el mismo `Decimal`; fotos anteriores (float, sin etiqueta) se leen igual. Sólo el repositorio lee `sale_receipt_snapshots`. La prueba no se tocó. Prueba nueva `tests/unit/test_receipt_snapshot_decimal_roundtrip.py` (3) | `test_the_reprint_is_the_original_ticket_marked`: 1 failed (`'1'` vs `Decimal('1')`) | 2 passed (el archivo); `tests/integration/sales` + nuevas: 211 passed |
| 5 | `c0b7be9c` | **Causa:** el lote 29 agregó `usuarios.sucursal_id` al fixture pero seguía insertando al gerente sin sucursal. Con la columna se activa el alcance por roles (`AccessScopeResolver`, SDLC-ARQ-SCOPE-001) y el rol principal sólo vale en la sucursal propia. El gerente no tenía rol en la sucursal de la venta y `AuthorizerPermissionChecker` negaba `POS.venta.sin_existencia`. Es defecto del fixture, no del producto: un usuario real tiene su sucursal. Ahora el autorizador nace con la sucursal de la venta. La prueba no volvió a `known_failures.txt` | `test_con_autorizacion_y_motivo_se_cobra_y_queda_negativo_y_auditado`: failed («no tiene el permiso POS.venta.sin_existencia») | passed; el archivo: 19 passed (el caso `sin_permiso` ahora se niega por permiso, no por alcance) |
| 7 | `814156d2` | Sale de `known_failures.txt` `test_whatsapp_runtime_imports::test_import_is_independent_of_desktop…` (decisión del 2026-12-02, SDLC-CORE-013) | XPASS | PASSED; `test_known_failures_only_shrink`: 2 passed |

Punto 6 (sin cambios, anotados): las 2 de `test_pricing_channels_validity_minimum.py` (preexistentes: 3 en `db98a3f0`), el `TIMEOUT` intermitente de `test_container_labels_qr_20261017.py::test_preview_decodes…` y `test_logistics_qr_secret_store.py::test_dead_configuration_keys…`. Observación sin verificar: `test_pricing_channels_validity_minimum.py:222` inserta al gerente sin `sucursal_id` aunque la columna existe, el mismo patrón que el punto 5.

### Corridas tras la Fase B (HEAD `814156d2`)

| Corrida | Resultado |
|---|---|
| `compileall` | rc=0 |
| Ventas/POS (mismas rutas que el cierre) | **1101 passed, 3 failed, 1 xpassed** (antes 1098/5/1). Quedan `test_sales_payment.py::…credit_approved…` (preexistente en `db98a3f0`) y las 2 de `test_pricing_channels_validity_minimum.py` (preexistentes). El xpassed es `test_sales_pos_visual_validation.py::…checkout_width…` (SDLC-UI-031, en `known_failures.txt`, depende de la geometría del monitor) |
| Inventario | 869 passed |
| Arquitectura afectada (`test_no_schema_changes_outside_migrations`, `test_sales_single_completion_path`, `test_no_monetary_real_schema`, `test_no_monetary_float`, `test_known_failures_only_shrink`, `test_whatsapp_runtime_imports`, `test_standalone_migrations_registered`, `test_derived_operation_ids_are_uuids`, `test_uuid_identity_guard`) | **31 passed** |
| SALES-004 / suspensión / cableado (`test_sales004_*`, `test_sales_suspension`, `test_sdlc_loy_001_coupon_expiry`, `test_loyalty_live_wiring`, guardia) | 36 passed |
| F821 en los 9 `.py` de la Fase B | 0 |

## Fase C — ajustes de los lotes del 2026-12-09 (base `25ff1dda`)

### Merges (`merge(integracion): fix/lote-N [ronda 4, fase C]`)

| Lote | Punta | Commit de merge | Conflictos | Notas |
|---|---|---|---|---|
| 25 | `9a7911b2` (`589bd9aa`: la expiración escribe en `audit_logs` con actor `sistema`, en la misma unidad de trabajo) | `39e13200` | ninguno | `suspension_sweep_use_cases.py` se fusionó solo y conserva las dos cosas: la comparación de sucursal y la excepción nombrada de la Fase B (`expected_branch_id`, líneas 152/161/172), y la fila de `audit_logs` del lote (`record_sales_audit_entry` con `SYSTEM_ACTOR`, línea 218). `uow.sales.get(` aparece **exactamente 1 vez** en el archivo (`grep -c`), igual a lo que tolera `NAMED_EXCEPTIONS`; `test_sales_single_completion_path` pasa |
| 26 | `7c1efee8` (`d0f23393`: `redact_event_payload` en `wa_event_log`) | `561f33aa` | ninguno | — |
| 27 | `fc55ac85` (`b9d90ee1`: OT vs activo en tránsito; sin migración) | `8e74ed9f` | ninguno | — |
| 29 | `a439744b` (`67f591fa`: salto de la estación, respaldo previo, `published.py`, `test_migrations_above_published.py`, `scripts/release/record_published_migrations.py`) | `9d2c4f25` | `MIGRATION_LOG.md` (después de la entrada 507: bloque 525–527 contra la adenda «Se conserva» de la 507 y la sección «Estación que salta a la versión máxima») | Ambos lados: la adenda y la sección del lote 29 quedan pegadas a la 507 y antes de 525–527; cada entrada una vez. `engine.py` se fusionó solo: el registro integrado sigue igual (…485, 486, 490, 495–500, 505–507, 525–527) y pasa la guardia de orden numérico, que ahora cubre todo el carril (`test_standalone_migrations_registered`: passed) |

### Detectores (tras los 4 merges)

- `compileall`: rc=0. Marcadores de conflicto en HEAD: 0.
- Líneas agregadas por cada rama (desde `e70ae22a`) ausentes en HEAD: 0 en 26, 27, 28, 29, 30, 31 y 32. En el lote 25 faltan 2, y son las dos firmas que la Fase B cambió a propósito (`046331b8`): `released_by=released_by):` → `…, expected_branch_id=branch_id):` y `released_by: dict | None = None) -> bool:` → con `expected_branch_id`. No es pérdida. Sigue ausente el archivo borrado y justificado en la fila 5 de la Fase A.
- F821 en los 21 `.py` que cambió la Fase C: 0.

### Migraciones (motor oficial, bases temporales nuevas, `foreign_keys=ON`)

| Base | Resultado |
|---|---|
| `db98a3f0` (la misma de la Fase A) + motor de HEAD | corren 486, 490, 495–500, 505, 506, 507, 525, 526, 527 (14); 384 versiones, 1767 objetos, sha `feb744fe3d5f`; integridad ok, FK vacío; target 527 |
| Segunda corrida | 0 migraciones, mismo sha |
| Nueva con el motor de HEAD | 384 versiones, 1767 objetos, sha `ec82884999cf`; integridad ok, FK vacío |
| Segunda corrida | 0 migraciones, mismo sha |

Mismos sha que la Fase A: la Fase C no cambia esquema. La diferencia de texto de `sales_outbox` es la de la Fase A (sha estructural igual).

### Pruebas (HEAD `9d2c4f25`)

| Suite | Antes (Fase B) | Después (Fase C) | Fallos y origen |
|---|---|---|---|
| Ventas/POS | 1101 passed, 3 failed, 1 xpassed | **1105 passed, 3 failed, 1 xpassed** | Los 3 preexistentes de la Fase B (`test_sales_payment::…credit_approved…` y 2 de `test_pricing_channels_validity_minimum`). +4: las pruebas nuevas del lote 25 |
| Inventario | 869 passed | **869 passed** | — |
| `whatsapp_service/tests` | 1077 passed | **1092 passed** | — (+15 del lote 26) |
| Activos + shell | 954 passed | **993 passed** | — (+39 del lote 27) |
| Migraciones / bootstrap / software_distribution (`tests/integration/migrations`, `tests/integration/bootstrap`, `tests/unit/bootstrap`, `tests/unit/software_distribution`, `tests/integration/software_distribution`, `tests/test_migration_audit.py`) | — | **528 passed** | — |
| `tests/architecture`: 41 archivos de migraciones, ventas, activos y monetarios (`test_*migration*`, `test_sales*`, `test_asset*`, `test_no_monetary*`, `test_no_schema_changes_outside_migrations`, `test_clean_birth_guardrails`, `test_uuid_cutover_migration_gated`, `test_known_failures_only_shrink`; incluye la nueva `test_migrations_above_published`) | — | **138 passed** | — |

**Commits de arreglo en la Fase C: ninguno**, porque nada lo causó la integración. Durante las corridas volvió a correr el proceso anti-suspensión temporal (3 h máx.); ya está detenido.
