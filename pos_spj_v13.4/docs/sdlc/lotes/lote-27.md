# Lote 27 — Activos (rama `fix/lote-27`)

Base: `sdlc/sdlc-sync-006` @ `e70ae22a` (más `f061b3b4`, aprobación del intent de
SDLC-ASSET-011 por el responsable). Corrección directa de intents aprobados.
Fecha: 2026-12-08.

## Estado por ítem

| Ítem | Estado | Commit |
|---|---|---|
| SDLC-ASSET-011 | **LISTO** | `f5b8d1ed` |
| SDLC-ASSET-014 | **LISTO** | `2e1dd00f` |
| SDLC-ASSET-015 | **LISTO** | `b074aec7` |
| SDLC-ASSET-016 | **LISTO** | `7e1a7310` |
| SDLC-ASSET-017 | **LISTO** | `ddb57ebf` |
| SDLC-ASSET-018 | **LISTO** | `82c43b39` |
| SDLC-ASSET-019 | **BLOQUEADO** | — (pregunta abajo) |

Migraciones usadas: 495, 496, 497, 498 y 499 (rango asignado 495–504; quedan libres
500–504). Todas registradas en `backend/infrastructure/db/migrations/engine.py` y en
`migrations/MIGRATION_LOG.md`, probadas sólo sobre bases temporales en memoria con la
cadena completa (m000 + motor); **no** sobre una copia de la base real.

Para todas las pruebas nuevas, la corrida «roja» sobre el commit anterior falla al
importar: los módulos, tablas y casos de uso que ejercitan no existían.

## SDLC-ASSET-011 — casos de uso del registro, auditoría y outbox

- Seguía vigente: ningún caso de uso; `AssetAuthorizationPolicy` sin llamadores y con un
  docstring que decía «siempre auditado»; sobre de evento con `timestamp` y sin
  `entity_id`; segundo catálogo (`EventName.ASSET_CREATED`, `MAINTENANCE_SCHEDULED`,
  `MAINTENANCE_COMPLETED`) sin productor ni consumidor.
- Hecho:
  - Migración 495: `asset_audit_log` (campos de §86), `asset_outbox`
    (PENDING/DISPATCHED/FAILED/DEAD_LETTER, 10 intentos), `asset_processed_operations`
    y `asset_processed_events`.
  - `AssetUseCaseBase._run`: `require()` → UoW → replay por `operation_id` → alcance
    (fallo cerrado sin resolvedor) → auditoría + outbox en la misma transacción →
    registro de la operación → commit → drenado del outbox.
  - Casos de uso Create, Update, Commission, Suspend (exige motivo), Reactivate y
    ChangeCondition. Campos sensibles exigen además `ACTIVOS.editar.sensible`; el
    responsable sólo cambia por custodia.
  - Sobre canónico (`event_id`, `operation_id`, `entity_id`, `occurred_at`) validado
    contra el catálogo único `AssetEvents`; se quitaron los tres nombres muertos de
    `EventName`.
  - Drenado al arranque (`event_wiring`) y periódico (servicio `assets.outbox`).
- Prueba: `tests/integration/test_assets_registry_use_cases.py` (12).

## SDLC-ASSET-014 — custodia y préstamos

- Seguía vigente: entidades sin tablas ni casos de uso; nada consultaba RRHH.
- Hecho:
  - Migración 496: `asset_assignments` y `asset_loans` con historial (devolver cierra la
    fila) e índices únicos parciales: una sola custodia y un solo préstamo activos por
    activo (restricción en BD, §88).
  - Casos de uso asignar, devolver, prestar y devolver préstamo; empleado validado en
    RRHH (`HrEmployeeLookup` sobre `EmployeeQueryService`, sin duplicar el padrón).
  - Pantallas `assets.custody` y `assets.loans` sobre el presentador.
- Pruebas: `tests/integration/test_assets_custody_use_cases.py` (11) y
  `tests/unit/assets/test_assets_custody_page.py` (5).

