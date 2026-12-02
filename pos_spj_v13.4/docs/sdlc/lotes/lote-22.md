# Lote 22 — Activos (rama `fix/lote-22`)

Base: `claude/erp-financial-bounded-context-uqxz6b` @ `f1ec7503`. Corrección directa de intents aprobados
(sin spec/plan). Fecha: 2026-12-01.

## Estado por ítem (bitácora)

- SDLC-ASSET-008 · LISTO · `e678eb59`
- SDLC-ASSET-009 · BLOQUEADO parcial · `e221c19f` (todo hecho salvo la lista de MIME permitidos y el tamaño máximo: pregunta abierta)
- SDLC-ASSET-010 · LISTO (migración 450) · `f84edbc1`, `718d1a9d` (procede: lo pendiente de 009 es de documentos, fuera de su alcance)
- SDLC-ASSET-012 · LISTO · `bafead6d`
- SDLC-ASSET-011 · saltado (intent en borrador) · ESPERA
- SDLC-ASSET-013 · saltado (depende de SDLC-ASSET-011) · ESPERA

| Ítem | Estado | Commit |
|------|--------|--------|
| SDLC-ASSET-008 | LISTO | `e678eb59` |
| SDLC-ASSET-009 | BLOQUEADO parcial (decisión pendiente) | `e221c19f` |
| SDLC-ASSET-010 | LISTO (450) | `f84edbc1`, `718d1a9d` |
| SDLC-ASSET-012 | LISTO | `bafead6d` |
| SDLC-ASSET-011 | ESPERA (intent en borrador, no se procesó) | — |
| SDLC-ASSET-013 | ESPERA (depende de 011) | — |

## SDLC-ASSET-008 — LISTO

Evidencia comprobada en la base (`asset_transfer.py:76-82`, `maintenance_work_order.py:101-107`,
`asset_capitalization_proposal.py:90-94,117-124`, `asset.py:73,140-146`, `asset_disposal_request.py:49,57`):
seguía todo.

- Solicitante ≠ aprobador (`SegregationOfDutiesError`) en `AssetTransfer.approve`, `MaintenanceWorkOrder.approve`
  (contra `created_by_user_id`) y `AssetCapitalizationProposal.approve` (contra `submitted_by`).
- Propuesta APPROVED ya no se cancela (POSTED ya era terminal). UNDER_REVIEW sigue cancelable.
- Decisión 2026-11-02: en tránsito no se cancela; `reject(..., rejected_by=)` en IN_TRANSIT (rechazo al
  recibir, exige quién rechaza y que no sea el solicitante), marca `returns_to_source` y
  `resulting_branch_id()` devuelve el origen.
- `Asset.relocate` sólo dentro de la sucursal (o la primera colocación); cambiar de sucursal es
  `Asset.apply_transfer(transfer)` con la transferencia RECEIVED, del mismo activo y con origen = sucursal actual.
- `Asset.version` sube en cada mutación (`_touch`).
- Pérdida/robo exige `evidence_reference` y `audit_alert()` devuelve el evento `ASSET_LOSS_REPORTED` /
  `ASSET_THEFT_REPORTED` (contrato; el despacho llega con los casos de uso, SDLC-ASSET-011).
- Prueba: `tests/unit/assets/test_asset_domain_sod_and_flow.py` (fallaba al importar). Se ajustaron 3 pruebas que
  fijaban el comportamiento anterior: reubicar a otra sucursal (`test_asset_entity.py`), rechazar en tránsito
  (`test_asset_transfer.py`, ahora exige receptor) y pérdida sin evidencia (`test_asset_disposal.py`).

## SDLC-ASSET-009 — BLOQUEADO parcial

