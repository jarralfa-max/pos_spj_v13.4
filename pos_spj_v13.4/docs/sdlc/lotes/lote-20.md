# Lote 20 — Terminales y sincronización (rama `fix/lote-20`)

Base: `claude/erp-financial-bounded-context-uqxz6b` @ `f1ec7503`. Corrección directa
de intents aprobados (sin spec/plan). Fecha: 2026-12-01.

| Ítem | Estado | Commit |
|------|--------|--------|
| SDLC-SYNC-004 | LISTO | `7bcc7017`, `6c8d2619` |
| SDLC-SYNC-005 | LISTO | `0cfaf4fc`, `bdf6eec1` |
| SDLC-ARQ-HYB-003 | LISTO (prueba PG sólo en CI) | `54f7cd63` |
| SDLC-ARQ-HYB-004 | LISTO | `11ec5d78` |
| SDLC-ARQ-SYNC-003 | ESPERA: depende de SDLC-ARQ-TERM-004 (no hecho) | — |
| SDLC-ARQ-OFF-001 | ESPERA: depende de SDLC-ARQ-TERM-001 (no hecho) y SDLC-ARQ-SYNC-003 | — |

## SDLC-SYNC-004 — LISTO

- **Problema (seguía vigente).** `device_provisioning.py:268` reanudaba la RECUPERACIÓN desde `last_sequence`, el contador contiguo del central (`sync_inbox_repository.py:69-90`).
  - Un hueco, por ejemplo un sobre MUERTO en la estación, detiene ese contador.
  - El equipo recuperado reusaba números y cada envío salía `SEQUENCE_REUSED`.
- **Cambio en el central.** `resume_sequence = max(last_sequence, max_station_sequence)`, donde `max_station_sequence` es `MAX(sequence_no)` de `sync_inbox`.
  - El método `max_station_sequence` es nuevo en el puerto, en PG y en el libro en memoria.
  - La estación ya toma el mayor de los dos (`adopt_identity`).
- **Cambio en la estación.** Un sobre MUERTO es la lápida de su número: `finish_cycle` ya no detiene `last_synced_sequence` en él.
- **Prueba.** `tests/integration/sync/test_replication_recovery_gap.py`.
  - Falló antes del arreglo (1 ≠ 3).
  - Ahora un equipo recupera con un hueco y envía sin conflictos.
  - Contrato PG: `test_max_sequence_ignores_gaps_for_recovery` en `test_central_ingestion_pg.py`. Sólo corre en CI.
- **Límites.**
  - El central no recibe lápidas. Su `last_sequence` sigue siendo «la última contigua» y sólo informa; la recuperación ya no depende de él.
  - Una estación que hoy ya está trabada con `SEQUENCE_REUSED` no se renumera sola.

## SDLC-SYNC-005 — LISTO

- **Problema (seguía vigente).**
  - `cash_register_factory.py:522` caía siempre a `MissingReplicationTransport`.
  - No había ciclo periódico.
  - Cada ciclo manual sumaba un intento, y a los 25 intentos el sobre quedaba MUERTO.
- **Cambio en el motor.**
  - Sin transporte configurado (`configured = False`), el ciclo prepara los sobres pero no los toma ni consume intentos.
  - En ese caso la estación queda `ERROR` con `TRANSPORT_NOT_CONFIGURED: <motivo>` y el ciclo devuelve `NOT_CONFIGURED`. Caja lo muestra como «Sin servidor central configurado».
  - `TransportUnavailable` devuelve el lote a RETRY sin contar el intento (`release_undelivered`).
  - Las demás excepciones y los sobres sin acuse cuentan intento como antes; las pruebas existentes fijan ese comportamiento.
- **Configuración.** Nuevo `backend/infrastructure/sync/station_transport.py`:
  - lee la fila ENROLLED de `device_enrollment`;
  - lee la llave privada del almacén de secretos (`sync.device_private_key.<station_id>`);
  - exige HTTPS y arma un `HttpReplicationTransport` firmado, con espera de red de 5 s.
  - Caja lo usa por omisión.
- **Ciclo periódico.** Servicio de fondo `sync.replication` del shell, cada 60 s.
- **Prueba.** `tests/integration/sync/test_replication_transport_worker.py` (10).
  - Antes del arreglo no se podía recolectar: el módulo no existía.
  - Con el motor viejo, los sobres morían.
- **Supuestos y límites.**
  - Nadie escribe todavía `device_enrollment` ni la llave: eso es SDLC-ARQ-TERM-005. Hasta entonces ningún equipo real tiene transporte y la pasada no hace nada.
  - El nombre del secreto lo fija este cambio; TERM-005 debe usar el mismo.
  - La pasada corre en el hilo de la interfaz, como los otros ciclos. Si la red descarta paquetes, puede congelar la pantalla hasta 5 s por minuto.
  - Si Caja registró su estación con otro id (identidad fragmentada, SDLC-ARQ-TERM-001), el ciclo de la estación vinculada no envía esos sobres.
  - Todavía no hay servidor central real (respuesta del 2026-11-02).

## SDLC-ARQ-HYB-003 — LISTO (la prueba PG sólo corre en CI)

