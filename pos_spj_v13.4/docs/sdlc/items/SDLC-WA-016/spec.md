# SDLC-WA-016 — Especificación

- **Intent:** `items/SDLC-WA-016/intent.md` (aprobado el 2026-11-05, Alfred)
- **Nivel:** T1
- **Estado:** aprobado (2026-12-01, Alfred) — decisiones D1 a), D2 b), D3 b), D4 a)
- **Código de referencia:** la rama `fix/lote-21` (punta `f96e1860`), que ya incluye SDLC-WA-007 (el motor del ERP crea el esquema del canal) y la parte hecha de este ítem (`bc9e9e62`: ningún módulo del canal toca `sys.path` en ejecución salvo el lanzador). Las rutas y líneas de abajo son de esa rama. El Build parte de la rama base **después** de integrar `fix/integracion-ronda-3`.

## Comportamiento esperado

Lo que ve quien opera el canal no cambia: mismas rutas, mismas respuestas, mismos códigos de error, misma verificación de firma, mismo gate de secretos en producción. Cambia cómo se arma el servicio por dentro.

1. **Un solo punto de entrada.** `whatsapp_service/main.py` sólo configura el logging y hace `app = create_app()`. Se conserva el nombre `main:app`, que usan `uvicorn` y `service_host.py:67`.
2. **La fábrica arma todo.** `WhatsAppApplicationFactory.create()` registra el lifespan, los routers y `/health` y `/`. Al arrancar, en este orden:
   1. Gate de secretos de producción (hoy `main.py:33-79`). Si falla, aborta **antes** de abrir la base.
   2. Log del estado de la firma de webhooks (`main.py:82-104`).
   3. Abre el `ERPBridge` y valida el esquema del canal con `validate_channel_schema`. Sin esquema, el arranque falla y no crea nada (WA-007).
   4. Construye el `WhatsAppCompositionRoot` y lo valida.
   5. Construye el runtime del canal: almacén de conversación, parser, registro de números, horarios, handoff, routers de mensajes y de números, emisor de eventos y workers.
   6. Arranca los workers.
   7. Al apagar: detiene los workers y luego cierra la conexión y el almacén. Si algún paso del arranque falla, cierra lo que ya abrió.
3. **Sin estado mutable de módulo.** Las piezas que hoy se inyectan por `global` (`webhook/whatsapp.py:21-31`, `webhook/mercadopago.py:31-40`, `messaging/sender.py:47-53`) llegan a las rutas por dependencia de FastAPI, leídas de `request.app.state`. Dos apps creadas en el mismo proceso, por ejemplo en pruebas, no comparten nada.
4. **Sin localizador de servicios.** Los servicios del root reciben sus dependencias explícitas en el constructor, no el root completo. Hoy 14 servicios reciben `self` en `composition_root.py:217-245`. El registro queda sólo como índice de lectura para salud y diagnóstico.
5. **Una sola conexión.** `delivery_router.py:43-44`, que hoy abre su propia conexión a `ERP_DB_PATH` en cada solicitud, usa la del runtime.
6. **Sin `sys.path` en ejecución** (ya hecho en `bc9e9e62`; la guardia se conserva) y **sin DDL al arrancar**. `WAEventEmitter.ensure_tables` ya sólo hace `SELECT ... LIMIT 0` y se renombra a `validate_tables`.
7. **Rutas que siguen montadas.** Las rutas legacy y v2 se conservan tal cual:
   - `/api/notify/*` es lo que llama el ERP hoy (`backend/infrastructure/integrations/whatsapp_client.py:198-202`).
   - `/api/notify/v2` se conserva.
   - El webhook legacy de Meta (`webhook/whatsapp.py`, flujos) se conserva, porque su corte es SDLC-WA-019.

   La fábrica las registra **explícitamente** en una lista de routers con su motivo (D1).

**Casos borde**
- **Producción sin secretos:** el arranque aborta y no se abre la base.
- **Base sin el esquema del canal:** el arranque falla con mensaje claro, no se crean tablas y el `ExitStack` cierra el bridge.
- **Fallo a mitad del arranque**, por ejemplo al validar el root: se cierran el bridge y el almacén, y los workers no quedan vivos.
- **Más de un worker de uvicorn:** cada proceso arma su propio runtime y no hay estado de módulo que se pise. `service_host.py` sigue con `workers=1`.
- **Solicitud antes de que termine el arranque** (o app creada sin lifespan en una prueba): la dependencia devuelve 503 con `{"status": "UNKNOWN"}`. Hoy `/health` ya hace esto, y las demás rutas tendrían un `None` global.
- **Concurrencia:** la conexión SQLite compartida (`check_same_thread=False`) sigue igual que hoy, sin cambiar el modelo de hilos.
- **ERP sin esquema legacy:** los clientes ERP siguen degradando a `UnavailableErpClient`, como en `composition_root.py:295-308`.

## Diseño

