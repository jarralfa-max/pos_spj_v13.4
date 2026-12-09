# Lote 29 — Núcleo y configuración (ronda 4)

- **Rama:** `fix/lote-29`, desde `sdlc/sdlc-sync-006` @ `e70ae22a`
- **Fecha:** 2026-12-02 → 2026-12-07 (dos cortes por límite de uso)
- **Migraciones:** 505 y 506 (eran 172/173 de Inventario, fuera del motor desde `8aceb467`) y 507
  (172/173 de Logística sombreadas), SDLC-CORE-004. Quedan libres 508-509.

## Estado por ítem

| Ítem | Estado | Commit | Causa / nota |
|---|---|---|---|
| SDLC-CORE-011 | **LISTO (parcial)** | `ecb51056` | Corregidos (a) fixtures, (b), (c), (d), (f), (g). Quedan (e) y la decisión de (a): preguntas abajo |
| SDLC-SET-002 | **BLOQUEADO** | — | El responsable decidió que se ejecute dentro del pipeline CONFIGURACION (lotes 07/14), cuyos prerrequisitos 06→13 siguen `PENDING`/`IN_PROGRESS` en `docs/refactor/work_queue.json` |
| SDLC-SET-003 | **BLOQUEADO** | — | Pregunta sin respuesta en el backlog: ¿qué secciones conectar y cuáles ocultar? |
| SDLC-CORE-004 | **LISTO** | `47f54578` | — |
| SDLC-CORE-005 | **LISTO (parcial)** | `653851d6` | Borrado todo lo citado; la ruta BI «Producción» sigue como placeholder (ver abajo) |
| SDLC-CORE-006 | **LISTO** | `2f90e9c6` | — |

## SDLC-CORE-011 — fallas de `tests/integration`

No se pudo medir el segmento completo en esta máquina (2 núcleos, ~47 min en la línea base y
corridas que pasan de 10 min o se cuelgan; la primera corrida por trozos murió con el equipo
suspendido). Se trabajó grupo por grupo con las rutas del intent:

| Grupo | Qué se hizo | Prueba (antes → después) |
|---|---|---|
| (a) `usuarios` sin `sucursal_id` | Las tres fixtures que aún creaban `usuarios (id, rol)` llevan `sucursal_id` | `pricing/test_pricing_write_layer.py` (3), `test_pricing_channels_validity_minimum.py` (3), `test_sales_checkout_settles_everything.py` (2 xfail): 8 rojo → verde |
| (b) BI y `productos` | `bi_seed.add_product` deja de insertar en `productos` (retirada); el maestro canónico ya lo escribía | `tests/integration/test_bi_*.py`: en la línea base fallaban con `no such table: productos` → 74 passed (un archivo por corrida) |
| (c) código eliminado | Borradas `test_purchase_command_payment_payload.py` (leía `core/services/purchase_service.py`), `test_realtime_inventory_refresh.py` (fakes sobre `modulos/inventario_local.py` y `UnifiedInventoryService`), `test_settings_module_loads.py` (`modulos/configuracion.py`); se quitó la prueba de `modulos/planeacion_compras.py` (lo vigila `tests/architecture/test_no_forecast_sql_in_pyqt.py`) y la clase de `services/mercado_pago_service.py`. Se conserva lo que prueba código vivo | 7 fallas → 5 passed |
| (d) «Unknown icon identifier» | `test_every_bi_page_opens.py` sólo cuenta como consulta tragada lo que registra `spj.bi*` | Los 8 nodos de `known_failures.txt` pasan (`--runxfail`, 8 passed) y salen de la lista |
| (f) `KeyError: 'direcciones'` | La pestaña se arma con `_build_tab` y el botón se busca en `AddressesSection` (sin permiso, la sección omite la acción) | `addresses/test_address_screens.py`: 2 → 0 fallas (67 passed) |
| (g) `loss_reasons.created_at` | La inserción de la prueba born-clean lleva `created_at`/`updated_at` | `losses/test_losses_schema_born_clean.py`: 7 passed |
| (e) `bi_branch_ranking` | **Sin cambio**: hay dos fuentes que se contradicen (ver preguntas) | `test_uuid_cutover_full_schema.py` sigue en rojo: `bi_branch_ranking: pk column 'id' not found` |

