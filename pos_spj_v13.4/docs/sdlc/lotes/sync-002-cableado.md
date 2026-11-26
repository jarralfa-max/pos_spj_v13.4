# SDLC-SYNC-002: reparación del cableado de conflictos de replicación

- **Rama:** `fix/sync-002-cableado`, que sale de `claude/erp-financial-bounded-context-uqxz6b` en `29803055`.
- **Fuente de verdad:** `fix/lote-8`, commit `f6e725f2` (el único commit de SDLC-SYNC-002 con código; `1d1a8c7d` sólo toca el intent).
- **Fecha:** 2026-11-22.

## Qué se perdió

`frontend/desktop/modules/configuracion/configuracion_routes.py` conservaba los imports de `ReplicationConflictQuery`, `ResolveReplicationConflictUseCase` y `ReplicationConflictUnitOfWork`, pero ya no pasaba al presenter estos dos argumentos:

```python
replication_conflict_query=ReplicationConflictQuery(connection),
resolve_replication_conflict_uc=ResolveReplicationConflictUseCase(
    lambda: ReplicationConflictUnitOfWork(connection), authorization),
```

El presenter recibía `None` en los dos. Por eso Configuración → Offline mostraba «sin conflictos» aunque hubiera sobres en `CONFLICTO`, y resolver respondía «Resolución de conflictos no disponible.». Las pruebas de backend (`tests/integration/sync/test_replication_conflicts.py`) seguían en verde porque construyen el caso de uso a mano.

## En qué merge se perdió

Fue en `e2924d7b`, «Merge branch 'claude/erp-financial-bounded-context-uqxz6b' into fix/lote-7», del 2026-11-13, con padres `8734afe2` (lote 7) y `c1fcd773` (la base con #344, lote 8). La pérdida entró a la base con `03053a14`, el merge del PR #343.

- La base ya tenía la línea en `c1fcd773`, pero ni `e2924d7b` ni su resultado la traen.
- El lote 7 (SDLC-ARQ-PERM-001) reescribió todas las construcciones del bloque para pasar `authorization=action_authorizer`. En la resolución a mano se conservaron los imports y `SetInstallationBranchUseCase`, pero se cayeron las tres líneas de conflictos.
- `integracion-ronda-1.md` las marcó como falso positivo («el cableado de conflictos de SYNC-002 sí está»). En realidad faltaban en `6ef92643`, en `fix/integracion-ronda-1` y en `29803055`: probablemente se vieron los imports y no la llamada.

## Qué se restauró

Se restauró el texto de `fix/lote-8` en su mismo sitio, entre `change_appearance_preference_status_uc=` y `create_cache_expiration_policy_uc=`. El único ajuste es que ahora se pasa `authorization=authorization` por palabra clave: así lo exige `test_composition_passes_an_authorizer_to_every_use_case` (PERM-001).

Se pasa la política de sesión (`ConfiguracionAuthorizationPolicy`) y no `action_authorizer`, porque el caso de uso llama a `require(actor, permiso)` con esa firma. Es lo mismo que hacía `f6e725f2` y lo mismo que se hace hoy con `SetInstallationBranchUseCase`.

## Prueba

La prueba nueva es `tests/integration/configuracion/test_replication_conflicts_composition.py`. Recorre la composición real (`build_configuracion_view`) sobre una base migrada por el motor (`m000` + `engine.up` + 350):

- el presenter recibe una query y un caso de uso no nulos;
- un sobre en `CONFLICTO` aparece en `list_replication_conflicts()`;
- `RETRY_LOCAL` lo deja en `RETRY` y `ACCEPT_REMOTE` lo deja en `SYNCED`; en ambos casos queda una fila en `audit_logs`;
- sin `CONFIGURACION.offline.gestionar` en la sesión no se resuelve y el sobre sigue en `CONFLICTO`.

Antes del arreglo fallaban 4 de 5. La de permiso pasaba en falso porque `None` también devuelve False. Después del arreglo pasan las 5.

La prueba existente `tests/unit/test_offline_page.py::TestOfflinePageConflicts::test_pending_conflicts_are_visible_and_resolved_with_a_reason` también estaba en rojo en la base, pero `tests/unit/` no está en la lista curada de paquetes. Con el arreglo pasa.

## Resultados

| Corrida | Resultado |
|---|---|
| `tests/integration/configuracion/test_replication_conflicts_composition.py` | 5 passed (antes: 4 failed, 1 passed) |
| `tests/unit/test_offline_page.py` | 7 passed (antes: 1 failed, 6 passed) |
| `tests/architecture/test_configuracion_use_cases_are_authorized.py` + `test_known_failures_only_shrink.py` | incluidas en la corrida de 18: 18 passed |
| `tests/unit/configuracion tests/unit/central_sync tests/integration/central_sync tests/integration/sync` | 276 passed |
| `tests/integration/configuracion` | 383 passed (incluye la prueba nueva) |

Las corridas se hicieron con `QT_QPA_PLATFORM=offscreen PYTHONIOENCODING=utf-8`.

## Otras pérdidas buscadas

1. **Líneas de `f6e725f2` que faltan en la base.** Se revisaron los 17 archivos del commit y sólo faltan las 3 líneas de `configuracion_routes.py`. Presenter, página, diálogos, ingesta, repositorios, envelope, `MIGRATION_LOG.md` y pruebas están completos. `git log HEAD..fix/lote-8` está vacío.
2. **Todo lo que perdió el merge `e2924d7b`.** Se buscaron las líneas agregadas por cada padre desde la base común que faltan en el resultado del merge. Además de esta pérdida salieron tres más, y las tres ya estaban reparadas en la base por la integración de la ronda 1:
   - `set_installation_branch_use_case.py` (TERM-002): fila 8 de `integracion-ronda-1.md`.
   - el registro de 354, 357 y 392 en `migrations/engine.py`: fila 3.
   - `SetInstallationBranchUseCase(lambda: InstallationBranchUnitOfWork(connection), …)`: hoy va con `authorization=authorization`.
3. **Descartado como falso positivo:** que todas las demás construcciones del bloque pasen `authorization=action_authorizer` en lugar de `(connection)` es la reescritura intencional del lote 7. No es una pérdida.
