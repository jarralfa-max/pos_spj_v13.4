# Integración ronda 2: lotes 11–14, 16–19 y el cableado de SYNC-002

- **Rama:** `fix/integracion-ronda-2`. Sale de `claude/erp-financial-bounded-context-uqxz6b` en `37cd8bc7`. No se hizo push ni merge a la rama base.
- **Fuente de verdad:** las ramas locales `fix/lote-11` … `fix/lote-19` (salen de `a6ae261a`) y `fix/sync-002-cableado` (sale de `29803055`).
- **Fecha:** 2026-11-26.
- **Scripts:** los detectores, el corredor de pruebas y las bases temporales quedaron en el scratchpad de la sesión (`…/scratchpad/integracion-r2/`). Ninguno se corrió sobre una base real.

## Orden de merges

| # | Rama | Merge | Conflictos de texto | Cómo se resolvió |
|---|---|---|---|---|
| 1 | `fix/lote-18` (13c60ee5) | `05da5146` | `MIGRATION_LOG.md` | Se conservaron las dos entradas: primero la de la base (payments) y después las de 419 y 420. |
| 2 | `fix/lote-11` (eac4d51c) | `1a102d09` + `940820aa` + `f15cb85c` | `MIGRATION_LOG.md`, `migrations/engine.py` | `migrations/engine.py` se quedó como shim. 396 y 397 pasaron al registro de `backend/infrastructure/db/migrations/engine.py`, en orden. Ese archivo quedó fuera del commit del merge, así que el registro se commiteó aparte en `940820aa`: **en `1a102d09` solo, 396/397 no están registradas**. |
| 3 | `fix/lote-12` (8997335d) | `79056d0d` | `MIGRATION_LOG.md`, `migrations/engine.py` | Shim. 356, 400, 401 y 402 pasaron al motor de backend: 356 entre 354 y 357, y las otras tres después de 397. |
| 4 | `fix/lote-13` (7c532e97) | `fead0709` | — | Merge automático. |
| 5 | `fix/lote-14` (0b09ef15) | `96f8f19a` | `MIGRATION_LOG.md`, `migrations/engine.py`, `backend/application/settings/catalog.py` | Shim y 407 al motor de backend. En `catalog.py` se conservaron los dos bloques: los `bi.*` de BI-002 y `security.session.idle_lock_minutes` de SESS-002. |
| 6 | `fix/lote-16` (a7f3146c) | `3258ed0f` | `migrations/engine.py` | Shim y 411 al motor de backend. |
| 7 | `fix/lote-17` (2b55bb50) | `c9ee062e` | `MIGRATION_LOG.md`, `migrations/engine.py` | Shim. Se **quitó la 060** del registro de backend y entraron 414, 415 y 416. |
| 8 | `fix/lote-19` (4851cdc3) | `e6319e7a` | `MIGRATION_LOG.md`, `migrations/engine.py` | Shim y 422/423 al motor de backend. |
| 9 | `fix/sync-002-cableado` (d084aef8) | `9484dbac` + `9113c599` | — | No hubo conflicto de texto, pero quedó un `NameError`; ver la pérdida 3. |

En `MIGRATION_LOG.md` cada entrada de cada rama aparece una vez. La entrada de 411 la puso el lote 16 al principio del archivo y ahí se quedó. La de 356 ya estaba en la base.

Otros archivos que tocaron dos ramas y que git combinó sin conflicto se revisaron con el detector 5, que dio «combined» en todos. Son: `adjustment_use_cases.py`, `quarantine_use_cases.py`, `sales_inventory_client.py` (lotes 11 y 18); `return_use_cases.py` y `test_pos_checkout_dialogs.py` (lotes 12 y 18); `sales_pos/composition.py` (lotes 12 y 14); `configuracion_routes.py` (lotes 14 y 18 y SYNC-002); `desktop_shell_window_composition.py` y `orders_delivery_internal_notifier.py` (lotes 14, 18 y 19); `permission_repository.py` (lotes 14 y 17); `test_clean_birth_guardrails.py` (lotes 16, 17 y 18).

## Pérdidas y choques encontrados, y qué se restauró

