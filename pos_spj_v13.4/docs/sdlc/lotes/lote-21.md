# Lote 21 — WhatsApp (rama `fix/lote-21`)

Base: `claude/erp-financial-bounded-context-uqxz6b` @ `f1ec7503`. Corrección directa de intents
aprobados (sin spec/plan). Fecha: 2026-11-30 / 2026-12-01. Orden por decisión del responsable:
WA-009 antes de WA-003 (2026-11-22); WA-003/021/029 antes de retirar `delivery_orders`
(2026-11-21). `delivery_orders` NO se retiró aquí (es SDLC-CRM-002).

| Ítem | Estado | Commit |
|------|--------|--------|
| SDLC-WA-009 | LISTO (440) | `8709a79b`, `b915ec80` |
| SDLC-WA-003 | LISTO | `40e8c457`, `63518d05` |
| SDLC-WA-021 | LISTO | `dcb65ea4` |
| SDLC-WA-029 | LISTO (441) | `3b21fa47` |
| SDLC-WA-034 | BLOQUEADO (parcial: el envío ya no crea clientes) | `18c36ad5` |
| SDLC-WA-035 | ESPERA (depende de WA-034; además tiene pregunta abierta propia) | — |
| SDLC-WA-038 | LISTO | `bd70e57a` |
| SDLC-WA-007 | LISTO (442) | `fb360b2e` |
| SDLC-WA-016 | BLOQUEADO (parcial: sin `sys.path` en ejecución; el rediseño del arranque necesita spec) | `bc9e9e62` |

## SDLC-WA-009 — LISTO
Identidad de servicio en **tabla propia** (decisión 2026-11-02). Migración 440:
`service_identities` (permisos mínimos explícitos, ACTIVE/REVOKED), `service_identity_keys` (`kid`,
referencia al almacén de secretos, varias ACTIVE para rotar), `service_request_nonces` (persistentes)
y `service_identity_events` (rastro con `correlation_id`). Firma canónica compartida
`backend/shared/security/service_signature.py` (método, ruta+query, service_id, kid, timestamp, nonce,
correlation_id, sha256 del cuerpo). Verificador/administración/`PermissionChecker` en
`backend/security/service_identity/`; consola `scripts/service_identities.py issue|revoke-key|revoke`.
Bridge: sin `X-API-Key` fija, cada solicitud firmada (`erp_api_key` + `erp_api_key_id` de Integraciones).
ERP→WA: el middleware guarda los nonces en `service_request_nonces` (sobreviven a reinicios; en producción
falla cerrado si la tabla falta).
Pruebas: `tests/unit/test_wa009_service_identity.py` (8), `whatsapp_service/tests/test_wa009_signed_erp_calls.py` (4, fallaban).

## SDLC-WA-003 — LISTO
ERP: `POST /api/v1/pedidos` (`CaptureOrderUseCase` → `customer_orders`, canal WHATSAPP, tarifica el
servidor) y `POST /api/v1/cotizaciones` (`CreateQuoteUseCase`), firmadas con la identidad del canal;
el actor auditado es el id de la identidad con sus permisos mínimos (403 sin permiso, 401 sin firma).
`backend/application/whatsapp_channel/workflow.py` + `backend/api/routers/whatsapp_channel.py`,
montado en `backend/api/main.py` y compuesto en `backend/api/service_host.py`. Cliente legacy →
maestro por `ResolveLegacyCustomerUseCase`; un id inexistente se rechaza y `0` = sin cliente.
Bridge: un solo camino (sin respaldo SQLite que inserte en `ventas`/`cotizaciones` con `lastrowid`),
`operation_id` UUIDv7, sin precio; gateways de delivery/pago hacen `return` tras la API;
`ERPBridge.create` ya no está duplicado (`create_quote`), los clientes de API llaman la operación explícita.
Pruebas: `tests/integration/test_wa003_whatsapp_channel_api.py` (8; la primera fallaba con 404 al quitar
la ruta), `whatsapp_service/tests/test_wa003_bridge_contract.py` (5; 4 fallaban).
Fuera de alcance: alta/búsqueda de clientes por la API (va con WA-034, registro con consentimiento);
`PATCH /api/v1/pedidos/{id}/estado` y anticipos siguen sin ruta en el ERP (WA-032/WA-004).

