# Lote 26 — WhatsApp (rama `fix/lote-26`)

Base: `sdlc/sdlc-sync-006` @ `e70ae22a`. Corrección directa de intents aprobados
(sin spec/plan). Fecha: 2026-12-07.

## Estado por ítem

- SDLC-WA-048 · LISTO · `607ca793`
- SDLC-WA-010 · LISTO · `e3e284d2` (migración 490)
- SDLC-WA-011 · LISTO · `a8261610` + `197314e1`; ajustes 2026-12-08: `fa44089d`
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

## Ajustes por decisiones del 2026-12-08

Decisiones del responsable sobre SDLC-WA-011 (responden las dos preguntas de arriba
sobre `wa_event_log` y `whatsapp_webhook_deliveries`):

1. El texto de los mensajes se conserva 90 días por omisión, configurable (inválido o
   ausente → 90).
2. `wa_event_log` y `whatsapp_webhook_deliveries` se purgan por retención de 90 días
   (configurable, mismo criterio), sin borrar todo y sin eliminar las tablas
   (eso es SDLC-WA-021).

### Cambios

- `MessageRetentionPolicy` (`whatsapp_service/domain/whatsapp/value_objects/message_retention_policy.py`):
  tres valores por omisión separados:
  - `message_days` = 90 (`message_log`, `ai_intent_log`);
  - `log_days` = 90 (`wa_event_log`, `whatsapp_webhook_deliveries`), campo nuevo;
  - `media_days` = 7, sin cambio. Antes compartía la constante `DEFAULT_RETENTION_DAYS`
    con los mensajes: subirla a 90 habría cambiado también la media, así que se separó
    en `DEFAULT_MEDIA_RETENTION_DAYS`. La media todavía no se guarda (WA-027).
- `MessageRetentionService` (`whatsapp_service/application/message_retention_service.py`):
  - purga las cuatro tablas, cada una sólo lo anterior a su corte;
  - por lotes de 500 filas por transacción, hasta que no queda nada vencido; repetir
    la purga borra 0 (idempotente);
  - el corte se compara con `julianday()`, porque las tablas mezclan tres formatos:
    `datetime('now')` UTC, ISO con zona (`received_at` del registro de entregas) e ISO
    sin zona en hora local (`WAEventEmitter`). Comparar texto contra texto daba cortes
    erróneos entre formatos. La hora local sin zona se toma como UTC: con 90 días el
    desfase de unas horas no importa. Una fecha nula o ilegible no se borra;
  - el evento `WA_MESSAGE_RETENTION_PURGED` lleva los cuatro conteos, `cutoff`,
    `log_cutoff`, `message_days`, `media_days` y `log_days`. Se escribe después de purgar
    `wa_event_log`, así que no se borra a sí mismo.
- `config/settings.py`, `get_message_retention_policy()`: lee cada valor en cada
  llamada, primero de la instancia WHATSAPP y luego del entorno.
- `backend/infrastructure/integrations/whatsapp_credential_resolver.py`: `CONFIG_KEYS`
  agrega `message_retention_days`, `media_retention_days` y `log_retention_days` a los
  valores no secretos que se leen de `config_json`.

### Dónde se configura

Ya existe un lugar persistente administrado por el ERP, así que no se construyó
ninguna pantalla:

- **Configuración → Integraciones → instancia WHATSAPP → Editar**, campo
  «Configuración» (pares `clave=valor` separados por comas). Se guarda en
  `integration_instances.config_json`, por medio de `UpdateIntegrationInstanceUseCase`.
- Respaldo: variables de entorno del servicio (`whatsapp.env` instalado o `.env`).

| Qué | Clave en la instancia | Variable de entorno | Por omisión |
|---|---|---|---|
| Texto de mensajes | `message_retention_days` | `WA_MESSAGE_RETENTION_DAYS` | 90 |
| Bitácoras del canal | `log_retention_days` | `WA_LOG_RETENTION_DAYS` | 90 |
| Media | `media_retention_days` | `WA_MEDIA_RETENTION_DAYS` | 7 |

Precedencia:

- La instancia manda sobre el entorno.
- Si la instancia no trae la clave, o está inactiva, se usa el entorno.
- Un valor que no es entero positivo cae al valor por omisión y deja un aviso en el
  log que nombra la clave.
- Si la base del ERP no se puede leer, la purga de ese ciclo falla y se registra
  (`ChannelWorkers`). No purga con un valor supuesto.

### Commits

- `fa44089d` fix(whatsapp): retención de 90 días para mensajes y bitácoras del canal,
  configurable desde Integraciones [SDLC-WA-011]

### Pruebas