| # | Archivo | Lotes | Cómo se detectó | Arreglo | Prueba |
|---|---|---|---|---|---|
| 1 | `backend/infrastructure/db/migrations/engine.py` | 11 | `git status` después del merge: la resolución del registro quedó sin agregar | `940820aa`: registro de 396 y 397 | `test_standalone_migrations_registered.py` |
| 2 | `backend/infrastructure/integrations/transfer_product_profiles.py:100` y `backend/application/inventory/use_cases/adjustment_use_cases.py::_finance_operation_id` | 11 × 18 (CORE-002) | `test_derived_operation_ids_are_uuids.py` en rojo después del merge del lote 11 | `f15cb85c`: los dos ids pasan a `derived_uuidv7`. El lote 11 los agregó concatenados y el lote 18 no podía verlos. Escritor y lector usan la misma función. El segundo no lo detecta la guardia (es un `return f"…"`); se cambió por la misma regla | guardia, `test_sdlc_inv001_adjustment_finance.py` y `test_sdlc_trf00*`: 22 passed |
| 3 | `frontend/desktop/modules/configuracion/configuracion_routes.py` | SYNC-002 × 18 (CORE-003) | `NameError: ReplicationConflictUnitOfWork` al resolver un conflicto. Lo vieron `test_replication_conflicts_composition.py` (2 failed antes del arreglo) y el detector F821 sobre `9484dbac` | `9113c599`: se pasa `repos.replication_conflict_uow`, la unidad de trabajo que el lote 18 ya exponía en `configuracion_factory.py`. Siguen vigentes los dos cambios | la misma prueba, 5 passed. Ratchet de imports de infraestructura en verde |
| 4 | `tests/architecture/allowlists.py` | 18 × 12 y 18 × 19 | `test_no_create_or_alter_table_outside_migrations` en rojo con la integración. El lote 18 fijó los conteos de `a6ae261a`; el lote 12 agregó 2 a `sales_schema.py` y el lote 19 agregó 2 a `orders_delivery_schema.py` | `dcf2de0b`: 9 → 11 y 15 → 17, con justificación. `git grep` confirma que sus `create_*` sólo se llaman desde `migrations/` y desde las pruebas | la guardia, 1 passed |
| 5 | `tests/architecture/test_clean_birth_guardrails.py`, `tests/architecture/test_logistics_pwa_architecture.py` | 18 (CORE-008) | En rojo en la integración **y también en `fix/lote-18` solo**. Con el motor en `backend/`, su tabla `schema_migrations` contaba como DDL de servicio (la línea de known_failures ya no estaba) y la prueba de Logística leía el texto del shim | `a08b79b1`, sólo pruebas: el motor entra en `DDL_ALLOWLIST` y la prueba de Logística lee el registro real. Se tomó como adaptación a la mudanza del motor que pide el encargo | `test_clean_birth_guardrails.py` completo: 38 passed (365 s). `test_logistics_pwa_architecture.py`: 6 passed |

**Falsos positivos revisados:**
- Las líneas `_Migration(...)` que el detector 2 da como faltantes en `migrations/engine.py` están en el motor de backend.
- La línea de la 060 del lote 18 la quitó el lote 17 a propósito.
- Las dos f-strings del lote 11 y la `lambda` de SYNC-002 son las reescrituras 2 y 3.
- Los dos conteos viejos de `allowlists.py` son el arreglo 4.
- `_SalesBaseUseCase.__dict__`, que marca el detector de `self.X`, existe siempre.

## Detectores (sobre la punta final)

1. **Líneas agregadas por cada rama que faltan en HEAD** (`git diff -U0 <merge-base> <rama>`): sólo quedan las explicadas arriba.
2. **Líneas que una rama eliminó y que reaparecen en HEAD** (injertos): 0.
3. **Trabajo de la base `37cd8bc7` perdido** (líneas agregadas desde `a6ae261a`): 0.
4. **Merges que tomaron un solo lado:** sólo `migrations/engine.py`, a propósito, porque es el shim. Los demás archivos tocados por los dos padres salen «combined».
5. **Nombres globales no definidos (F821, `symtable`) y `self.X` leídos y nunca asignados**, en los 390 `.py` de `git diff 37cd8bc7 HEAD`: 0 nuevos. Se validó contra `9484dbac`, donde sí encuentra `ReplicationConflictUnitOfWork`.
6. **kwargs de las composiciones** (`*_routes.py`, `composition.py`, `*_wiring.py`, `*_factory.py`, `bootstrap/`): se buscaron los pares (llamada, kwarg, valor) que agregó cada rama y que faltan en HEAD. Sólo sale `resolve_replication_conflict_uc`, que es la reescritura 3: el kwarg está y cambia su valor.
7. **`tests/known_failures.txt`:** 40 líneas en la base y 31 en HEAD. No se agregó ninguna. Las 9 que borró el lote 18 no reaparecen; ninguna otra rama borró líneas.