`known_failures.txt` encoge 10 líneas (8 de BI y 2 de ventas).

## SDLC-CORE-004 — migraciones sin registrar

Guardia `tests/architecture/test_standalone_migrations_registered.py` ampliada a todo `standalone/`
(por módulo, no por número), sin `.sql` sueltos y sin versiones repetidas: en rojo con 12 archivos y
4 `.sql` antes del cambio. Decisión por archivo en `migrations/MIGRATION_LOG.md` (entrada 505/506):

- **Registradas:** `172_inventory_ledger_line_unit_id` → 505 y `173_storage_location_type` → 506
  (aditivas, idempotentes; los números 172/173 son de Logística).
- **Borradas** (grep sin lectores fuera de `docs/` y del propio `MIGRATION_LOG.md`): 030, 034 (sólo
  comentario), 032, 048 (las aplican 053/054), 066 (tablas legacy que borra la 117), 076 (columna sin
  lectores), 077 (versión vieja de la 076 registrada), 093-095 inertes y los `.sql` 093-095 y
  `fix_finanzas_schema.sql`.
- **Excepción documentada:** `200_uuid_identity_cutover.py` (corte con bandera propia).
- `scripts/audit_migrations.py` lee el motor real desde `pos_spj_v13.4/`; sus 3 fallas conocidas
  (`tests/test_migration_audit.py`) pasan y salen de la lista.
- Pruebas: `tests/integration/migrations/test_505_506_inventory_columns.py` (base vieja temporal:
  columnas nulas, datos intactos, idempotente) y cadena completa del motor
  (`test_clean_birth_guardrails.py::test_reportes_analytics_tables_are_born_clean`,
  `test_schema_versions.py`, `test_485_security_outbox.py`: 28 passed). No se probó sobre una copia
  de la base real (está fuera del worktree).

## SDLC-CORE-005 — código muerto

Evidencia de cero llamadores (`git grep` en `backend/`, `frontend/`, `whatsapp_service/`, `tests/`,
`scripts/`, `tools/`, `main.py`), antes de borrar:

| Borrado | Únicas referencias encontradas |
|---|---|
| `use_cases/cancel_sale_use_case.py` | ninguna (las pruebas importan el real de `application/sales/use_cases/lifecycle_use_cases.py`) |
| `use_cases/execute_monthly_closing_use_case.py` | lista de existencia en `test_configuracion_module_architecture.py` |
| `use_cases/create_delivery_order_use_case.py` | reexporte en `use_cases/__init__.py` y lista de `test_phase0_phase1_scaffolding.py` |
| `use_cases/settle_delivery_driver_use_case.py`, `queries/driver_settlement_query_service.py` | `test_delivery_cut_uuid_relationships.py` (borrada: sólo probaba ese caso de uso) y la lista que sólo encoge de `test_orders_single_pipeline_ratchet.py` |
| `queries/delivery_query_service.py`, `queries/driver_query_service.py` | reexporte en `queries/__init__.py` y la lista de scaffolding |
| `hr_routes.create_hr_view` | docstrings de `hr/shell_registration.py` |
| `ERPBridge.close` (primera definición, sombreada), `_registrar_anticipo_impl`, `_confirmar_pago_anticipo_impl`, `_programar_delivery_impl` | ninguna; lo hacen `PaymentGateway`/`DeliveryGateway` |

Docstrings de BI y RR. HH. ya no citan `MenuLateral`/`MainWindow`. Guardia:
`tests/architecture/test_sdlc_core005_dead_code_removed.py` (11 en rojo antes, 10 en verde después;
se quitó la de la ruta BI).

**Pendiente:** la ruta BI «Producción» (`bi_production`) sigue en el menú con placeholder. Ocultarla
no es sólo quitar la entrada: cuatro pruebas la usan como la única ruta que abre sin consultar la base
(`tests/integration/shell/test_shell_activator_session_wiring.py`, `test_every_bi_page_opens.py`,
`test_bi_sucursales_precios_sections.py`, `tests/unit/business_intelligence/test_business_intelligence_routes.py`).
Ver pregunta 3.