- `whatsapp_service/tests/test_wa011_retention_90_days.py` (nueva, 16 casos):
  - valores por omisión: 90 / 90 / 7;
  - días del entorno respetados;
  - inválido o en blanco → 90, con 6 valores: `cero`, `0`, `-5`, `1.5`, blanco y
    `90 días`;
  - instancia WHATSAPP real en una base temporal, creada y editada con los casos de
    uso de Integraciones: manda sobre el entorno; sin la clave cae al entorno y luego
    a 90; un valor inválido → 90 con aviso;
  - purga, cada tabla sólo lo vencido: `message_log` y `ai_intent_log` (89 días se
    quedan, 91 se van); `wa_event_log` en los tres formatos de fecha, con la fecha
    nula conservada; `whatsapp_webhook_deliveries` con las tablas intactas;
    `log_days` configurado respetado;
  - lotes de 2 filas: 7 y 7 borradas, la segunda corrida borra 0, y el evento trae los
    conteos y los cortes.
  - Sobre la base `932e2f92` los 16 fallan (16 failed); con el cambio, 16 passed.
- `test_wa011_retention_and_redaction.py`:
  - se retiró la prueba de 7 días por omisión, que contradice la decisión;
  - la prueba de purga ahora espera los cuatro conteos;
  - archivo junto con el nuevo: 24 passed.
- `whatsapp_service/tests` completo (con `PYTHONPATH` en las rutas `C:/…` del worktree):
  - base `932e2f92`: **1062 passed**, 0 failed (419.63 s);
  - con el cambio: **1077 passed**, 0 failed (230.61 s). La diferencia es +16 nuevas
    y −1 retirada.
- Integración ERP del canal: `test_wa003`, `wa029`, `wa034`, `wa035`, `wa038`,
  `whatsapp_startup_regression` y `migration_411`: **32 passed**.
- `tests/architecture`: `test_whatsapp_runtime_imports`, `test_no_raw_sqlite_connect`,
  `test_no_legacy_imports`, `test_derived_operation_ids_are_uuids`,
  `test_configuracion_scope` y `test_no_monetary_real_schema`, más
  `tests/integration/configuracion/test_whatsapp_credentials_regression.py` y
  `tests/integration/integrations/`: **58 passed, 1 xpassed, 3 failed**. Las 3 fallas
  son de `test_mercadopago_credential_resolver.py::TestMercadoPagoServiceGetTokenCutover`
  (`ModuleNotFoundError: No module named 'services'`). En la base `932e2f92` fallan
  igual (3 failed, 4 passed): son preexistentes y ajenas al cambio.
- `python -m compileall -q .` (desde `pos_spj_v13.4/`): exit 0.
- `tests/architecture` completo no se volvió a correr. El cambio no toca nada fuera de
  `whatsapp_service/` y del resolver de credenciales de WhatsApp.

### Migraciones

Ninguna: no cambió el esquema. Las migraciones 491 y 492 siguen libres; la última
registrada en `engine.py` es la 490.

### Notas para el responsable

- Al purgar `whatsapp_webhook_deliveries`, un cuerpo de webhook de hace más de 90 días
  ya no se reconoce como repetición. Si alguien lo reenvía, se procesa otra vez, salvo
  que lo frene el dedupe por `message_id`, que también vence a los 90 días con
  `message_log`. Meta reintenta durante días, no meses, así que el riesgo es un reenvío
  malicioso de un cuerpo firmado y muy viejo.
- Supuesto: las bitácoras usan su propio valor (`log_retention_days`), con el mismo
  criterio (90 por omisión, inválido → 90), y no el mismo número que los mensajes.
  Las dos opciones dan 90 hoy. ¿Debe ser un solo valor para todo?

## Ajustes por decisiones del 2026-12-09

Decisión del responsable sobre SDLC-WA-011 (responde la última pregunta de arriba):

- Se mantienen **dos valores separados**: `message_retention_days` (mensajes) y
  `log_retention_days` (bitácoras), 90 días ambos. No hay cambio de código en la
  retención.
- **Condición:** las bitácoras no guardan el contenido de los mensajes. Sólo guardan
  identificadores, estados, tipos de evento y errores.

### Auditoría de lo que se escribe en las bitácoras

Las bitácoras que se purgan con `log_retention_days` son dos
(`whatsapp_service/application/message_retention_service.py:71-73`). Las rutas son
relativas a `whatsapp_service/` salvo que se indique otra cosa. Las líneas de la auditoría
son las de `e49e187e`, antes del cambio.

**`whatsapp_webhook_deliveries`: cumplía.**

- Su único escritor es `WebhookDeliveryLedger.claim`
  (`whatsapp_service/infrastructure/webhooks/delivery_ledger.py:66-78`).