Hecho (evidencia comprobada: seguía todo):
- Ubicación raíz COMPANY sin padre ni sucursal (`branch_id` opcional sólo para COMPANY).
- `AssetPhysicalInventoryLine` exige `operation_id` (la UNIQUE va con la persistencia de SDLC-ASSET-025).
- Token QR con `secrets.token_urlsafe(24)` (no UUIDv7: no revela la fecha de emisión).
- Seguro alcanza EXPIRING (ventana de 30 días, la misma que `AssetWarranty`).
- OT asignada con `under_warranty=True` o de tipo WARRANTY con proveedor → `WARRANTY_PROVIDER`.
- Inspección con plantilla: `record_result(..., template=)` valida plantilla/tipo, reactivos ajenos o repetidos,
  obligatorios y tipo de respuesta (BOOLEAN, NUMBER con `Decimal`, CHOICE).
- Documento: hash SHA-256 hex (acepta prefijo `sha256:`) y MIME con forma `tipo/subtipo`.
- Excepciones: `InvalidMoneyError` (seguro) y `AssetConditionInvalidError` (condición inválida) ya se lanzan;
  `AssetAlreadyExistsError`, `DuplicateOperationError` y `AssetTagDuplicateError` las lanza la persistencia de
  SDLC-ASSET-010. Se corrigió el docstring que afirmaba una UNIQUE inexistente.
- Prueba: `tests/unit/assets/test_asset_domain_validations.py` (29 de 33 fallaban).

**Falta (decisión de negocio sin responder, `BACKLOG.md` «Preguntas abiertas»):** ¿lista de tipos de archivo
permitidos para documentos y fotos de activos, y tamaño máximo? Sigue en 25 MB y cualquier MIME bien formado.

## SDLC-ASSET-010 — LISTO (migración 450)

- `backend/infrastructure/db/schema/assets_schema.py` + `migrations/standalone/450_assets_registry_schema.py`
  (registrada en el motor oficial): `asset_categories` (seed configurable de §15, 10 categorías),
  `asset_locations`, `asset_registry` (el activo; `assets` es tabla legacy retirada por la 414 y la guardia
  prohíbe recrearla), `asset_tags`, `asset_number_settings`. UUIDv7 TEXT NOT NULL con CHECK, enums con CHECK, sin
  REAL. UNIQUE de §88: `operation_id`, `asset_number`, `tag_number`, `qr_public_token` y serie (índice parcial).
- Repositorios `backend/infrastructure/db/repositories/assets/` (activo, categoría, ubicación, etiqueta, formato de
  folio) y `AssetsUnitOfWork`. Duplicados → errores de dominio; `update` del activo con concurrencia optimista
  por `version` (`AssetConcurrencyError`, nueva).
- Folio por sucursal (decisión 2026-11-02, lo configura el gerente): `AssetNumberFormat` (prefijo, dígitos 4–10,
  con/sin código de sucursal) por sucursal en `asset_number_settings`; por omisión `ACT-<código>-000001`. El
  consecutivo usa `document_number_sequences` en filas propias `ACTIVOS:<serie>` (revisión del diff: con un prefijo
  de otro documento, p. ej. «V», consumía el consecutivo de ventas; corregido en `718d1a9d`).
- `PENDING_ASSET_ROOTS` quedó vacío: la guardia de UUIDv7 ya revisa el esquema (no se omite).
- Allowlist `SCHEMA_CHANGES_OUTSIDE_MIGRATIONS_ALLOWLIST` +1 entrada (`assets_schema.py`: 5), como los demás
  esquemas que sólo ejecuta una migración.
- Pruebas: `tests/integration/test_assets_persistence.py` (18, SQLite real con la cadena completa; fallaba al
  importar) y `tests/unit/assets/test_asset_number_format.py`.

## SDLC-ASSET-012 — LISTO

- `create_assets_view` inyecta `build_asset_query_services(connection)`
  (`backend/application/assets/queries/composition.py`): tablero, directorio y detalle sobre los repositorios de
  010; nombres de sucursal/usuario por `SqliteAssetDisplayNames` (nunca un UUID en pantalla).