## SDLC-CORE-006 — float residual

- Vista previa de canje (`sales_loyalty_client.py`) y payload del ticket (`sales_receipt_client.py`)
  llevan Decimal; los renderizadores ya leen con `Decimal(str(x))` y nadie serializa el payload a JSON.
  El único consumidor de la vista previa (`benefit_evaluation_service.py`) ya hacía `Decimal(str(...))`.
- Calidad (`quality/queries.py`) y analítica de inventario suman en Python con Decimal.
- Proveedores: suma Decimal y `ROUND_HALF_UP` a dos decimales (antes `f"{float(x):.2f}"`).
- Depreciación: el total se suma con `Money`; activos en monedas distintas lanzan
  `CurrencyMismatchError` (regla que ya tiene `Money`) en vez de tomar la moneda del primero.
- Prueba y guardia: `tests/unit/test_sdlc_core006_decimal_money.py` — 11 en rojo sobre el código
  anterior, 12 en verde. Módulos tocados: 432 passed (finanzas/activos, inventario, lealtad, ventas,
  proveedores, calidad).

## Pruebas finales

La máquina estaba compartida con otros lotes en paralelo (decenas de procesos `python`) y todo
corrió varias veces más lento que en la línea base. Lo que se pudo completar:

| Corrida | Resultado |
|---|---|
| `python -m compileall -q .` | rc=0 |
| `tests/architecture` completo (sin `test_uuidv7_cutover_protection.py`, `test_clean_birth_guardrails.py`, `test_no_schema_changes_outside_migrations.py`, que la memoria del proyecto marca como colgadas en Windows) | **Detenida a los 25 min** (`timeout 1500`) al ~20 %, sin ninguna falla impresa hasta ese punto |
| Subconjunto de 97 archivos de `tests/architecture` de las áreas tocadas, uno por corrida con tope de 60 s | Detenido tras 42 archivos (más de 10 min): 36 verdes (89 passed), 0 fallas; no terminaron en 60 s `test_assets_guardrails_are_not_vacuous.py`, `test_bi_single_forecasting_platform_ratchet.py`, `test_business_intelligence_responsive_touch_accessibility.py`, `test_cash_register_sales_single_path.py` (pasó en 88 s) |
| Guardias propias y tocadas: `test_standalone_migrations_registered.py`, `test_sdlc_core005_dead_code_removed.py`, `test_known_failures_only_shrink.py`, `test_uuid_cutover_migration_gated.py`, `test_orders_single_pipeline_ratchet.py`, `test_configuracion_module_architecture.py`, `test_hr_architecture.py`, `test_frontend_infrastructure_imports_ratchet.py` | verdes |
| CORE-011: `addresses`, Precios, Ventas, `losses/test_losses_schema_born_clean.py`, `test_bi_*.py` (por archivo), nodos BI de `known_failures` | 67 + 132 + 7 + 74 + 8 passed |
| CORE-004: `test_505_506_inventory_columns.py`, `test_migration_audit.py`, guardias, cadena completa (`test_clean_birth_guardrails.py::test_reportes_analytics_tables_are_born_clean`, `test_schema_versions.py`, `test_485_security_outbox.py`) | 17 + 28 passed |
| CORE-005: pruebas de RR. HH./shell/arquitectura tocadas | 39 passed, 1 falla preexistente (abajo) |
| CORE-005: `whatsapp_service/tests` del bridge (5 archivos) | 84 passed |
| CORE-006: prueba nueva + finanzas/activos, inventario, lealtad, ventas, proveedores, calidad | 432 passed |

No se corrió `tests/integration` completo (~47 min en la línea base; ver CORE-011).

### Fallas preexistentes vistas

- `tests/integration/test_phase0_phase1_scaffolding.py::test_phase0_architecture_docs_and_phase1_guardrails_are_installed`:
  exige `backend/infrastructure/updater/version_checker.py` y `update_installer.py`, que no existen en
  la rama base `e70ae22a` (`git ls-tree`). No la causa este lote.
- `tests/integration/test_uuid_cutover_full_schema.py`: `bi_branch_ranking` (pregunta 1).