## Migraciones verificadas

Las bases son temporales y están en el scratchpad. Todas se abrieron con `PRAGMA foreign_keys=ON`.

| Escenario | Resultado |
|---|---|
| Registro | 358 entradas. Todo `migrations/standalone/NNN_*.py` ≥ 354 (28 archivos) está registrado y todo módulo registrado existe. `migrations.engine is backend…engine` |
| Base nueva con el motor de HEAD | 358 versiones, 1683 objetos. Después de 354 van, en orden: 356, 357, 358, 359, 360, 368, 374, 380, 381, 384, 385, 388, 392, 396, 397, 400, 401, 402, 407, 411, 414, 415, 416, 419, 420, 422, 423. `foreign_key_check` vacío, `integrity_check` ok |
| Segunda corrida sobre esa base | 0 migraciones y el mismo sha256 |
| Base migrada con el árbol de `37cd8bc7` (344 versiones, incluye la 060) y después el motor de HEAD | Corren las 15 nuevas (356, 396, 397, 400–402, 407, 411, 414–416, 419, 420, 422, 423) sin errores. `foreign_key_check` vacío, `integrity_check` ok. Quedan 1683 objetos con las mismas columnas que en la base nueva. Sólo difiere el texto SQL de `sale_payments`, `sale_payment_voids` y `delivery_jobs` (columna agregada con `ALTER TABLE` en vez de en el `CREATE`) |
| Tercera corrida sobre la base actualizada | 0 migraciones |
| Carril PG | Ninguna rama agregó migraciones en `migrations/pg/` |

## Pruebas por área

Corrida sobre `a08b79b1`/`dcf2de0b` desde `pos_spj_v13.4/` con `QT_QPA_PLATFORM=offscreen`. Se usó un corredor propio de dos procesos: cada suite tiene su tope y, si lo pasa, se mata el árbol con `taskkill /T /F`. Ninguna suite llegó al tope.

**Columna «¿Es de la integración?»:** «comprobado» significa que la prueba se corrió sobre un `git archive` de la rama sola.