- **Problema (seguía vigente).** `central_app.py:155-157` respondía `ok` sin consultar la base. No había Caddyfile, unidades systemd ni `pg_dump`.
- **`/health`.** Hace `SELECT 1` y compara `schema_migrations` con `PG_MIGRATIONS`. Respuestas:
  - `ok` → 200;
  - `degraded` → 503, con la lista de pendientes;
  - `error` → 503, sin detalle en la respuesta (el detalle va al log);
  - sin configurar → 503 (antes devolvía 200).
- **Respaldo.** `scripts/central_backup.py` y `backend/infrastructure/central/postgres_backup.py`:
  - `pg_dump -Fc` escribe un `.partial`, lo verifica y luego lo renombra;
  - la restauración sólo va a otra base (`SPJ_RESTORE_PG_DSN`) y usa `--single-transaction`;
  - retención con `--keep`;
  - la contraseña va en `PGPASSWORD`, nunca en argv.
- **Despliegue.** `deploy/central/`: `Caddyfile`, `spj-central.service`, `spj-central-backup.service` y `.timer`, y `central.env.example`. Ninguno lleva secretos.
- **CI.** El job `central-postgres` ahora instala `postgresql-client`.
- **Pruebas.**
  - `tests/unit/central_sync/test_central_health_and_backup.py` (9). Antes del arreglo no se podía recolectar.
  - `tests/integration/central_pg/test_central_backup_pg.py` (2, ida y vuelta real). Sólo CI.
- **No verificado aquí.** No hay PostgreSQL local, así que la prueba PG no corrió. Riesgo: `--exit-on-error` junto con `--single-transaction` puede fallar si `pg_restore` no acepta algún objeto.
- **Pendiente (ADR-007).** Cifrado del respaldo, copia fuera de la VM y métricas.

## SDLC-ARQ-HYB-004 — LISTO

- **Problema (seguía vigente).** Ninguna guardia hacía cumplir §2.E; era sólo convención.
- **Cambio.** Nueva guardia `tests/architecture/test_station_never_talks_to_postgresql.py`.
  - Revisa con AST todo `pos_spj_v13.4/` (salvo `tests/`) y `whatsapp_service/`. Tarda 4–6 s.
  - Falla si el código de estación usa psycopg, psycopg2, asyncpg o pg8000; `SPJ_PG_DSN` o `POSTGRES_DSN_ENV`; `DatabaseSettings.postgresql*`; `up_postgresql`; `PG_MIGRATIONS`; o los repositorios `Postgres*` del central.
  - La única excepción es la lista cerrada `CENTRAL`.
- **Reproducción.** Sembré en `frontend/` un archivo que importaba `POSTGRES_DSN_ENV`: la guardia falló, y luego lo borré. La autoprueba cubre cada vía de entrada.

## En ESPERA (no procesados)

- SDLC-ARQ-SYNC-003: depende de SDLC-ARQ-TERM-004, que no está hecho.
- SDLC-ARQ-OFF-001: depende de SDLC-ARQ-TERM-001 (no hecho) y de SDLC-ARQ-SYNC-003.

## Migraciones

Ninguna: no se usó ningún número del rango 430–439. `migrations/MIGRATION_LOG.md` tiene entradas para SYNC-004, SYNC-005 y ARQ-HYB-003.

## Pruebas finales

- `python -m compileall -q .`: exit 0.
- `tests/architecture`, archivo por archivo: todos en verde.
  - `test_cash_offline_first_boundary`, `test_cash_register_devices_ui`, `test_cash_sync_ui_wiring`.
  - `test_derived_operation_ids_are_uuids`, `test_known_failures_only_shrink`, `test_no_schema_changes_outside_migrations`.
  - `test_standalone_migrations_registered`, `test_station_never_talks_to_postgresql`, `test_transfers_offline_uses_canonical_use_cases`.
  - `test_uuid_identity_guard`, `test_cash_register_composition_root`, `test_cash_app_container_born_clean_wiring`, `test_no_raw_sqlite_connect`.
- `test_clean_birth_guardrails.py` completo (13 min): 37 passed, 1 failed.
  - El fallo era de este lote: un `int()` sobre `max_station_sequence`, falso positivo de la guardia de identidades.
  - Corregido en `6c8d2619`; después pasan las 4 guardias estáticas.
  - Las otras 34 ya habían pasado en la corrida completa.
- Unidad e integración: 286 passed, 6 skipped (los de PG, sin `SPJ_TEST_PG_DSN`), en 63 s.
  - `tests/integration/sync`, `tests/unit/central_sync`, `tests/unit/central_pg`.
  - `tests/integration/central_pg`, `tests/integration/central_sync`.
  - `tests/unit/offline`, `test_offline_page`, `test_transfers_offline_policy`.
  - `configuracion/test_installation_branch_*`.
  - `cash_register`: `offline_sync` y 3 de la fábrica.
  - `tests/unit/shell/background`, `test_hr002_payroll_delivery`.
- Después de `6c8d2619`: `test_replication_recovery_gap` y `tests/unit/central_sync`, 53 passed.
- Fallos que ya existían: ninguno en lo que corrí. No toqué `tests/known_failures.txt`.
- PostgreSQL real: no corrió aquí; corre sólo en CI (`central-postgres`).