## Preguntas para el responsable

1. **SDLC-CORE-011 (e):** `bi_branch_ranking` tiene PK natural `(fecha, sucursal_id)`, y
   `tests/architecture/test_clean_birth_guardrails.py::test_reportes_analytics_tables_are_born_clean`
   la fija así a propósito (igual que `bi_sales_daily`/`bi_product_profit`, patrón `kpi_snapshots`);
   en cambio `migrations/standalone/_cutover_spec_generated.py:31` (generado, «no editar a mano») le
   pide `pk="id"` y `test_uuid_cutover_full_schema.py` falla. ¿Se le agrega `id TEXT` UUIDv7 (y se
   cambia la guardia), o se excluye del corte UUID regenerando la especificación?
2. **SDLC-CORE-011 (a):** cuando `usuarios.sucursal_id` no existe, `permission_repository.py`
   lanza `OperationalError` en vez de denegar. ¿La verificación de permisos debe degradar denegando
   ante un error de esquema?
3. **SDLC-CORE-005:** ¿la ruta BI «Producción» se oculta del menú (y las cuatro pruebas pasan a usar
   otra ruta sin base) o se construye su página cuando exista una fuente de producción?
4. **SDLC-SET-002:** ¿se adelanta fuera del pipeline la parte sin decisión (la clase sin uso que lee
   `feature_flags` legacy y `hardware_config` sin escritor), o todo espera a CONFIGURACION-07/14?
5. **SDLC-SET-003:** ¿qué secciones de Configuración (Apariencia/temas y tokens, Offline,
   Notificaciones, Integraciones/webhooks) se conectan al runtime y cuáles se ocultan?

## Defectos vistos fuera de alcance

- Las páginas de BI pasan emojis como identificador de ícono (`frontend/desktop/components/icons.py:404`
  avisa «Unknown icon identifier» y pinta el símbolo de archivo).
- `tests/integration/bi_seed.fresh_db()` corre la cadena completa de migraciones por prueba
  (~50-70 s cada una): `test_bi_sucursales_precios_sections.py` tarda 11 min.
- `migrations/standalone/_cutover_spec_generated.py` todavía nombra tablas retiradas.
- `resolve_mercadopago_secret_name` ya no tiene llamadores en producción (su único consumidor era
  `services/mercado_pago_service.py`, borrado).
- `migrations/m050_hardware_config_canonical.py` no está registrada (fuera de `standalone/`; toca SDLC-SET-002).

## Ajustes por decisiones del 2026-12-08

| Ítem | Decisión | Estado | Commit |
|---|---|---|---|
| SDLC-CORE-006 | AJUSTE: el error de monedas distintas lista los activos a corregir | **LISTO** | `1e826e67` |
| SDLC-CORE-004 | VERIFICAR que 172/173 nunca estuvieron en el motor y que 505/506 son idempotentes | **LISTO** (la condición (a) resultó falsa; arreglo aditivo con la migración 507) | `41c3bebc` |

### SDLC-CORE-006 — el error nombra cada activo

- `DepreciationCurrencyMismatchError` (subclase de `CurrencyMismatchError`, así que quien ya la
  atrapaba sigue igual) en `backend/domain/finance/exceptions.py`; mensaje:
  «La depreciación de 2026-11 mezcla monedas: se esperaba MXN y estos activos están en otra moneda:
  AF-2 — Camión (USD); Laptop (EUR). Corrija la moneda de esos activos y vuelva a correr la
  depreciación.» Identificador: `asset_code — name`, o sólo el nombre si no hay código. Atributos
  `period_code`, `expected_currency`, `mismatched`.
- Moneda esperada = moneda base de Finanzas (`FinanceSettings.base_currency_code`). Sólo se rechaza
  si la corrida mezcla monedas: una corrida toda en una moneda (aunque no sea la base) pasa como antes.
- `RunDepreciationUseCase` valida ANTES de contabilizar, sobre los activos que sí deprecian en el
  periodo (importe distinto de cero); la suma con `Money` de `record_run_in` queda como red.
