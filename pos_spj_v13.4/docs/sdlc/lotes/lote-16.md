# Lote 16 — WhatsApp (rama `fix/lote-16`)

Base: `claude/erp-financial-bounded-context-uqxz6b` @ `a6ae261a`. Corrección directa
de intents aprobados (sin spec/plan). Fechas: 2026-11-16 a 2026-11-18.

| Ítem | Estado | Commits |
|------|--------|---------|
| SDLC-WA-006 | LISTO | `c12ce804`, `a73b18fa` |
| SDLC-WA-008 | LISTO | `325dff00`, `6cdb7eac` |
| SDLC-WA-012 | LISTO | `39e6bd08` |
| SDLC-WA-013 | LISTO | `7d29603d`, `4f05b574`, `40650d95` |
| SDLC-WA-020 | LISTO | `ee9f88cd` |
| SDLC-WA-028 | ESPERA: depende de SDLC-WA-003, que está bloqueado | — |

## SDLC-WA-006: trabajadores y webhook (LISTO)
- `bootstrap/channel_workers.py` corre `OutboundDispatcher.run_once` cada 15 s. Arranca y se detiene con el `lifespan` de `main.py`, antes de que se cierre la conexión. Antes nadie lo llamaba.
- El reclamo del outbox es exclusivo entre procesos: un UPDATE condicionado a `attempts` más un plazo de 300 s. El canal no toca las filas con `$.source` (los avisos de Pedidos que encola y drena el ERP, SDLC-ORD-006). Así se evita el doble envío que anunció lote 6.
- El webhook procesa todos los mensajes del lote, no sólo `messages[0]`. Si uno falla, suelta su marca de visto (`ConversationStore.forget_message`) y responde 500 para que Meta lo reentregue. El INSERT único de `message_log` sirve de reclamo atómico.
- Se retiró `ReminderEngine` junto con `priority_queue.py`: no tenía instancia ni consumidor, y su tabla INTEGER chocaba con `wa_reminder_queue.id TEXT`.
- Prueba: `whatsapp_service/tests/test_wa006_workers_and_webhook_retry.py` (8).
- Fuera de alcance: los estados sent/delivered/read y los mensajes que corta el limitador siguen sin persistirse (SDLC-WA-019/039). `InboxWorker` no se arranca porque su manejador es un no-op y el webhook vivo no escribe `whatsapp_inbox`.

## SDLC-WA-008: secretos (LISTO)
- `settings.get_mp_access_token()` y `get_erp_api_key()` leen las credenciales `wa_mp_access_token` y `wa_erp_api_key` de la instancia WHATSAPP a través del `SecretStore`. El entorno queda sólo como respaldo cuando no hay instancia. Los usan `pago_flow`, el webhook y el gateway de Mercado Pago, el gate de arranque y `ERPBridge._api_key`, que se resuelve en el momento y sólo si hay URL.
- `whatsapp_credential_resolver` ya no lee `configuraciones.wa_*`. El responsable confirmó que ninguna instalación lo usa. Ningún código lee los tokens de `whatsapp_numeros`.
- Prueba: `whatsapp_service/tests/test_wa008_channel_secrets_from_store.py` (5). Se reescribieron dos pruebas que fijaban `configuraciones` como contrato: `whatsapp_service/tests/test_secret_store.py` y `tests/integration/integrations/test_whatsapp_client_contract.py`.

## SDLC-WA-012: identidad por teléfono (LISTO)
- `backend/shared/phone.py` es el normalizador E.164 único: `521…` y `52…` dan el mismo teléfono. `whatsapp_service/phone_number.py` lo reexporta.
- `find_cliente_by_phone` usa los últimos 10 dígitos sólo para acotar candidatos y luego compara el E.164 completo. Si hay empate lanza `AmbiguousCustomerPhoneError`, y el router no asigna cliente ni da de alta uno nuevo. El pago de Mercado Pago y la respuesta a un ajuste también comparan el teléfono exacto.
- Prueba: `whatsapp_service/tests/test_wa012_customer_identity_exact_phone.py` (7).
- Sin hacer: el camino vivo todavía no persiste `WhatsAppIdentity`, porque eso es parte del corte SDLC-WA-019. Los validadores E.164 del ERP (RRHH, notificaciones, caja) sólo validan, no normalizan, y no se fusionaron.

## SDLC-WA-013: sucursal y números (LISTO)
- Se quitaron del canal todos los `sucursal_id or 1`, `= 1` y `.get("sucursal_id", 1)`.
- Un pedido o una cotización en curso sin sucursal ya no avanza: guarda la intención y le pide la sucursal al cliente, como decidió el responsable. Abrir un pedido o una cotización desde el menú también la exige.
- `ProductMatcher.set_sucursal(ctx.sucursal_id)` se llama en cada mensaje.
- Prueba: `whatsapp_service/tests/test_wa013_no_invented_branch.py` (4).