## SDLC-WA-021 — LISTO
`ConfirmWhatsAppOrderUseCase` manda sólo referencias (producto, cantidad, unidad); el resultado trae las
líneas tarifadas por el ERP y `precio_actualizado`. La confirmación muestra el resumen del ERP
(`confirmed_order_summary`) y avisa «quedó al precio vigente» si cambió.
Prueba: `whatsapp_service/tests/test_wa021_server_price_on_confirm.py` (3, fallaban).
Pendiente honesto: la conversación aún guarda el precio para el resumen previo a confirmar (informativo);
la existencia mostrada sigue siendo la de la consulta.

## SDLC-WA-029 — LISTO
`RecordCustomerAdjustmentResponseUseCase` (Orders, `customer_orders`): ubica el pedido por teléfono E.164
exacto; rechazo se aplica; aceptación se aplica hasta el tope (decisión 2026-11-02: 500, configurable en
`orders_delivery_settings`, clave `customer_adjustment_self_approval_max`); arriba queda en el rastro
(`CUSTOMER_ADJUSTMENT_ACCEPTED_PENDING_STAFF`) y la línea sigue esperando a un empleado con
`CUSTOMER_APPROVAL_OVERRIDE`. Permiso nuevo `DELIVERY.aprobacion_cliente.registrar` sólo para la
identidad del canal (441). Ruta `POST /api/v1/pedidos/ajuste-peso/respuesta`; el canal ya no escribe
`delivery_items`/`delivery_orders`; el aviso del ERP pide ACEPTO/RECHAZO.
Pruebas: `tests/integration/test_wa029_customer_adjustment_response.py` (5),
`whatsapp_service/tests/test_wa029_adjustment_response_command.py` (4; 3 fallaban).
`erp/adjustment_approval.py` (legacy) quedó sin llamador: su borrado es SDLC-WA-050.

## SDLC-WA-034 — BLOQUEADO (parcial)
Hecho: el chequeo de consentimiento previo a cada envío sólo lee (antes creaba la fila puente en
`customers` en cada envío). Prueba: `test_sender_consent_gate.py::test_consent_check_never_creates_customers` (fallaba).
Pregunta sin responder: **¿qué versión/texto del aviso de privacidad se muestra en el registro por
WhatsApp?** (el backlog la deja abierta; el ERP no tiene registro de versiones del aviso). Sin eso no se
rediseña el registro (aviso + consentimiento + `CreateCustomerUseCase` + vínculo de identidad) ni se quita
el alta forzada del primer mensaje.

## SDLC-WA-035 — ESPERA
Depende de WA-034 (bloqueado). Además su propia pregunta sigue abierta: qué mensajes son transaccionales
tras una baja y qué palabras exactas cuentan como baja.

## SDLC-WA-038 — LISTO
`OrdersDeliveryWhatsAppClient` arma `WhatsAppClient` con conexión; `OrdersDeliveryNoticeOutbox` lo enlaza a
su conexión (`bound_to`), así encolar y drenar leen la instancia WHATSAPP de Integraciones. El almacén del
sistema se abre sólo si hay credencial que leer.
Prueba: `tests/integration/test_wa038_orders_notices_use_integration_credential.py` (2, fallaban).