- UI: `FinancePresenter._command` devuelve `str(exc)` para `FinanceDomainError` y el aviso en línea
  de `WorklistPage` hace `setWordWrap(True)`: el mensaje llega completo. Probado de punta a punta.
- Pruebas: `tests/unit/test_sdlc_core006_decimal_money.py` (+2) y
  `tests/integration/finance/test_sdlc_core006_depreciation_currency.py` (4: lista, no contabiliza
  nada, tras corregir pasa, la pantalla recibe el mensaje completo). Sobre el código anterior:
  `2 failed, 12 passed` y `ImportError` al recolectar el archivo de integración. Después: `18 passed`.
- Paquetes relacionados: `tests/integration/finance tests/unit/finance
  tests/unit/test_sdlc_core006_decimal_money.py tests/unit/pricing/test_average_costing.py
  tests/unit/pricing/test_pricing_domain.py` → `459 passed in 93.70s`.

### SDLC-CORE-004 — verificación

**(a) Historia.** `git log --all -G'standalone\.17[23]_'` sobre `pos_spj_v13.4/migrations/engine.py`,
`pos_spj_v13.4/backend/infrastructure/db/migrations/engine.py` y `migrations/engine.py`:

```
dc8d72c6 2026-11-20 fix(core): el motor de migraciones vive en backend; ... [SDLC-CORE-008]
8aceb467 2026-08-03 Resolucion de conflictos Compras
2c95d631 2026-08-02 feat(inventory): canonical technical locations per warehouse (P0-B slice 6)
dbc21658 2026-08-02 feat(inventory): canonical unit_id (UUIDv7) on ledger lines (P0-B slice 5)
6aa8a7d1 2026-08-01 test(procurement): close role visual and e2e coverage
```

- `6aa8a7d1` registró `"172"`/`"173"` = Logística. `dbc21658`/`2c95d631` registraron `"172"`/`"173"` =
  Inventario en una línea paralela (`git merge-base --is-ancestor 6aa8a7d1 dbc21658` → no).
- `35f03a11` (merge, padres `6aa8a7d1` y `f877b145`) dejó las cuatro con versiones repetidas, Logística
  primero: `_already_run("172")` hacía saltar las de Inventario. `8aceb467` quitó las de Inventario.
- Ninguna rama ni etiqueta termina en la línea de Inventario sin el merge (`git branch -a --contains
  dbc21658` → 66 ramas, todas con `35f03a11`; `git tag --contains dbc21658` → 0). `git log -G` sobre
  `scripts/`, `tests/`, `backend/`, `core/` no encontró otra lista de versiones con ellas.
- **Conclusión:** la condición «nunca estuvieron registradas» es falsa. En `schema_migrations` la
  versión es el texto `"172"`/`"173"` (el mismo de Logística). Base temporal migrada con el árbol de
  `f877b145`: `filas 155 | 172: True 173: True | logistics_loading_authorizations: False |
  logistics_shipment_photos: False`. Sobre ella 505/506 se ejecutan una vez más y no cambian nada
  (abajo). Pero el motor actual **nunca** le crea las dos tablas de Logística (`tras motor del
  worktree: ... False | ... False`), que usan `backend/application/logistics/service.py:428`,
  `queries.py:166` y `mobile_workflow.py:221`.
- **Arreglo (mecánico y aditivo):** `507_logistics_172_173_reapply.py` repite el DDL de 172/173 con
  `IF NOT EXISTS` (texto propio, no importa esos archivos). Registrada tras la 506. Cabeceras de
  505/506, comentario del motor y `MIGRATION_LOG.md` corregidos («sin registrar» → fuera del motor
  desde `8aceb467`). 507-509 estaban libres (ningún archivo `50[789]_` en ninguna rama local o remota).

**(b) Idempotencia.** Script en el directorio temporal (`engine.up` + `sqlite_master` ordenado +
`PRAGMA integrity_check` + `PRAGMA foreign_key_check`). Árbol base: `git archive sdlc/sdlc-sync-006`
(`db98a3f0`). Ninguna base real tocada.