### Decisión del responsable 2026-11-20
- Respuesta de Alfred: «visto bueno a pasar los números de WhatsApp». Ya antes había dicho: «No hay ningún dato de WA en las tablas».
- Hecho en `4f05b574`: `NumberRegistry` lee `whatsapp_channel_numbers`; la respuesta sale por el número que recibió el mensaje y el aviso por el de la sucursal, con el token de su cuenta; si no hay números, se avisa en el log y `/health` marca `channel_numbers` DEGRADED. Prueba: `whatsapp_service/tests/test_wa013_canonical_channel_numbers.py` (6).
- Hecho en `40650d95`: la migración 411 retira la tabla `whatsapp_numeros`, que ya nadie lee. Sólo la borra si está vacía: si tiene filas se detiene con un mensaje y no toca nada. Está registrada en `engine.py` y en `MIGRATION_LOG.md`. Prueba: `tests/integration/test_migration_411_retire_whatsapp_numeros.py` (4, sobre bases temporales). La guardia `test_clean_birth_guardrails` ahora exige que la tabla no exista.
- Aceptado: hasta que exista el alta de números (SDLC-WA-043) el registro queda vacío; todo número se trata como global y el envío usa el número de la integración.

## SDLC-WA-020: ids UUIDv7 (LISTO)
- Se quitaron 9 `int()` sobre identidades: resolvedor de IA, router, flujos de pedido, cotización y sucursal, `confirm_order_use_case` y `delivery_router`. `DeliveryStatusRequest.venta_id` pasa a ser `str`.
- Prueba de arquitectura incluida en `whatsapp_service/tests/test_wa020_uuid_product_selection.py` (6).
- Quedan anotaciones `: int` en algunas firmas. Son sólo indicaciones de tipo y no convierten el valor.

## Migraciones
- **411** `411_retire_whatsapp_numeros`: borra la tabla legacy si está vacía y se detiene si tiene filas. No se usaron 412–413 ni `p011`. Sólo se probó sobre bases temporales.

## Resultados finales
- `python -m compileall -q .` (desde `pos_spj_v13.4/`): exit 0.
- `tests/architecture`, corrido archivo por archivo (272 archivos): 935 passed, 0 failed, 23 xfailed, 1 skipped y 1 XPASS (`test_whatsapp_runtime_imports`, el de SDLC-WA-016, que se acepta).
- `whatsapp_service/tests`: 880 passed y 13 failed después del corte de números del 2026-11-21 (antes, 874). Las 13 son exactamente las de la línea base: `test_conversation_quote_context`, `test_cotizacion_flow_phase6`, `test_intent_resolver*` (6), `test_message_router_branch_switch`, `test_message_router_intent_resolver_integration` (2) y `test_wa_event_log_insert` (2).
- Después de la migración 411: `test_clean_birth_guardrails.py` (37 passed, 1 xfailed), `test_standalone_migrations_registered.py`, `test_uuid_cutover_migration_gated.py` y `test_uuid_identity_guard.py` (11 passed). `compileall` exit 0.
- Pruebas del ERP tocadas: `test_whatsapp_client_contract.py` y `configuracion/test_whatsapp_credentials_regression.py` pasan.
- Preexistentes ajenos a este lote:
  - `tests/test_wa_bridge.py`: 29 errores «ERP database does not exist», porque el fixture usa `:memory:`.
  - `tests/test_wa_refactor.py`: 12 fallas y 3 errores (`core` no existe, falta la tabla `wa_business_idempotency`, y el verify token se parchea sobre un módulo duplicado).
  - No se agregó nada a `known_failures.txt`.
- Ojo de entorno: el `.venv` resuelve `backend` y `migrations` del repo principal. Hay que poner `PYTHONPATH` con el worktree **y** con `worktree/pos_spj_v13.4`.

## Decisiones a confirmar
| Ítem | Decisión o pregunta |
|------|---------------------|
| WA-006 | Los recordatorios se **retiraron** en lugar de activarse. |
| WA-006 | La «bandeja reintentable» de entrada es la reentrega de Meta (500), no `whatsapp_inbox`. Un mensaje que falla siempre se reintenta hasta que Meta lo descarta: no hay dead letter (SDLC-WA-039). Al reprocesarse, los avisos al cliente pueden repetirse; la confirmación del pedido sigue protegida por `BusinessIdempotencyService`. |
| WA-008 | El valor enmascarado, la rotación y el estado viven en el `SecretReference` del almacén y no se duplican en `whatsapp_business_accounts`. Las columnas `meta_token`/`twilio_token` no se purgaron. El entorno sigue como respaldo cuando no hay instancia. |
| WA-012 | Ante un empate el canal responde «un asesor confirmará tu cuenta» y se detiene, sin handoff automático. El texto lo escribió el corrector. |
| WA-013 | Respondida el 2026-11-20: se cortó a `whatsapp_channel_numbers`. Para mapear rol a flujo se eligió: `BRANCH_SALES`/`BRANCH_ORDERS`/`DELIVERY` → ventas, `INTERNAL_OPERATIONS` → interno, `MARKETING` → sólo notificaciones. El aviso de una sucursal sale por `BRANCH_SALES`, luego por `BRANCH_ORDERS`, luego por `DELIVERY`. |
| WA-013 | El matcher es compartido entre conversaciones. Si dos mensajes de sucursales distintas se intercalan durante un `await` de la IA, podrían cruzarse. |
