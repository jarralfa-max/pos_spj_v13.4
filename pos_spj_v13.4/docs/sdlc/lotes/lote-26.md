# Lote 26 — WhatsApp (rama `fix/lote-26`)

Base: `sdlc/sdlc-sync-006` @ `e70ae22a`. Corrección directa de intents aprobados
(sin spec/plan). Fecha: 2026-12-07.

## Estado por ítem

- SDLC-WA-048 · LISTO · `607ca793`
- SDLC-WA-010 · LISTO · `e3e284d2` (migración 490)
- SDLC-WA-011 · LISTO · `a8261610` + `197314e1`
- SDLC-WA-019 · BLOQUEADO (decisión de diseño; ver pregunta)
- SDLC-WA-036 · ESPERA (depende de WA-019)
- SDLC-WA-009 · no se tocó (fuera del lote por instrucción)

Migraciones: **490** `490_whatsapp_webhook_delivery_ledger` (registrada en
`backend/infrastructure/db/migrations/engine.py`, documentada en
`migrations/MIGRATION_LOG.md`). No se usaron 491–494.

## SDLC-WA-048 — las pruebas del canal no corrían en CI ni sobre el esquema real

- Seguía vigente: no había job de CI para `whatsapp_service/tests`. La suite resolvía
  `backend`/`whatsapp_service` contra el repo principal, por la instalación editable
  del `.venv`. Además, `settings.ERP_DB_PATH` apuntaba a la base real
  `data/spj_pos_database.db` y las pruebas leían secretos de ahí. Cuatro pruebas legacy
  de la raíz de `tests/` usaban un esquema inventado.
- Hecho:
  - Job `whatsapp-service` en `.github/workflows/ci-segmented.yml`: ubuntu y py3.11, con
    `PYTHONPATH` al worktree.
  - Fixture autouse `_no_real_erp_database` en `whatsapp_service/tests/conftest.py`: con
    `ERP_DB_PATH=""`, el SecretStore cae a variables de entorno.
  - Pruebas viejas corregidas: dobles sin `matcher`/`db`, eventos sobre
    `migrate_channel_schema`, y cierre explícito de la base por el bloqueo de Windows.
  - Movidas con `git mv` al microservicio y reescritas sobre el esquema canónico:
    `test_business_orchestrator`, `test_webhook_edge_regressions`,
    `test_channel_basics` y `test_product_matcher_canonical`.
  - Borradas `tests/test_wa_bridge.py` (esquema falso legacy) y
    `test_remediacion_c_wa_uuid.py` (se fusionó en el matcher).
  - Retiradas sus 3 entradas obsoletas del allowlist de arquitectura.
- Prueba: `whatsapp_service/tests/test_wa048_channel_tests_in_ci.py` (4).
- Pendiente fuera de alcance: siguen con esquema falso
  `test_adjustment_approval_phase7.py` y `test_pos_notifier_dedupe.py`. Necesitan
  tablas del ERP, y los defectos que ocultan son de WA-005/WA-029/WA-050.

## SDLC-WA-010 — reenvío del webhook y rechazos no consultables

- Seguía vigente:
  - Un POST de Meta o MercadoPago, firmado y capturado, podía reenviarse y se procesaba
    otra vez (sólo había dedupe por `message_id` dentro de los mensajes).
  - Los rechazos de firma sólo quedaban en el log.
- Hecho:
  - **Tablas:** migración 490 (`create_webhook_ledger` en
    `migrations/whatsapp_runtime.py`, dentro de `migrate_channel_schema`):
    - `whatsapp_webhook_deliveries`, con `UNIQUE(provider, payload_sha256)`;
    - `whatsapp_webhook_rejections`.
  - **Registro:** `WebhookDeliveryLedger`
    (`whatsapp_service/infrastructure/webhooks/delivery_ledger.py`) con
    `claim`/`release`/`record_rejection`/`count_rejections`. Está registrado en el
    `CompositionRoot` (`REQUIRED_SERVICES` = 43).
  - **Webhooks de Meta y MercadoPago:**
    - registran cada rechazo (firma inválida, sin secreto, repetición);
    - reclaman la entrega antes de procesarla;
    - una repetición responde `{"status": "duplicate"}` y no se procesa;
    - si el proceso falla (500, o ≥400 en MercadoPago), sueltan el reclamo para que el
      reintento legítimo del proveedor no cuente como repetición.
  - **Diagnóstico:** `webhook_rejections` = `{last_hour, by_reason, total}`.
- Pruebas:
  - `whatsapp_service/tests/test_wa010_webhook_replay_ledger.py` (10).
  - `tests/integration/migrations/test_490_whatsapp_webhook_delivery_ledger.py` (3):
    base fresca, base anterior a 490 e idempotencia, todo en copias temporales.
- Notas:
  - La firma de Meta no lleva timestamp, así que no hay ventana de tiempo. La defensa es
    el hash del cuerpo.
  - El registro de entregas no se purga; sólo guarda hashes (queda como pregunta abajo).

## SDLC-WA-011 — retención y datos personales en logs/bitácoras

- Seguía vigente:
  - `message_log` guardaba 500 caracteres en claro, sin caducidad.
  - `ai_intent_log` guardaba 160 caracteres del mensaje y un sha256 sin sal del teléfono,
    que se revierte enumerando números. Sus errores se tragaban.
  - No había purga, y varios logs imprimían el teléfono completo.