## SDLC-WA-007 — LISTO
Migración 442: el motor del ERP crea el esquema del canal (`migrate_channel_schema`); el microservicio
sólo lo valida (`validate_channel_schema`) y sin él no arranca ni crea nada. `pos_notifier` sin
`CREATE TABLE` de respaldo; `IntentResolver` guarda el último error en memoria (antes UPSERT a
`configuraciones` por mensaje); `_new_customer_id` sin `uuid4`.
Pruebas: `whatsapp_service/tests/test_wa007_no_erp_ddl.py` (5, fallaban),
`tests/integration/test_whatsapp_startup_regression.py::test_unmigrated_database_fails_startup_without_ddl`.
Se ajustaron fixtures (`test_pos_notifier_dedupe.py`, arranque) para crear el esquema como el ERP y se
reescribió `test_fallback_inbox_table_uses_uuid_text_identity` (fijaba el DDL de respaldo). En este commit
también se actualizó `test_wa005_core_imports_and_inbox.py::test_adjustment_reply_is_classified_correctly`
al contrato de WA-029 (había quedado roto por WA-029 y se detectó al correr la suite completa).
No se tocaron los `lastrowid` de anticipos/órdenes de compra (SDLC-WA-004 y siguientes).

## SDLC-WA-016 — BLOQUEADO (parcial)
Hecho: ningún módulo del canal modifica `sys.path` en ejecución (salvo el lanzador `service_host.py`).
Prueba: `whatsapp_service/tests/test_wa016_no_runtime_sys_path.py` (fallaba).
No hecho: factory como entrypoint, quitar globals de los webhooks (6+ pruebas los parchean) y el
localizador de servicios del CompositionRoot. Es un rediseño del arranque, no un arreglo mínimo:
necesita `/sdlc-design` + plan.

## Migraciones
440 (identidades de servicio), 441 (permiso de respuesta de ajuste al canal), 442 (esquema del canal por
el motor). Registradas en `backend/infrastructure/db/migrations/engine.py` y en `migrations/MIGRATION_LOG.md`.
Probadas sólo sobre bases temporales (bootstrap y motor completo en memoria/tmp).

## Pruebas finales
- `python -m compileall -q .`: OK.
- `tests/architecture` archivo por archivo (274, sin `test_uuidv7_cutover_protection.py`): todo verde
  salvo `test_text_pk_not_null` (PK TEXT sin NOT NULL en 440/442) → corregido en `b915ec80` y re-verde.
  `test_whatsapp_runtime_imports.py` sale XPASS (ya lo hacía en la base con este entorno; la línea de
  `known_failures.txt` se dejó para SDLC-WA-016).
- `whatsapp_service/tests`: 13 failed / 903 passed; los 13 son exactamente los de la línea base (880/13).
- Pedidos: `tests/integration/orders_delivery` + `tests/unit/test_orders_delivery_*` + WA-029: 527 passed.
- Pruebas que tocan `WhatsAppClient`, permisos/catálogo, API y arranque: sin fallos nuevos.

## Fallos preexistentes (no de este lote)
- `tests/test_wa_bridge.py`, `test_fase_g_api_gateway.py` etc. (raíz de tests): errores de arranque legacy,
  mismos 2 failed / 57 errors antes y después.
- `tests/test_wa_refactor.py`: 11 failed / 3 errors, iguales en la base.
- `tests/integration/test_bi_permissions.py` (3): `no such table: productos` (tabla retirada en 325).
- `tests/integration/test_phase0_phase1_scaffolding.py`: faltan archivos de `backend/infrastructure/updater`.

## Supuestos tomados (confirmar)
- Cotización por WhatsApp sin fecha: vigencia de **7 días** (`DEFAULT_QUOTE_VALIDITY_DAYS`).
- WA-029: «ajuste» = |preparado − pedido| × precio de la línea; el tope 500 es por sucursal.
- Modalidades del canal: `sucursal`/`recoger` → PICKUP, `domicilio` → HOME_DELIVERY. Una dirección de texto
  libre sin código postal no resuelve zona: el pedido a domicilio por WhatsApp se rechaza hasta SDLC-WA-032.
- `operation_id` de pedidos/ajustes lo genera el bridge por llamada (UUIDv7); la idempotencia de la
  confirmación sigue en `BusinessIdempotencyService` del canal.
- La llave del canal se emite por consola; no hay pantalla de identidades de servicio.