## SDLC-ASSET-015 — transferencias entre sucursales

- Seguía vigente: la entidad existía sin persistencia ni flujo.
- Hecho:
  - Migración 497: `asset_transfers`; una sola transferencia abierta por activo (índice
    único parcial sobre los estados abiertos).
  - Casos de uso solicitar, aprobar, preparar, enviar, recibir, rechazar y cancelar. El
    activo cambia de sucursal sólo al recibir. Un rechazo en tránsito lo regresa al
    origen.
  - Segregación de funciones en el dominio: quien solicita no aprueba, no recibe ni
    rechaza al recibir.
  - Custodia y préstamo bloqueados mientras haya una transferencia abierta. Un activo
    asignado o prestado no se transfiere.
  - Pantalla `assets.transfers`.
- Pruebas: `tests/integration/test_assets_transfer_use_cases.py` (12) y
  `tests/unit/assets/test_assets_transfers_page.py` (4).

## SDLC-ASSET-016 — planes y órdenes de trabajo

- Seguía vigente: plan y OT sólo como entidades; folio por el llamador; sin ejecución,
  tareas ni recursos; `SupplierLookupPort` sin adaptador.
- Hecho:
  - Migración 498, cinco tablas: `maintenance_plans`, `maintenance_work_orders`,
    `maintenance_work_order_tasks`, `maintenance_work_order_executions` (tramos de
    trabajo) y `maintenance_work_order_resources`.
  - Costos como texto Decimal no negativo (CHECK). Una OT por plan y vencimiento.
  - Folio `OT-<código de sucursal>-000001` desde `document_number_sequences`, espacio de
    nombres `ACTIVOS:OT:`; se reserva en la transacción de la orden.
  - Casos de uso de §66: crear y editar plan, generar OT desde plan, OT correctiva,
    aprobar, asignar (programa si está aprobada), iniciar, pausar o esperar, completar,
    cerrar y cancelar (exige motivo). Más tareas (agregar, hacer u omitir con motivo) y
    recursos.
  - Concurrencia optimista por `version`.
  - La prioridad nunca queda por debajo de la criticidad del activo.
  - Técnico validado en RRHH. Proveedor externo validado en el maestro de Compras
    (`ProcurementSupplierLookup`); debe ser comprable.
  - Capturar un costo exige además `ACTIVOS.mantenimiento.costo.editar`. Sin costo
    capturado, el costo real es la suma de los recursos.
  - `work_orders` conectado a `MaintenanceWorkOrderQueryService`. No se emite
    `MAINTENANCE_COST_CONFIRMED` (eso es SDLC-ASSET-019).
- Prueba: `tests/integration/test_assets_maintenance_use_cases.py` (16).

## SDLC-ASSET-017 — generación automática, medidores y avisos

- Seguía vigente: `list_due` sin implementación; `meter_trigger` era texto libre;
  medidores sólo en dominio; `ASSET_METER_READING_RECORDED` sin productor; la bandeja no
  conocía Activos.
- Hecho:
  - Migración 499: `asset_meters` y `asset_meter_readings` (Decimal en texto; la lectura
    nunca baja).
  - `maintenance_plans` gana `meter_id`, `meter_interval` y `meter_next_due` (ALTER con
    revisión previa de columnas).
  - Casos de uso registrar medidor y capturar lectura.
  - `MaintenanceScheduler` corre como servicio de fondo `assets.maintenance` cada 15 min.
    Genera la OT de cada plan vencido (por calendario o por umbral) con el mismo caso de
    uso de la pantalla y, en la misma transacción, avanza el plan. Es idempotente por la
    clave plan + vencimiento. Los periodos atrasados no se acumulan.
  - Avisos de «próximo» (7 días) y «vencido» (OT sin empezar después de su vencimiento)
    en `notification_inbox`, con `dedupe_key`, para quien tenga
    `ACTIVOS.mantenimiento.orden.asignar` sobre la sucursal del activo.