- Hecho, con la decisión del responsable del 2026-11-02 (7 días, configurable):
  - `redact_sensitive_text` (`infrastructure/security/redaction.py`) enmascara al
    guardar en `message_log`:
    - corridas de 8 o más dígitos (teléfonos y tarjetas) → `***` + últimos 4;
    - correos → `***@***`.
  - `ai_intent_log` deja `phone_hash`/`message_preview` en NULL. Un fallo al escribir
    se registra en el log (sólo el tipo de excepción).
  - Purga programada:
    - política: `MessageRetentionPolicy` (dominio), configurada con
      `WA_MESSAGE_RETENTION_DAYS`/`WA_MEDIA_RETENTION_DAYS` (inválido → 7);
    - servicio: `MessageRetentionService` borra lo vencido de `message_log` y
      `ai_intent_log` y emite `WA_MESSAGE_RETENTION_PURGED` con conteos, corte y
      política;
    - ejecución: `ChannelWorkers` la corre al arrancar y cada 24 h (`monotonic_ns`, sin
      float), y `channel_runtime` la arma.
  - `redact_phone` en todos los logs del canal que imprimían el teléfono: sender,
    templates, handoff, rate_limiter, routers y webhook.
- Prueba: `whatsapp_service/tests/test_wa011_retention_and_redaction.py` (9). Incluye
  una guardia AST: ningún `logger.*` del servicio imprime una variable de teléfono sin
  redactar.
- Fuera de alcance:
  - La media aún no se guarda (WA-027); `media_days` queda en la política y el evento.
  - `wa_event_log` no se purga, a propósito: es bitácora de auditoría (pregunta abajo).

## SDLC-WA-019 — BLOQUEADO

El worker de la bandeja (`whatsapp_inbox`) no puede procesar mensajes sin decisiones
de diseño:

1. `whatsapp_inbox`/`whatsapp_messages` sólo guardan `payload_reference`, no el
   contenido, así que el worker no puede reconstruir el mensaje.
2. El `ConversationEngine` canónico es sólo una máquina de estados, sin flujos ni
   respuestas. Reescribir los flujos es WA-022/023.
3. `WebhookProcessor` rechaza los números no registrados, y ningún código de producción
   registra `whatsapp_channel_numbers`.

**Pregunta para el responsable:**

- ¿Qué ejecuta el worker de la bandeja: el `MessageRouter`/flujos legacy en segundo
  plano, o se espera a WA-022/023?
- ¿Dónde y cómo se guarda el contenido del mensaje entrante? Queda sujeto a la
  retención de 7 días de WA-011.
- ¿Cómo se registran o migran los números del canal desde la configuración legacy?

Requiere `/sdlc-design`.

## SDLC-WA-036 — ESPERA

Depende de SDLC-WA-019 (BLOQUEADO).

## Pruebas finales

- `python -m compileall -q .` (desde `pos_spj_v13.4/`): exit 0.
- `tests/architecture`: en un solo proceso la corrida muere en silencio hacia el 6–7 %
  (sin resumen; el punto de caída cambia entre corridas y los tests de ese punto pasan
  solos; mismo patrón que registró el lote 12). Por eso se corrió **archivo por archivo**:
  278 archivos, 4 procesos en paralelo con `timeout 900`. 276 con rc 0: **931 passed,
  9 xfailed, 1 xpassed, 0 failed**. Dos archivos lentos y conocidos agotaron el
  timeout en paralelo: `test_clean_birth_guardrails.py` y `test_erp_chain_wiring_ratchet.py`
  (5–9 min solos según los lotes 11 y la integración ronda 2). Se repitieron solos: 47
  pruebas al 100 %, 0 failed, 1 xfailed conocido (SDLC-CORE-008). La salida se cortó
  antes de la línea final con el conteo.
- `whatsapp_service/tests` completo, con `PYTHONPATH` al worktree: 1061 passed,
  1 failed. La falla era la guardia `test_no_float_guardrail`, rota por este lote
  (`Optional[float]` en `channel_workers.py`). Se corrigió en `197314e1`, y la guardia
  más las pruebas de WA-011 y de los workers pasan (35 passed).
- Integración ERP del canal: `test_wa003`, `wa029`, `wa034`, `wa035`, `wa038`,
  `whatsapp_startup_regression` y `migration_411`: 32 passed.
- `test_490_whatsapp_webhook_delivery_ledger.py`: 3 passed.

### Fallas preexistentes

- Muerte silenciosa de `tests/architecture` en un solo proceso (ya registrada en el lote 12).
- Antes del lote, la suite de `whatsapp_service` fallaba entre 22 y 44 pruebas, según el
  entorno, por resolver los paquetes contra el repo principal y leer la base real. WA-048
  lo corrige.
- `scripts/ci/run_domain_tests.sh` no existe y lo referencian los jobs ventas/ui/api de
  `ci-segmented.yml`. Es preexistente; queda fuera de alcance para el backlog.

## Revisión del diff (`sdlc/sdlc-sync-006...HEAD`)

- Sin cambios en dinero, turnos ni permisos.
- Datos: la purga sólo borra `message_log` y `ai_intent_log` vencidos y emite su
  evento de auditoría.
- El registro de entregas suelta el reclamo ante una falla para no perder el reintento
  del proveedor.

## Preguntas abiertas y hallazgos para el backlog

- ¿Se purga `wa_event_log` (contiene datos de eventos del canal) o se conserva como
  auditoría?
- ¿Se purga `whatsapp_webhook_deliveries`? Sólo guarda hashes, pero crece sin límite.
- `scripts/ci/run_domain_tests.sh` falta (ver arriba).
- Esquema falso en `test_adjustment_approval_phase7.py` y `test_pos_notifier_dedupe.py`.
- `test_wa008…test_no_production_code_reads_plaintext_channel_tokens` tarda unos 311 s
  en Windows.