- Guarda `id`, `provider`, `payload_sha256` (SHA-256 del cuerpo, nunca el cuerpo),
  `provider_event_id` (los `id` de mensajes y estados de Meta, `meta_event_id`, :47-59)
  y `received_at`.
- El esquema no tiene columna para el cuerpo (`pos_spj_v13.4/migrations/whatsapp_runtime.py:30-33`).

**`wa_event_log`: NO cumplía.**

El esquema guarda un `data_json` libre (`whatsapp_runtime.py:73-75`). Lo escriben cuatro
lugares; ninguno guardaba el texto de un mensaje del cliente, pero tres guardaban datos
personales:

| Escritor | Evento | Qué guardaba de más |
|---|---|---|
| `WAEventEmitter.emit` (`erp/events.py:79-95`), payload del que llama: | | |
| — `flows/registro_flow.py:163-168` | `WA_CLIENTE_REGISTRADO` | `nombre` y `telefono` completo |
| — `flows/delivery_flow.py:39-43` | `WA_DELIVERY_CREADO` | `direccion` y `telefono` completo |
| — `webhook/mercadopago.py:264-277` | `PAYMENT_RECEIVED`, `WA_ANTICIPO_PAGADO` | `telefono` completo |
| — `erp/business_orchestrator.py:263-268`, `298-301`, `344-349` | `STAFF_NOTIFICATION` | `phones` (teléfonos del personal, completos) y `mensaje` (texto armado con folio e importe) |
| — `erp/business_orchestrator.py:334-340` | `PURCHASE_ORDER_CREATED` | `nombre` del producto (no es dato personal) |
| `POSNotifier._insert_wa_event` (`erp/pos_notifier.py:166-193`), payloads de :62-83 y :123-145 | `WHATSAPP_ORDER_CREATED`, `WA_PEDIDO_CREADO`, `SALE_CREATED`, `BRANCH_NOTIFICATION_CREATED`, `WHATSAPP_SCHEDULED_ORDER_CREATED` | `cliente` y `customer_name` (nombre), `direccion`, `items` con el nombre de cada producto; cada pedido se escribía 4 veces |
| `AdjustmentApprovalService` (`erp/adjustment_approval.py:164-173`) | `DELIVERY_TOTAL_UPDATED` | `cliente_tel` completo, copiado de `delivery_orders` |
| `delivery_router.py:230-236` | `DELIVERY_STATUS_SYNC` | nada: `venta_id`, `whatsapp_order_id`, `status`, `estado_venta` |

Los demás `emit` sólo llevaban ids, folios, importes, estados y motivos: cotizaciones
(`business_orchestrator.py:89-107`, `cotizacion_flow.py:156-160`, `191-195`, `230-241`),
ventas y anticipos (`business_orchestrator.py:128-151`, `171-181`, `210-258`, `286-293`),
pronóstico (`:313-318`) y la purga (`message_retention_service.py:76-80`).

No hay ningún lector de `data_json` en producción. Todas las lecturas de
`wa_event_log` están en `whatsapp_service/tests/`, y en `pos_spj_v13.4/` sólo aparecen el
esquema y `personal_data_erasure.py:44`, que la lista como pendiente. Quitar llaves de
la bitácora no rompe a ningún consumidor.

### Cambios (líneas en `d0f23393`)

- `redact_event_payload` (`whatsapp_service/infrastructure/security/redaction.py:59-113`) es
  el único filtro del `data_json`:
  - Omite las llaves de contenido o de datos personales. Son nombres (del cliente y del
    producto, porque el id ya identifica), direcciones, textos libres (`mensaje`, `notas`,
    `text`, `body`…), correos y RFC.
  - Enmascara los teléfonos (llaves `*phone*`, `*telefono*`, `*_tel`) con `redact_phone`:
    `***` más los últimos 4 dígitos, también dentro de listas (`phones`). No se usa un
    hash: el sha256 sin sal se revierte enumerando números (ver `ai/audit_log.py:13-17`).
  - Aplica lo mismo a diccionarios y listas anidados (`items` conserva `producto_id` y
    `cantidad`).
  - No muta el payload que recibe.
- Lo aplican:
  - `WAEventEmitter.emit`, en `erp/events.py:90`;
  - `POSNotifier._insert_wa_event`, en `erp/pos_notifier.py:193`. La bandeja del cajero
    (`notification_inbox`) sigue recibiendo el payload completo, porque es operativa y no
    una bitácora.
- `AdjustmentApprovalService` escribe `cliente_tel` enmascarado con `redact_phone`
  (`erp/adjustment_approval.py:164-178`).
- `tests/test_mercadopago_webhook_matching.py:175-177` esperaba el teléfono completo en
  `PAYMENT_RECEIVED`. Ahora espera el enmascarado. El aviso al cliente sigue usando el
  número real (`:171`).