- Prueba: `tests/integration/test_assets_maintenance_schedule.py` (10). Además,
  `assets.maintenance` se añadió a la prueba de servicios de fondo del shell.

## SDLC-ASSET-018 — tablero, agenda y formulario de OT

- Seguía vigente: Kanban estático «de solo lectura», agenda como lista plana, sin
  formulario.
- Hecho:
  - El tablero tiene tres vistas: Tablero, Tabla y Calendario.
  - Arrastrar una tarjeta a otra columna o usar su menú de acciones llama al caso de uso
    por el presentador. Si el backend rechaza el paso, la tarjeta no se mueve y se
    explica el motivo.
  - Formulario de OT con las secciones de §98 que tienen respaldo: activo, tipo,
    problema, prioridad, tareas, costo estimado (sólo con permiso de costo) y notas.
  - La asignación captura fecha, técnico de RRHH o proveedor de Compras, y si es
    garantía.
  - Al completar se marcan las tareas hechas; las demás se omiten con motivo.
  - Captura de lectura de medidor desde el tablero.
  - La agenda tiene vista de día, semana y mes, con los indicadores de §96 (vencido, hoy,
    próximo, bloqueado, esperando proveedor). Los calcula `AssetMaintenanceQueryService`,
    no la UI.
- Pruebas:
  - `tests/integration/test_assets_maintenance_board_queries.py` (4).
  - `tests/unit/assets/test_assets_maintenance_ui.py` (12), reescrita. Fijaba el
    contrato anterior («solo lectura»), que el intent pide reemplazar; se conservaron las
    pruebas de `presenter.work_orders()`.

## SDLC-ASSET-019 — BLOQUEADO

Pregunta para el responsable: **¿Qué cuenta de gasto (código del catálogo contable) usa
el mantenimiento interno, es decir, mano de obra propia y recursos sin factura de
proveedor, cuando se confirma el costo de una OT completada?**

Lo externo ya está decidido: va como CxP en Compras (decisión del 2026-11-02).

Además, el ítem es T0. Exige un spec aprobado por escrito y una revisión independiente
obligatoria, y no hay `spec.md`. Lo que ya existe para retomarlo:

- `CompleteMaintenanceWorkOrderUseCase` deja el costo real en Decimal.
- `maintenance_work_order_resources` guarda el desglose de mano de obra, herramienta y
  servicio, con empleado o proveedor.
- El outbox y el dispatcher de Activos ya entregan eventos después del commit.

## Allowlists de arquitectura tocadas

Sólo `SCHEMA_CHANGES_OUTSIDE_MIGRATIONS_ALLOWLIST['…/assets_schema.py']`, de 5 a 19. Cada
`CREATE TABLE` nuevo es DDL canónico del contexto, ejecutado sólo por su migración, igual
que la 450. No se relajó ninguna guardia:

| Ítem | Migración | + | Tablas |
|---|---|---|---|
| 011 | 495 | 4 | `asset_audit_log`, `asset_outbox`, `asset_processed_operations`, `asset_processed_events` |
| 014 | 496 | 2 | `asset_assignments`, `asset_loans` |
| 015 | 497 | 1 | `asset_transfers` |
| 016 | 498 | 5 | `maintenance_plans`, `maintenance_work_orders`, `maintenance_work_order_tasks`, `maintenance_work_order_executions`, `maintenance_work_order_resources` |
| 017 | 499 | 2 | `asset_meters`, `asset_meter_readings` |

El `ALTER TABLE` de la 499 vive en el archivo de la migración, no en `assets_schema.py`.

## Supuestos (para revisión del responsable)

1. Campos sensibles del activo (exigen `ACTIVOS.editar.sensible`): los define este lote;
   el documento no los lista.
2. Una transferencia no cambia el estado del activo. Transferir exige que esté
   AVAILABLE u OUT_OF_SERVICE.