| Área | Rutas | Resultado | Frente al lote | ¿Es de la integración? |
|---|---|---|---|---|
| Inventario | `tests/unit/inventory`, `tests/integration/inventory` | 251 + 616 passed | L18: 251/602 y L11 | — |
| Mermas | `tests/integration/losses`, `tests/unit/losses` | 164 passed, 1 failed | L11 la reporta | Preexistente conocida: `test_losses_schema_born_clean::test_operation_id_is_unique_and_distinct_from_entity_id` |
| Transferencias | `tests/integration/transfers`, `tests/unit/transfers` | 88 passed | L11: 78 y 115 | — |
| Producción / cárnico | `tests/{integration,unit}/meat_processing`, `costing`, `integration/quality` | 838 passed (1035 s) | — | — |
| Compras | `tests/integration/procurement`, `tests/unit/procurement` | 479 passed | — | — |
| Compras E2E | `tests/e2e` | 32 passed, 9 failed | No reportado | **No; es del lote 11**, comprobado: las 9 de `test_procurement_master_prompt_e2e.py`/`test_procurement_pending_closure.py` fallan igual en `fix/lote-11` y pasan en `fix/lote-18`. «El almacén no tiene la ubicación…»: los fixtures E2E no tienen la ubicación técnica que exige el resolvedor único de INV-003 |
| Ventas / POS | `tests/integration/sales`, `tests/unit/sales_pos` y las de `tests/unit` del lote 12 | 294 passed. Antes, ventas + caja con las pruebas del lote 12: 564 passed | L12: 219 + 359 | — |
| Precios | `tests/{integration,unit}/pricing`, `test_pricing_channels_validity_minimum.py` | 255 passed, 7 failed | L12: «6 de autorizador» | 6 conocidas. **La 7.ª es del lote 12**, comprobado: `test_una_linea_con_precio_de_cliente_bajo_el_minimo_no_bloquea_otra` falla en `fix/lote-12` y pasa en `fix/lote-11`. Ver la pregunta 2 |
| Caja | `tests/{integration,unit}/cash_register`, `tests/e2e/test_cash*` | 374 passed | L14: 443 con seguridad | — |
| Crédito | `tests/{integration,unit}/customer_credit` | 71 passed | — | — |
| Clientes / CRM | `crm43`, `customers`, `customer_privacy`, `crm` (unit + integration) | 833 passed | L13: 1023 con fidelidad | — |
| Fidelidad | `tests/integration/loyalty`, `tests/unit/{loyalty,commercial_instruments,loyalty_cards}` | 647 passed | — | — |
| Seguridad | `tests/{unit,integration}/security` | 369 passed | L17: 352 | — |
| Shell | `tests/unit/shell`, `tests/ui/shell`, `tests/integration/shell` | 280 + 126 passed. En integration: 119 passed, 1 failed y 4 errors | L19: ui/shell 126 | **No; es del lote 11**, comprobado: `test_losses_module_migration.py` falla igual en `fix/lote-11`. LOSS-001 convirtió `losses_pending` en página real (la prueba espera un placeholder) y la página abre un diálogo «no such table: products» sobre la base mínima |
| Configuración | `tests/unit/configuracion` y páginas; `tests/integration/configuracion` por archivo (37) | 212 passed. 36 de 37 archivos en verde, incluidos `test_every_configuracion_page_opens` (27) y `test_replication_conflicts_composition` (5) | L18: 194 y 351 | **No; es del lote 17**, comprobado: `test_usuarios_roles_query_returns_dtos::test_the_usuarios_roles_page_opens` (19 roles contra 8: la 416 siembra 11 roles de Activos) falla en `fix/lote-17` y pasa en `fix/lote-11` |
| Activos | `tests/unit/assets`, las 4 de integración de Activos, `test_fase3_plan_cuentas.py` | 309 passed | L17: 1018 con shell y seguridad | — |
| BI | `unit/{business_intelligence,forecasting,analytics,analytical_alerting,scenario_planning}`, `integration/business_intelligence` | 526 passed, 8 xfailed (783 s) | L18: 129 + 201 + 58 + 63 + 17 | — |
| RRHH | `tests/{unit,integration}/hr` | 165 passed | L18: 23 + 142 | — |
| Proveedores | `tests/{unit,integration}/suppliers` | 149 passed | L18: 28 + 121 | — |
| Pedidos / logística | `integration/orders_delivery`, `unit/logistics`, `unit/test_orders_delivery_*`, `integration/test_orders_delivery_*`, `integration/logistics` | 273 + 257 + 181 passed. En `integration/logistics`: 73 passed, 3 failed | L19: 762 y 5 | Las 3 son conocidas: 2 de QR por QtWebEngine y `app_version` de `sync_inbox_repository.py` |
| Finanzas | `tests/{integration,unit}/finance` | 395 passed, 3 errors | No reportado | **No; es del lote 18**, comprobado: `test_finance_ui_shell` y `test_finance_ui_workspace` dan «no such table: supplier_master» en `fix/lote-18` y pasan en `fix/lote-11`. Con CORE-003 la pantalla de Proveedores ya no crea su esquema y estos fixtures dependían de eso |
| Sync | `integration/{sync,central_sync,offline,central_pg}`, `unit/{central_sync,offline,central_pg}` | 156 passed, 5 skipped | — | — |
| Bootstrap | `tests/{unit,integration}/bootstrap` | 292 passed, 1 failed | L18: preexistente | Es de entorno: `test_application_paths_step_creates_directories`, porque el worktree no tiene `data/` |
| WhatsApp | `whatsapp_service/tests`, con `PYTHONPATH` al worktree y a `pos_spj_v13.4` y `ERP_DB_PATH` a una base temporal | 880 passed, 13 failed | L16: 880 y 13 | Las 13 de la línea base |
| Raíz conocida | `test_credit_flow_refactor.py` + `test_finance_remaining_fixes.py`; `test_wa_bridge.py` + `test_wa_refactor.py`; `tests/ui/test_operations_standard_dialogs.py` | 43 failed; 12 failed y 32 errors; el proceso muere (0xC0000409) | conocidas | Preexistentes de la lista |

### `tests/architecture`, archivo por archivo

Son 274 archivos, cada uno en su propio proceso. Se omitió `test_uuidv7_cutover_protection.py`, que tarda 11 h. Todos terminaron: 267 en verde y 7 en rojo en la primera corrida.