- **Contexto:** sólo el microservicio `whatsapp_service/` (capas `bootstrap/`, `webhook/`, `router/`, `messaging/`, `application/`, `infrastructure/`). No toca el ERP salvo las pruebas que hoy importan `whatsapp_service.main`.
- **Se reutiliza, no se crea de nuevo:**
  - `bootstrap/application_factory.py`, que pasa a ser el entrypoint (hoy dice «todavía NO es el entrypoint», líneas 7-17).
  - `bootstrap/lifecycle.py`, que pasa a orquestar el arranque.
  - `bootstrap/composition_root.py` y `dependency_graph_validator.py`.
  - `bootstrap/channel_workers.py` y `bootstrap/health_checks.py`.
  - `migrations/whatsapp_runtime.validate_channel_schema`.
- **Nuevos, mínimos:**
  - `bootstrap/startup_gates.py`: mueve aquí `_assert_production_secrets_configured` y `_log_webhook_security_status` desde `main.py`. Así se rompe el ciclo `lifecycle.py:25 → main`.
  - `bootstrap/channel_runtime.py`: `@dataclass(frozen=True) ChannelRuntime` con `erp`, `composition_root`, `store`, `events`, `number_registry`, `message_router`, `number_router`, `sender` y `workers`, más `build_channel_runtime(erp, settings) -> ChannelRuntime`. Contiene lo que hoy está en `main.py:143-203`, sin cambiar el orden.
  - `webhook/dependencies.py`: `get_runtime(request) -> ChannelRuntime`, que responde 503 si no hay runtime, y accesos tipados (`get_message_router`, `get_erp`, `get_events`, `get_store`).
  - `bootstrap/webhook_authenticator.py`: `WebhookAuthenticator(app_secret_provider)` con el chequeo de firma que hoy está inline en `webhook/whatsapp.py`. Misma función `verify_signature`, mismos 401/503. Lo registra el root, como pide §8.

**Contratos**

| Pieza | Antes | Después |
|---|---|---|
| `main.py` | ~270 líneas, arma todo | logging + `app = create_app()` |
| `WhatsAppApplicationFactory(db_path)` | app de salud aparte | `WhatsAppApplicationFactory(settings=None).create() -> FastAPI` con todas las rutas; `create_app()` = atajo con la configuración del entorno |
| `init_webhook(...)` / `init_mp_webhook(...)` | escriben `global` | se eliminan; los handlers declaran `runtime: ChannelRuntime = Depends(get_runtime)` |
| `messaging/sender.set_number_registry` | `global _number_registry` | se elimina; ver D2 |
| Servicios del root (14) | `Service(root)` y `root.registry.get(...)` | `Service(repo_a, repo_b, client_c, ...)` con argumentos por nombre |
| `ChannelWorkers(root)` | localizador | `ChannelWorkers(dispatcher=..., inbox_worker=..., interval_seconds=..., batch_size=...)` |
| `delivery_router` | `sqlite3.connect(ERP_DB_PATH)` por solicitud | `Depends(get_runtime).erp.db` |
| `WAEventEmitter.ensure_tables()` | nombre engañoso | `validate_tables()` (sólo `SELECT`) |

```mermaid
flowchart LR
  uvicorn["uvicorn main:app / service_host"] --> main["main.py: create_app()"]
  main --> factory["WhatsAppApplicationFactory.create()"]
  factory --> lifespan["lifespan: gates → bridge → validate schema → root → runtime → workers"]
  lifespan --> state["app.state.runtime"]
  routes["webhook / mercadopago / notify / delivery / diagnostics"] -- "Depends(get_runtime)" --> state
```

## Datos y migraciones
No hay cambios de esquema ni migraciones. El arranque sigue sin DDL: sólo valida lo que creó el motor del ERP (442). La reversa es revertir el commit.

## Seguridad y auditoría
- **No cambia:** la verificación de firma de Meta y de Mercado Pago, `require_service_auth` en las rutas internas, el gate de secretos en producción ni la redacción de logs.
- **Al extraer `WebhookAuthenticator`:** las pruebas de contrato de firma (`test_webhook_signature_contract.py`, `test_webhook_production_fail_closed.py`) deben seguir pasando sin cambiar sus afirmaciones, sólo cómo arman la app.
- **Sin permisos nuevos.**

## Regresión antes del cambio
Antes de tocar código se fija el comportamiento actual con pruebas sobre la app real, que deben pasar igual antes y después:
- Rutas montadas, método y prefijo de `app.routes` (lista exacta).
- Respuestas de `/health` y `/` con y sin root.
- Arranque con base migrada y con base sin esquema.
- Gate de producción.
- Firma válida e inválida del webhook de Meta y de Mercado Pago.
- 503 sin `WA_APP_SECRET`.

Las 9 pruebas que hoy dependen de los globals se adaptan a la fábrica sin cambiar lo que afirman:
- `whatsapp_service/tests/test_main_production_gate.py`, `test_wa006_workers_and_webhook_retry.py`, `test_wa008_channel_secrets_from_store.py`, `test_wa013_canonical_channel_numbers.py`, `test_webhook_production_fail_closed.py` y `test_webhook_signature_contract.py`.
- `pos_spj_v13.4/tests/architecture/test_whatsapp_runtime_imports.py`, `tests/integration/test_whatsapp_startup_regression.py` y `tests/test_wa_phase9_regression.py`.