3. Alcance por paso de la transferencia:
   - solicitar y aprobar: las dos sucursales;
   - preparar, enviar y cancelar: el origen;
   - recibir y rechazar en tránsito: el destino;
   - rechazar antes del envío: las dos.
4. Al prestar sin `authorized_by`, el autorizador es el mismo usuario.
5. `REQUIRES_CONSUMER` del outbox está vacío. Ningún evento de Activos tiene todavía un
   consumidor obligatorio.
6. Iniciar o completar una OT no cambia el estado del activo (no pasa a IN_MAINTENANCE).
   Cambiarlo chocaría con la custodia. Hay que decidirlo antes de que el KPI «en
   mantenimiento» signifique algo.
7. Completar una OT exige cerrar sus tareas (hechas u omitidas con motivo).
8. Capturar una lectura de medidor usa `ACTIVOS.mantenimiento.orden.iniciar`. Registrar
   un medidor usa `ACTIVOS.mantenimiento.plan.crear`. §75 no trae permiso de medidores, y
   crear uno exigiría sembrarlo en roles.
9. Aviso de «próximo» con 7 días fijos (lo vuelve configurable SDLC-ASSET-031).
   Destinatarios: quien puede asignar OT en la sucursal.
10. El actor del ciclo de fondo es `system:activos.mantenimiento`. Sólo puede crear OT;
    por segregación de funciones nunca aprueba las suyas.

## Pendientes fuera de alcance (no se agregaron al backlog: lo edita el responsable)

- **UI faltante:**
  - pantalla de planes preventivos (`assets.maintenance.plan`); los casos de uso existen;
  - registro de medidores;
  - captura de recursos de la OT.
- **Varias estaciones:** el ciclo de fondo corre en cada estación sobre su base local.
  Si los planes de Activos llegaran a replicarse, dos estaciones generarían la misma OT
  en bases distintas. La clave plan + vencimiento sólo la deduplica dentro de una base.
  Revisar al llevar Activos a la sincronización.

## Pruebas finales

Todas las corridas se hicieron con `QT_QPA_PLATFORM=offscreen` y
`-p no:cacheprovider` sobre `82c43b39`.

| Corrida | Resultado |
|---|---|
| `python -m compileall -q .` | exit 0 |
| `tests/architecture` (completa, en una sola corrida) | **975 passed, 18 xfailed, 1 xpassed** (27:47); exit 0 |
| Suite del módulo: `tests/unit/assets`, `tests/integration/test_assets_*` y la composición del shell | 492 passed |
| Áreas tocadas fuera de Activos: `test_event_names_integrity`, `test_loyalty_events`, `tests/integration/bootstrap`, `tests/integration/shell`, `tests/unit/shell`, `test_stock_minimum_inbox` | 478 passed (5:13) |
| Guardias del design system | 28 passed, 2 xfailed |

Ninguna prueba se colgó.

Revisión de `git diff sdlc/sdlc-sync-006...HEAD`: 65 archivos, +7680 y −174.

- Dinero: no hay `float(` nuevo. Todo el dinero va en Decimal y se guarda como texto
  con CHECK de no negativo.
- Turnos: no se toca Caja ni turnos.
- Permisos: cada caso de uso exige su código `ACTIVOS.*`. El costo exige además el
  permiso de costo, y el ciclo de fondo sólo puede crear OT.
- Datos: las migraciones son idempotentes (`IF NOT EXISTS` y revisión de columnas con
  PRAGMA).

## Fallos preexistentes (no causados por este lote)

Ninguno en las corridas de arriba. La línea base `docs/sdlc/baseline/2026-10-28.md`
registraba 22 fallos en `tests/architecture`; en esta rama la suite completa sale en
verde, así que no queda ningún fallo por atribuir.

No se pudo crear una copia de trabajo de la rama base para correr la comparación (git
no pudo crear el índice en la ruta temporal). Como no hubo fallos, no hizo falta.

## Ajustes por decisiones del 2026-12-08

### Decisión 1 (AJUSTE) — el activo durante la OT

