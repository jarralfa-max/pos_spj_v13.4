# Integración ronda 4 (rama `fix/integracion-ronda-4`, base `db98a3f0`)

Bitácora viva: se actualiza tras cada paso (puede cortarse por límites de uso).

Los 8 lotes salen de `e70ae22a`; la base `db98a3f0` sólo agrega `BACKLOG.md` y el intent de SDLC-CORE-014 (`89ed7700`, `db98a3f0`). Ningún lote toca `BACKLOG.md`.

Entorno: Python 3.13.12; `PYTHONPATH` con rutas `C:/...` al worktree (`pos_spj_v13.4` y la raíz); se comprobó que `whatsapp_service` y `backend` se cargan del worktree. `QT_QPA_PLATFORM=offscreen`, `-p no:cacheprovider`.

Nota de entorno: el equipo se suspendió ~5 h durante la verificación del lote 27 (corrida iniciada 07:44, reanudada hacia las 12:44); las corridas en curso se reanudaron solas.

## Fase A — merges

| Orden | Rama | Commit de merge | Conflictos | Verificación |
|---|---|---|---|---|
| 1 | `fix/lote-25` | `11e2a687` | ninguno | compileall rc=0; `test_standalone_migrations_registered` + `test_known_failures_only_shrink`: 4 passed. Focales (unit SALES-004/002, IDEM-005, suspensión, reserva, `tests/unit/pricing`; `tests/integration/pricing`, `tests/integration/sales`, migraciones 525–527): 550 passed, 3 failed — los 3 de `test_pricing_write_layer.py` (`no such column: sucursal_id`) que el lote 25 ya reportó como preexistentes en `e70ae22a` |
| 2 | `fix/lote-26` | `064a01e5` | `engine.py` (525–527 vs 490) | registro 485, 490, 525, 526, 527 en orden numérico. `MIGRATION_LOG.md` se fusionó solo (el lote 26 puso su entrada de 490 al principio del log; 525–527 al final; cada una una vez). compileall rc=0; registro + known_failures + `test_490_…`: 7 passed. `whatsapp_service/tests` completo: **1077 passed** (= lo que reportó el lote 26 tras sus ajustes; ya no hay los 13 fallos de la línea base de la ronda 3) |
| 3 | `fix/lote-27` | `26b70266` | `engine.py` (490+525–527 vs 495–500), `MIGRATION_LOG.md` (525–527 vs 495–500, mismo punto del archivo) | registro 490, 495–500, 525–527; log: bloque 495–500 antes de 525–527, cada entrada una vez (ninguno de los dos lados se tomó entero: se concatenaron en orden numérico). compileall rc=0; registro + known_failures: 4 passed. Focales (`tests/unit/assets`, `tests/integration/test_asset*.py`, `test_assets_*.py`, composición del shell, `test_event_names_integrity`): **533 passed** |