## Criterios de aceptación
1. `whatsapp_service/main.py` no contiene construcción de servicios: una prueba de AST verifica que sólo importa la fábrica y el logging y define `app` con `create_app()`. Tiene a lo más 40 líneas.
2. El conjunto de rutas (método + ruta) de `create_app()` es idéntico al fijado antes del cambio.
3. Ningún módulo de `whatsapp_service/` (salvo `service_host.py` y `tests/`) contiene `global` ni asigna estado mutable de módulo para inyectar dependencias. Es una guardia de AST que falla con un archivo sembrado.
4. Ningún servicio de `application/` ni `infrastructure/` recibe el `WhatsAppCompositionRoot` ni llama a `registry.get` (guardia de AST). El registro sólo lo leen `health_checks.py`, `dependency_graph_validator.py` y `diagnostics`.
5. Dos apps creadas en el mismo proceso con bases distintas procesan un mensaje entrante cada una, y cada mensaje queda sólo en su base.
6. Con una base sin el esquema del canal, el arranque falla, no crea ninguna tabla (`sqlite_master` sin cambios) y el bridge queda cerrado.
7. En producción sin secretos, el arranque falla antes de abrir la base: una prueba verifica que no se llamó a `ERPBridge`.
8. Al apagar, los workers se detienen antes de cerrar la conexión: sin `ProgrammingError` en el log. Un fallo inyectado a mitad del arranque cierra lo abierto.
9. `delivery_router` responde con los datos de la conexión del runtime y no abre conexiones nuevas (se espía `sqlite3.connect`).
10. Una solicitud a una ruta del canal sin runtime responde 503 y no `AttributeError` ni 500.
11. Las pruebas de firma de Meta y Mercado Pago y del gate de producción pasan sin cambiar sus afirmaciones.
12. `spj_whatsapp.exe run` (`service_host.py`) sigue arrancando con `whatsapp_service.main:app`, y la prueba del lanzador sigue en verde.
13. `whatsapp_service/tests` queda igual o mejor que la línea base (903 passed / 13 failed); `tests/architecture` en verde.

## Riesgos y alternativas descartadas
- **Riesgo:** el cambio de constructores en 14 servicios toca muchas pruebas que los arman con un root. Se mitiga con un helper de prueba `build_test_root(conn)` que arma los servicios con sus dependencias, en vez de reescribir cada prueba a mano.
- **Riesgo:** los flujos legacy (`flows/*`, `messaging/interactive.py`) llaman a funciones de módulo de `sender` (`send_text`, `send_buttons`…) en 8 archivos, así que quitar el registro global de números les afecta (D2).
- **Descartado:** contenedor de inyección de terceros. Sumaría una dependencia y el patrón actual de fábrica + dataclass alcanza.
- **Descartado:** apagar las rutas legacy en este ítem. El ERP llama hoy a `/api/notify/*`, y el webhook legacy es el vivo hasta SDLC-WA-019.

## Decisiones que requieren aprobación

**D1. Rutas legacy en la fábrica.**
- a) Montarlas en la fábrica con un comentario que las ate a su ítem de retiro (`/api/notify/*` y webhook legacy → SDLC-WA-019).
- b) Separarlas en un `legacy_routers()` aparte que se pueda apagar con un flag.
- **Recomiendo a):** el corte ya tiene su ítem y un flag sería código muerto hasta entonces.

**D2. Registro de números del `sender`, que usan los flujos legacy.**
- a) Clase `WhatsAppSender(number_registry, secret_store, consent)` que viaja en el runtime y en la conversación hasta los flujos. Hay que cambiar 8 archivos de flujos.
- b) `ContextVar` fijada por la dependencia de cada solicitud y por los workers. Es el mismo patrón que ya usa `replying_from` en `sender.py:48`, no es estado mutable de módulo y los flujos no cambian.
- c) Dejar el global hasta SDLC-WA-019.
- **Recomiendo b):** cumple «sin globals» sin reescribir flujos que se retirarán con el corte del webhook.

**D3. Repositorios de plantillas y de agentes**, que el intent menciona como faltantes en el root.
- a) Construirlos aquí.
- b) Dejarlos fuera: hoy no hay modelo de datos ni pantalla para ninguno de los dos (`messaging/templates.py::TEMPLATES` es un diccionario; el handoff asigna por teléfono del personal), así que construirlos es funcionalidad nueva, no arranque.
- **Recomiendo b)** y crear dos intents. Sí se construye el `WebhookAuthenticator`, porque es una extracción de código que ya existe.

**D4. `config/settings.py`**, que lee el entorno y crea el `SecretStore` al importarse (línea 63).
- a) Dejarlo como configuración de proceso de sólo lectura, con una excepción documentada en la guardia del criterio 3.
- b) Convertirlo en `Settings.from_environment()` que construye la fábrica y que se inyecta en todo. Toca los getters `get_app_secret`, `get_meta_access_token`… y sus usos.
- **Recomiendo a):** no es estado que se inyecte ni que cambie durante la ejecución. Moverlo es otro ítem si se quiere.