Sustituye el supuesto 6 de arriba. Commit `2be518af` (SDLC-ASSET-016).

- Máquina de estados del dominio (`backend/domain/assets/entities/asset.py`):
  `enter_maintenance()` (línea 199) devuelve el estado previo y pasa a `IN_MAINTENANCE`;
  `leave_maintenance(previo)` (línea 216) regresa. Nadie escribe el estado a mano.
- `MaintenanceWorkOrder.holds_asset_in_maintenance`: la OT retiene al activo desde que se
  inicia hasta que se completa o se cancela. La pausa y las esperas no lo liberan.
- Casos de uso (`backend/application/assets/use_cases/maintenance_use_cases.py`):
  `_hold_asset` (472) en el primer inicio, `_release_asset` (490) al completar (621) y al
  cancelar una OT iniciada (649).
- Auditoría `MAINTENANCE_ENTER` / `MAINTENANCE_EXIT` sobre el activo y evento
  `ASSET_STATUS_CHANGED` (con `previous_status`, `new_status`, `work_order_id`), en la
  misma transacción y `operation_id` del paso de la OT. `wo_snapshot` incluye el estado
  previo guardado.

### Decisión 2 (CONFIRMAR) — transferencias

Sin cambio de código. Commit `b3a95b5d` (SDLC-ASSET-015), sólo prueba.

- `Asset.apply_transfer` (`asset.py:179-193`) cambia sólo sucursal y ubicación
  (`asset.py:192`), nunca el estado. Lo llama sólo `ReceiveTransferredAssetUseCase`
  (`transfer_use_cases.py:170`).
- Nueva prueba `test_status_never_changes_and_location_updates_on_receive`
  (`tests/integration/test_assets_transfer_use_cases.py:104`), con activo disponible y
  fuera de servicio: el estado no cambia en ningún paso; sucursal y ubicación de destino
  se aplican sólo al recibir. Pasó a la primera: la ubicación ya se actualizaba.

### Decisión 3 — sin cambios

Medidores siguen con los permisos de mantenimiento; aviso de «próximo» a 7 días.

### Migración

- **500** `500_assets_work_order_asset_hold`: agrega a `maintenance_work_orders` la
  columna `asset_status_before_maintenance` (TEXT con CHECK sobre `AssetStatus`). ALTER
  con revisión previa de columnas; idempotente; no rellena filas previas.
- Registrada en `engine.py` y documentada en `migrations/MIGRATION_LOG.md`.
- La definición vive en `MAINTENANCE_WORK_ORDER_HOLD_COLUMNS` de `assets_schema.py`. No
  hay `CREATE TABLE` nuevo: la allowlist sigue en 19.
- Probada sólo sobre bases temporales en memoria (cadena completa). Libres: 501–504.

### Supuestos

1. **El activo regresa al COMPLETAR la OT, no al cerrarla.** Completar es cuando termina
   la reparación; cerrar es administrativo. Esperar el cierre dejaría un activo reparado
   como «en mantenimiento». Cerrar una OT completada no cambia nada. *Confirmado por el
   responsable el 2026-12-09.*
2. Dónde se guarda el estado previo: en la OT (`asset_status_before_maintenance`).
3. Varias OT: la segunda que se inicia hereda el estado previo de la que ya retiene al
   activo, que es el previo a la primera. El activo regresa sólo cuando termina la última
   OT que lo retiene. Hay una sola entrada y una sola salida auditadas.
4. Cancelar una OT iniciada restaura. Cancelar una no iniciada no toca el activo.
   Cancelar una ya completada no restaura otra vez.
5. Estados que admiten mantenimiento: AVAILABLE, ASSIGNED, IN_USE y OUT_OF_SERVICE.
   Cada uno regresa a sí mismo: ASSIGNED conserva al custodio y OUT_OF_SERVICE sigue
   suspendido.