| Archivo | Estado final | Causa |
|---|---|---|
| `test_clean_birth_guardrails.py` | Verde después de `a08b79b1` | Arreglo 5 (lote 18) |
| `test_logistics_pwa_architecture.py` | Verde después de `a08b79b1` | Arreglo 5 (lote 18) |
| `test_no_schema_changes_outside_migrations.py` | Verde después de `dcf2de0b` | Arreglo 4 (combinación) |
| `test_business_intelligence_responsive_touch_accessibility.py` | **Rojo** | **Lote 18 (BI-002)**, comprobado: `AnalyticsQueryError: no such table: product_categories`. Antes la consulta devolvía `[]` y ahora lanza. Pasa en `fix/lote-11` |
| `test_text_pk_not_null.py` | **Rojo** | **Lote 18 (BI-002)**, comprobado: las tablas `analytical_alert_rules.id` y `analytical_alerts.id` de la 419 son `TEXT PRIMARY KEY` sin `NOT NULL` |
| `test_no_monetary_float.py` | **Rojo** | **Lote 18 (BI-003)**, comprobado: `backend` tiene 17 contra 16 permitidos, por `bi_forecast_query_service.py:75 float(total…)`. `fix/lote-18` solo ya cuenta 17 y las demás ramas, 16 |
| `test_no_monetary_real_schema.py` | **Rojo** | **Lote 17 (ASSET-004)**, comprobado: al quitar tablas legacy de `m000`, los REAL bajan a 369 y la línea base sigue en 379. La guardia pide bajarla para registrar el avance |

Estos cuatro y las cinco fallas de área marcadas «No; es del lote N» **no se arreglaron**: son de un lote solo, no de la integración, y no se tocaron reglas de negocio. Van como preguntas.

## Preguntas para el responsable

1. **Defectos de un lote solo que siguen en rojo en la rama integrada.** No están en `known_failures.txt`. ¿Se corrigen en esta rama o van al backlog?
   - **Lote 11:**
     - `tests/e2e/test_procurement_*` (9): fixtures sin la ubicación técnica de INV-003.
     - `tests/integration/shell/test_losses_module_migration.py` (1 failed y 4 errors): `losses_pending` ya no es placeholder y la base mínima no tiene `products`.
   - **Lote 17:**
     - `test_usuarios_roles_query_returns_dtos::test_the_usuarios_roles_page_opens`: espera 8 roles y la 416 siembra 11 más.
     - `test_no_monetary_real_schema`: bajar la línea base a 369.
   - **Lote 18:**
     - `test_finance_ui_shell`/`test_finance_ui_workspace` (3 errors): los fixtures no crean `supplier_master`.
     - `test_business_intelligence_responsive_touch_accessibility`: la página de BI lanza sin `product_categories`.
     - `test_text_pk_not_null`: la 419 sin `NOT NULL`. Requiere una migración nueva.
     - `test_no_monetary_float`: el `float()` nuevo de BI-003.
2. **Regla de precio mínimo: lote 12 (SALES-001) contra una prueba anterior.** La decisión del 2026-11-16 dice que un precio bajo el mínimo al agregar una línea exige `POS.precio.sobrescribir`. Con esa regla, `test_pricing_channels_validity_minimum.py::test_una_linea_con_precio_de_cliente_bajo_el_minimo_no_bloquea_otra` recibe `BELOW_MINIMUM`. Falla igual en `fix/lote-12` y el lote no la reportó. No se tocó nada. ¿Un precio de cliente bajo el mínimo debe bloquear la línea, o la prueba quedó vieja?
3. **CORE-002 en ids que la guardia no ve.** Se convirtió `_finance_operation_id` del lote 11 (un `return f"{id}:finance"`), aunque la guardia sólo busca asignaciones. Quedan dos casos anteriores que el lote 18 dejó así a propósito, fuera de su alcance: `loyalty_reward_inventory_client.py:76` (`f"{redemption_id}:reward-issue"`) y `orders_delivery_notice_outbox.py:92` (`f"{operation_id}:aviso"`). ¿Se amplía la guardia a esos patrones?
4. **Orden de las 356 y 402 en bases existentes.** La 356 tiene número menor que 357–392, que ya corrieron, y aun así corre bien sobre una base migrada con la lista de `37cd8bc7` (verificado). Sólo se avisa: el motor aplica por versión pendiente, no por la más alta.
5. **El commit `1a102d09` no es autocontenido.** Sin `940820aa`, 396/397 no están registradas. No afecta a la punta, pero importa si alguien hace cherry-pick o bisect.