- Directorio (§93 con dato): Folio, Etiqueta, Activo, Categoría, Serie, Sucursal, Ubicación, Custodio, Condición,
  Estado; búsqueda por folio/nombre/serie/etiqueta y filtros de sucursal (actual / todas / una), categoría,
  ubicación, custodio, estado, condición, criticidad y garantía. Sin «Valor proyectado» (SDLC-ASSET-024) ni
  «Acciones» (SDLC-ASSET-011).
- Detalle (§94) con pestañas con `route_id`: `assets.detail.summary`, `.information`, `.location`, `.custody`.
- `AssetDetailQueryService` acepta `assignments=None` hasta SDLC-ASSET-014: «custodio activo» sale del custodio del
  activo.
- Prueba: `tests/integration/test_assets_shell_composition.py` (4; fallaban) — composición real, sin presentador
  falso. Las fakes de directorio de `test_assets_ui_pages.py` ganaron `list_all` (contrato del servicio).

## Migraciones

- 450 `assets_registry_schema` — registrada en `backend/infrastructure/db/migrations/engine.py`, documentada en
  `migrations/MIGRATION_LOG.md`, probada sólo en bases temporales en memoria (cadena completa m000 + motor y
  re-ejecución idempotente). No se probó sobre una copia de la base real.

## Resultados finales

- `python -m compileall -q .`: sin errores.
- `tests/architecture` de activos (24 archivos), finanzas, permisos, migraciones, UUID (sin
  `test_uuidv7_cutover_protection.py`), dinero (`float`/`REAL`/Decimal), esquema, `test_text_pk_not_null.py`,
  `test_known_failures_only_shrink.py`, `test_standalone_migrations_registered.py`: 174 passed, 2 xfailed
  (conocidos) + 91 passed en la corrida de activos/integración.
- `test_no_schema_changes_outside_migrations.py` (se cuelga en Windows con pytest): su única función se ejecutó
  directamente con `python -c` → OK.
- `tests/architecture/test_clean_birth_guardrails.py` en dos tandas: 19 + 19 passed.
- `tests/unit/assets`: 333 passed. `tests/unit/finance` + `tests/unit/test_finance_shell_registration.py` +
  `tests/unit/document_output` + `tests/integration/document_output`: 418 passed. `tests/integration/finance`:
  315 passed. `tests/unit/assets` + 6 integraciones de Activos + `tests/unit/shell` + `tests/integration/shell`:
  783 passed, pero tardó 33 min (el `timeout 590` no la cortó en Windows); lo lento es `tests/unit/shell` /
  `tests/integration/shell` (Activos solo: ~1 min). No se colgó ninguna prueba.
- Tras el último commit (`718d1a9d`): guardias `test_asset*`/`test_assets*` 42 passed; persistencia + composición
  22 passed.

## Fallos preexistentes

- Ninguno nuevo en lo corrido. No se tocó `tests/known_failures.txt`.

## Supuestos

- 009 queda «BLOQUEADO parcial»; 010 y 012 se procesaron porque lo pendiente (MIME/tamaño de documentos) no toca
  activo, categoría, ubicación ni etiqueta.
- Serie única global (§88 literal), no por fabricante.
- Cancelar una propuesta UNDER_REVIEW sigue permitido (el objetivo sólo nombra APPROVED/POSTED).
- Validación de MIME y hash: técnica (forma), no la lista de negocio.
- Ventana de «por vencer» del seguro: 30 días, igual que garantías.
- La pantalla/permiso para que el gerente edite el formato del folio (`ACTIVOS.configuracion.editar`) es
  SDLC-ASSET-031; aquí sólo el repositorio (guarda quién lo cambió).

## Defectos vistos fuera de alcance

- `AssetWarranty.refresh_status`: una garantía EXPIRING vuelve a ACTIVE en la siguiente actualización porque
  `is_expiring` exige estado ACTIVE.