6. Estados que rechazan iniciar la OT: LOANED (mensaje «devuelve primero el préstamo»),
   DRAFT, MISSING, DISPOSAL_PENDING y los terminales. El mensaje es «No se puede iniciar
   la orden OT-…: el activo … no puede entrar a mantenimiento en estado …». Nada cambia.
7. Si al terminar el activo ya no está en IN_MAINTENANCE, no se pisa. Queda sólo una
   auditoría `MAINTENANCE_EXIT_SKIPPED`, sin evento.
8. Las OT iniciadas antes de la 500 tienen el estado previo vacío. No retienen al activo,
   no bloquean su regreso y al terminar no tocan nada.
9. Mientras el activo está en mantenimiento no se puede asignar, prestar ni transferir,
   porque esos flujos exigen AVAILABLE. Tampoco se puede devolver su custodia, porque
   `release_custody` exige ASSIGNED.

### Pruebas

Todas las corridas usaron `QT_QPA_PLATFORM=offscreen` y `-p no:cacheprovider`.

| Corrida | Resultado |
|---|---|
| `tests/integration/test_assets_maintenance_asset_status.py` (nueva) | 13 passed |
| La misma sobre el caso de uso anterior (roja) | 8 failed, 5 passed |
| Unitarias nuevas en `test_asset_entity.py` y `test_maintenance_plan_and_work_order.py` (ambos archivos) | 43 passed |
| `-k status_never` de `test_assets_transfer_use_cases.py` | 2 passed |
| Suite del módulo: `tests/unit/assets`, `tests/integration/test_asset_*.py` y `test_assets_*.py`, incluida la composición del shell | **524 passed** (7:44) |
| Guardias: `tests/architecture/test_asset*.py`, `test_assets_*.py`, `test_no_monetary_float`, `test_no_monetary_real_schema`, `test_no_schema_changes_outside_migrations`, `test_standalone_migrations_registered`, `test_uuid_identity_guard`, `test_sql_in_ui_ratchet` y `test_derived_operation_ids_are_uuids` | **63 passed** (9:27) |
| `tests/unit/finance/test_event_names_integrity.py` | 3 passed |

En la corrida roja pasan cinco pruebas que no dependen del cambio: OT sin iniciar, OT
previa a la 500, cancelar sin iniciar, activo suspendido y la migración. Las demás
fallan porque el activo no cambiaba de estado.

No se corrió la suite completa `tests/architecture`. Sin fallos ni preexistentes.

### Preguntas nuevas

Las dos quedaron respondidas el 2026-12-09; ver la sección siguiente.

## Ajustes por decisiones del 2026-12-09

### Decisión 1 (CONFIRMADA) — el activo regresa al completar la OT

Sin cambio de código. Se quitó la pregunta y el supuesto 1 de la sección anterior quedó
como confirmado.

### Decisión 2 (AJUSTE) — bloqueo entre OT y transferencia

Sólo cuando el activo ya salió, en los dos sentidos. Commit `b9d90ee1` (SDLC-ASSET-016; toca también el envío de SDLC-ASSET-015).

- Regla pura en el dominio:
  `backend/domain/assets/services/maintenance_transfer_policy.py`.
  - `ensure_work_order_can_start` (línea 41): rechaza si la transferencia abierta del
    activo está `IN_TRANSIT`. Lanza `MaintenanceStateInvalidError`.
  - `ensure_transfer_can_ship` (línea 54): rechaza si alguna OT del activo
    `holds_asset_in_maintenance` (en proceso, en pausa, esperando refacciones o
    proveedor). Lanza `AssetTransferNotAllowedError`.
- Casos de uso, con las consultas de repositorio existentes:
  - `StartMaintenanceWorkOrderUseCase._step` (`maintenance_use_cases.py:567-569`) llama
    a `uow.transfers.get_open_for_asset` antes de iniciar o reanudar.
  - `ShipAssetTransferUseCase._step` (`transfer_use_cases.py:162-164`) llama a
    `uow.work_orders.list_open_for_asset` antes de enviar.