| Base temporal | Corrida | Resultado |
|---|---|---|
| `base`: motor de `sdlc/sdlc-sync-006` | — | `370 filas, 505: False, 506: False, target 485`; 3025 objetos, `['ok']`, 0 FK |
| `old` (copia de `base`) | motor worktree ×2, luego 505/506 directas ×2 | 505/506 marcadas; esquema idéntico a `base` en las cuatro instantáneas; `['ok']`, 0 FK |
| `nocols` (copia de `base` sin `unit_id`/`location_type`) | ídem | 1.ª corrida agrega exactamente las dos columnas; 2.ª y directas: idéntico; `['ok']`, 0 FK |
| `new` (motor del worktree desde cero) | ×2 + directas ×2 | idéntico; igual a `old`; `['ok']`, 0 FK |
| `invline` (motor de `f877b145`) | motor worktree ×2 | 2.ª corrida idéntica; `['ok']`, 0 FK |
| Con la 507, las cuatro | motor worktree ×2 | `old`, `nocols`, `new`: 0 objetos nuevos y 2.ª idéntica; `invline`: nuevas `logistics_loading_authorizations` y `logistics_shipment_photos` (+5 autoíndices), 2.ª idéntica; `['ok']`, 0 FK; `target_schema_version: 507` |

Nota: `nocols` exigió borrar las vistas en la copia antes de `DROP COLUMN`: una base recién migrada
con `sdlc/sdlc-sync-006` trae vistas rotas (`v_whatsapp_config` → `no such table: main.whatsapp_numeros`,
`v_flujo_caja_diario` → `no such column: tipo_movimiento`, y `v_negative_inventory` sobre
`branch_inventory_old`). Preexistente.

**Pruebas.** `test_505_506_inventory_columns.py` (+1: base que ya las corrió como 172/173, esquema
idéntico, integrity ok), `test_507_logistics_172_173_reapply.py` (3, nuevo), `test_migration_audit.py`,
`test_standalone_migrations_registered.py` → `16 passed in 2.51s`.
`test_clean_birth_guardrails.py::test_reportes_analytics_tables_are_born_clean`,
`tests/unit/software_distribution`, `test_485_security_outbox.py`, `test_known_failures_only_shrink.py`,
`tests/integration/logistics` → `3 failed, 172 passed in 692.02s`. Las 3 fallas son preexistentes:
las mismas corren sobre el árbol de `sdlc/sdlc-sync-006` y fallan igual (`3 failed in 249.26s`):
`test_container_labels_qr_20261017.py::test_preview_decodes_with_the_same_reader_the_phone_uses`
(`TIMEOUT`), `::test_pwa_loads_without_javascript_errors_in_an_old_browser` (`jsQR no cargó`),
`test_logistics_qr_secret_store.py::test_dead_configuration_keys_are_retired_and_nothing_reads_them`
(`backend/infrastructure/central/sync_inbox_repository.py` contiene `'app_version'`).

### Preguntas nuevas

6. **SDLC-CORE-004 / 507:** se agregó porque el arreglo era aditivo, pero sólo afecta bases migradas
   con el código de la línea de Inventario del 2026-08-02 (de sesión en la nube, nunca punta de rama
   ni etiqueta). ¿Se conserva la 507 como red o se retira?
7. **Versión de esquema de estación:** es el máximo numérico (`backend/shared/schema_versions.py`). Con
   505-507 una estación queda en 507 aunque luego se fusionen lotes con 486-504; el actualizador
   (`eligibility.py:126`) compara sólo ese máximo. ¿Se acepta, o la numeración de lotes debe fusionarse
   en orden?

### Defectos vistos fuera de alcance

- Vistas rotas en una base nacida con `sdlc/sdlc-sync-006` (`v_whatsapp_config`, `v_flujo_caja_diario`,
  `v_negative_inventory`); impiden `ALTER TABLE ... DROP COLUMN` en esa base.
- Las 3 fallas de `tests/integration/logistics` listadas arriba (no están en `known_failures.txt`).

## Ajustes por decisiones del 2026-12-09