### Filas existentes: basta la purga de 90 días, sin migración

- **Sin verificar:** no se pudo medir cuántas filas de la base real traen estos datos.
  La consulta de sólo lectura sobre `data/spj_pos_database.db` fue denegada por el modo
  automático y la copia del `.db` la bloquea el hook `guard.py`.
- Lo que se sabe por el código: ningún escritor guardó texto de mensajes del cliente. Lo
  que puede haber son nombres, teléfonos completos, direcciones y nombres de productos.
  Esos mismos datos viven también en las tablas operativas (`clientes`,
  `delivery_orders`, `notification_inbox`).
- Decisión: **no se agrega migración.**
  - La primera purga al arrancar borra todo lo anterior a 90 días.
  - Lo que queda desaparece a más tardar 90 días después del despliegue.
  - Una limpieza inmediata obligaría a una migración de datos del ERP (491) que reescriba
    `data_json` con una copia del filtro del microservicio: duplica lógica entre procesos
    y no es imprescindible.
  - Si el responsable quiere la limpieza inmediata, es una migración aditiva de datos
    (sin cambio de esquema) que se prueba en una base temporal.

### Commits

- `d0f23393` fix(whatsapp): las bitácoras del canal sólo guardan ids, estados y teléfono enmascarado [SDLC-WA-011]

### Pruebas

- `whatsapp_service/tests/test_wa011_logs_without_content.py` (nueva, 15 casos):
  - el filtro: conserva ids, folios, importes, estado y error; omite nombre, cliente,
    dirección, mensaje y notas; enmascara `telefono`, `cliente_tel` y `phones`; `items`
    queda con `producto_id` y `cantidad`; no muta el original;
  - textos centinela (nombre, dirección, texto libre, nombre de producto, teléfono
    completo) por cada escritor de producción, revisando que no aparezcan en **ninguna
    columna de ninguna fila** de `wa_event_log`: `WAEventEmitter` con los payloads de
    registro, Mercado Pago y orden de compra; `DeliveryBridge.crear_entrega`;
    `BusinessOrchestrator.procesar_pedido_wa` (incluye `STAFF_NOTIFICATION`);
    `POSNotifier` (pedido nuevo y programado, y la bandeja conserva el nombre);
    `AdjustmentApprovalService`; el evento de la purga;
  - `whatsapp_webhook_deliveries` con un cuerpo de Meta que trae nombre, teléfono y
    texto: sólo quedan el hash y `wamid`;
  - guardia: los únicos `INSERT INTO wa_event_log` / `whatsapp_webhook_deliveries` de
    producción son los cuatro y el uno revisados, y los dos escritores de payload llaman
    a `redact_event_payload`.
  - Sobre `e49e187e` (código sin el cambio, aplicando el diff al revés en el worktree y
    reponiéndolo después): **11 failed, 4 passed**. Pasan la purga, el registro de
    entregas y las dos guardias de escritores, que ya cumplían. Con el cambio:
    **15 passed**.
- `whatsapp_service/tests` completo (`PYTHONPATH` en las rutas `C:/…` del worktree):
  - primera corrida: 2 failed, 1090 passed. Las 2 fallas eran
    `test_mercadopago_webhook_matching.py::test_approved_payment_confirms_the_referenced_sale`
    (×2), que esperaba el teléfono completo en la bitácora; se corrigió la expectativa;
  - sobre `d0f23393`: **1092 passed** in 106.05s (1077 de antes + 15 nuevas).
- Integración ERP del canal: `test_wa003`, `wa029`, `wa034`, `wa035`, `wa038`,
  `whatsapp_startup_regression`, `migration_411` y
  `migrations/test_490_whatsapp_webhook_delivery_ledger.py`: **35 passed** in 600.65s.
- `tests/architecture/test_whatsapp_runtime_imports.py` y `test_no_raw_sqlite_connect.py`:
  2 passed, 1 xpassed.

### Migraciones

Ninguna. Las migraciones 491 y 492 siguen libres.

### Preguntas para el responsable

- `whatsapp_webhook_rejections` (`delivery_ledger.py:86-100`) es otra bitácora técnica
  del canal, con IP (`client_host`), hash y motivo. **No** se purga con
  `log_retention_days` (`message_retention_service.py:68-74`) y crece sin límite. ¿Se
  agrega a la purga de 90 días?
- `notification_inbox` recibe el nombre, la dirección y los productos del pedido
  (`pos_notifier.py:92-106`). Es operativa y no entra en esta condición. ¿Necesita su
  propia retención?
- ¿Se quiere la limpieza inmediata de las filas viejas de `wa_event_log` (migración 491)
  o basta la purga de 90 días?