- `get_open_for_asset` ya existía en el repositorio SQLite (lo usaba custodia). Sólo se
  declaró en `AssetTransferRepositoryPort` (`repository_ports.py:94`).
- La UI no cambió: las pantallas de OT (tablero y diálogos) y de Transferencias ya
  muestran `result.message` cuando el caso de uso falla
  (`work_orders_board_page.py:281`, `asset_transfers_page.py:133`).
- Mensajes (nunca un UUID):
  - «No se puede iniciar la orden OT-…: el activo AF-… está en tránsito por la
    transferencia enviada el AAAA-MM-DD y todavía no se recibe. Recíbela o recházala
    primero.»
  - «No se puede enviar la transferencia del activo AF-…: tiene la orden de trabajo
    OT-… (en pausa). Complétala o cancélala primero.» Si hay varias, se nombran todas.
- Si se rechaza, no cambia nada: ni la OT, ni el activo, ni la transferencia.
- Sin migración: las 501–504 siguen libres.

### Supuestos

1. **Reanudar** una OT (desde pausa o espera) también se rechaza si el activo está en
   tránsito: tampoco está físicamente ahí. Con las dos reglas juntas no se puede llegar
   a ese caso por la aplicación; sólo con datos previos a este cambio.
2. **Preparada** cuenta como «no ha salido», igual que solicitada y aprobada: la OT se
   puede iniciar y sólo el envío queda bloqueado.
3. **Rechazada** al recibir también libera, igual que recibida y cancelada: ya no está en
   tránsito y el activo regresó al origen.
4. Para bloquear el envío cuenta el estado de la OT (`holds_asset_in_maintenance`),
   incluidas las OT iniciadas antes de la migración 500. Esas no cambiaron el estado del
   activo (supuesto 8 de la sección anterior), pero hay un técnico trabajando en él.
5. Una OT sin iniciar (asignada, programada, aprobada…) no bloquea el envío.
6. Con las dos reglas, un activo ya no se puede recibir estando en `IN_MAINTENANCE`: el
   caso que planteaba la pregunta 2 del 2026-12-08 deja de ocurrir.
7. Lo que no cambia: con una transferencia abierta siguen bloqueadas custodia y préstamo;
   solicitar una transferencia sigue exigiendo AVAILABLE u OUT_OF_SERVICE, así que con
   la OT ya iniciada no se puede solicitar.

### Pruebas

Todas las corridas usaron `QT_QPA_PLATFORM=offscreen` y `-p no:cacheprovider`.

| Corrida | Resultado |
|---|---|
| `tests/unit/assets/test_maintenance_transfer_policy.py` (nueva) y `tests/integration/test_assets_maintenance_transfer_lock.py` (nueva) | 39 passed |
| La integración nueva sobre los casos de uso anteriores (roja) | 9 failed, 6 passed |
| Suite del módulo: `tests/unit/assets`, `tests/integration/test_asset_*.py` y `test_assets_*.py`, incluida la composición del shell | **563 passed** (9:31) |
| Guardias: `tests/architecture/test_asset*.py`, `test_assets_*.py`, `test_no_monetary_float`, `test_no_monetary_real_schema`, `test_no_schema_changes_outside_migrations`, `test_standalone_migrations_registered`, `test_uuid_identity_guard`, `test_sql_in_ui_ratchet` y `test_derived_operation_ids_are_uuids` | **63 passed** (10:51) |

En la corrida roja pasan las seis pruebas de casos permitidos (iniciar con solicitada,
aprobada o preparada; iniciar tras cancelar; enviar sin OT; enviar con OT sin iniciar).
Fallan las nueve que esperan un rechazo: las cinco de rechazo directo y las cuatro de
«iniciar tras recibir o rechazar» y «enviar tras completar o cancelar», que comprueban
primero que el paso se bloquea mientras la otra operación sigue abierta.

No se corrió la suite completa `tests/architecture`.

### Preguntas nuevas

Ninguna.