| Ítem | Decisión | Estado | Commit |
|---|---|---|---|
| SDLC-CORE-004 | 1. La 507 se CONSERVA; documentar para qué existe y cuándo retirarla | **LISTO** | `67f591fa` |
| SDLC-CORE-004 | 2a. El motor aplica por la lista de aplicadas, una por una y en orden | **LISTO** (ya lo hacía; fijado con pruebas) | `67f591fa` |
| SDLC-CORE-004 | 2b. Respaldo de la base antes de migrar pendientes | **LISTO** (ya existía; fijado con pruebas) | `67f591fa` |
| SDLC-CORE-004 | 2c. Migración nueva > última publicada | **LISTO** (guardia viva, hoy vacía: no hay ninguna etiqueta `v*`) | `67f591fa` |

### 1. La 507 se conserva

- `migrations/MIGRATION_LOG.md`, bajo «507 — 172/173 de Logística sombreadas»: existe sólo para bases
  migradas con la línea de Inventario del 2026-08-02; en las demás es no-op. Condición para retirarla:
  todas las estaciones por encima de 507.
- Hallazgo al documentarla: retirar NO puede ser quitarla del motor. `SchemaCompatibilityStep`
  (`backend/bootstrap/steps/schema_compatibility_step.py:40-49`) detiene el arranque si la base tiene
  versiones que el binario no conoce (`applied - known_migration_versions()`), así que todas las
  estaciones que ya corrieron "507" quedarían bloqueadas. Retirarla = `run()` vacío y conservar la
  entrada; dicho en el log y en el comentario del motor (`engine.py:402-405`).

### 2a. El motor decide por la lista de aplicadas

- Evidencia: `up()` recorre `MIGRATIONS` (`backend/infrastructure/db/migrations/engine.py:448`) y salta
  sólo las versiones presentes en `schema_migrations` (`:452`, `_already_run` en `:419`). No hay
  comparación contra el máximo. No hubo que corregir el motor.
- El orden de ejecución es el de la lista; la guardia de orden numérico cubría sólo desde 354 y ahora
  cubre todo el carril (`tests/architecture/test_standalone_migrations_registered.py`, la lista ya estaba
  ordenada). En `fix/integracion-ronda-4` (`25ff1dda`) y en los lotes 25-32 el registro está ordenado y
  sin repetidas (comprobado leyendo `engine.py` de cada rama).
- Prueba nueva `tests/integration/bootstrap/test_sdlc_core004_station_jump.py`: registro
  480/486/490/495/505/506/507/525 con 480 y 505–507 aplicadas → corren `486, 490, 495, 525` en ese orden,
  quedan las 8, una segunda corrida no repite nada. Con un motor mutante que compara sólo el máximo
  (`_already_run` = `version <= max(aplicadas)`, conftest en el directorio temporal):
  `2 failed, 2 passed` (`Extra items in the right set: '495' '486' '490'`).
- Con migraciones reales: árbol de `fix/integracion-ronda-4` (`git archive`) en el directorio temporal,
  base temporal migrada con el registro SIN 486/490/495–500 y luego arranque real
  (`run_database_bootstrap_sequence`) con el registro completo. Salida literal:

  ```
  paso 1: filas 376 | máximo 527 | faltan ['486', '490', '495', '496', '497', '498', '499', '500']
  paso 2: success True | fallo None
  paso 2: ejecutadas en orden ['486', '490', '495', '496', '497', '498', '499', '500']
  respaldo: tiene alguna del hueco? [] | _probe 1
  final: faltan del registro [] | integrity ['ok'] | fk 0
  ```

### 2b. Respaldo antes de migrar

- Ya existía (SDLC-ARQ-INST-001). `PreMigrationBackupStep`
  (`backend/bootstrap/steps/pre_migration_backup_step.py:63-80`) calcula pendientes como conjunto
  registradas − aplicadas (`:31-38`): un hueco por debajo del máximo cuenta como pendiente. Respalda con
  `SQLiteBackupService.create` (`source_conn.backup(...)`, `backend/infrastructure/db/sqlite_backup.py:149`,
  verificado por conteo de filas) en `context.backups_dir` = `AppPaths.backups_dir` (`frontend/desktop/app.py:248-249`);
  si el respaldo falla, el arranque se detiene sin migrar.
- Va justo antes de `DatabaseMigrationStep` en las dos secuencias: `backend/bootstrap/run_database_bootstrap.py:56-65`
  y `backend/bootstrap/default_steps.py:30-32`. El actualizador además respalda antes de instalar
  (`backend/application/software_updates/update_transaction.py:140`, `pre-update-<versión>`).
- Supuesto: retención = la actual (no se podan respaldos). No se cambió.
- Pruebas nuevas (mismo archivo): el respaldo existe antes de que corra la primera intermedia (cada
  migración falsa lo comprueba al ejecutarse), el respaldo tiene exactamente 480/505/506/507 y la base
  migrada las 8; y ambas secuencias de arranque tienen el respaldo inmediatamente antes de migrar.

### 2c. Lo nuevo va por encima de lo publicado

- «Publicada» = registrada en el commit de la última etiqueta `v*` (la única que publica
  `windows-release.yml`, línea 360). Archivo versionado `backend/infrastructure/db/migrations/published.py`
  (`PUBLISHED_TAG`, `PUBLISHED_VERSIONS`, regla `below_published`). Al liberar, el responsable corre
  `python scripts/release/record_published_migrations.py vX.Y.Z` antes de etiquetar, hace commit y
  etiqueta ese commit (docstring del archivo y `MIGRATION_LOG.md`).
- Valor actual: `git tag -l 'v*'` → vacío; `git ls-remote --tags origin` → sólo `backup-v2.0`. Nunca se
  ha liberado: `PUBLISHED_TAG = None`, conjunto vacío; la guardia no restringe nada hasta la primera
  etiqueta.
- Guardia `tests/architecture/test_migrations_above_published.py` (5 pruebas): registro actual contra lo
  publicado; coherencia etiqueta/conjunto; la regla con conjuntos sintéticos (publicado {000, 480,
  505–507} + registrado 486/490/525 → `['486', '490']`; carril PostgreSQL ignorado); el script escribe
  exactamente lo que registra el motor y reemplaza al volver a liberar; rechaza `backup-v2.0`.
- Ronda 4: registro de `fix/integracion-ronda-4` (`25ff1dda`, incluye 486, 490, 495–500, 505–507,
  525–527) evaluado con `below_published`: contra lo publicado real → `[]`; contra el registro de
  `sdlc/sdlc-sync-006` como si fuera lo publicado (máximo 485) → `[]`. Todas pasan.

### Pruebas

- `test_sdlc_core004_station_jump.py`, `test_migrations_above_published.py`,
  `test_standalone_migrations_registered.py` → ``14 passed in 5.47s``.
- Paquetes relacionados (`test_pre_migration_backup.py`, `test_505_506_inventory_columns.py`,
  `test_507_logistics_172_173_reapply.py`, `test_migration_audit.py`, `tests/unit/software_distribution`
  + los tres de arriba) → `127 passed in 126.06s`.
- Arquitectura que lee el paquete de migraciones o el esquema de estación (`test_station_never_talks_to_postgresql`, `test_cash_register_schema_lives_in_migrations`, `test_losses_schema_lives_in_migrations`, `test_transfers_schema_is_migration_owned`, `test_inventory_legacy_archival`, `test_legacy_inventory_drop_is_parked_and_guarded`, `tests/unit/software_distribution/test_schema_versions.py`, `tests/integration/software_distribution/test_update_preserves_station.py` + los tres nuevos/cambiados) → `72 passed in 461.54s`.

### Preguntas nuevas

8. **SDLC-CORE-004 / publicado:** no hay ninguna etiqueta `v*`, así que la guardia está vacía. Si ya hay
   estaciones en producción instaladas desde una rama (no desde una etiqueta), su versión no cuenta como
   publicada. ¿Se toma como primera línea base el registro de `sdlc/sdlc-sync-006` (máximo 485) o se
   espera a la primera etiqueta?
9. **SDLC-CORE-004 / liberación:** el registro de lo publicado depende de que el responsable corra el
   script antes de etiquetar. ¿Se agrega a `verify_release.py` (job de publicación) una comprobación de
   que en la etiqueta `PUBLISHED_TAG` = la etiqueta y publicado = registrado? No se tocó el workflow.
