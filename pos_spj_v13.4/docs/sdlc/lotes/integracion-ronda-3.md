# Integración ronda 3 (rama `fix/integracion-ronda-3`, base `255511cc`)

Bitácora viva: se actualiza tras cada paso (puede cortarse por límites de uso).

## Fase A — merges

| Orden | Rama | Commit de merge | Conflictos | Verificación |
|---|---|---|---|---|
| 1 | `fix/lote-20` | (ver `git log`) | ninguno | compileall ok; registro+known_failures ok; focales sync/central/HYB-004: verdes (corrida conjunta con lote 24) |
| 2 | `fix/lote-24` | (ver `git log`) | ninguno | corrida conjunta 20+24: 604 passed (sync, central_sync, security unit+integration, transfers, auth única, guardias) |
| 3 | `fix/lote-21` | (ver `git log`) | ninguno | ERP: 31 passed (WA-009/003/029/038, arranque). `whatsapp_service/tests`: 903 passed, 13 failed (= línea base) |
| 4 | `fix/lote-22` | `68b20927` | `engine.py` (440–442 vs 450), `MIGRATION_LOG.md` (440–442 vs 450) | ambos lados en orden numérico; log: cada entrada una vez. `tests/unit/assets` + persistencia + composición + guardias `test_asset*` + `test_text_pk_not_null`: 407 passed |
| 5 | `fix/lote-23` | `0f1c542c` | `engine.py` (440–450 vs 460–461), `backend/api/main.py` (rutas del canal WA vs webhook de pagos) | registro 440, 441, 442, 450, 460, 461; `main.py` importa y monta las dos rutas. Pagos, ventas con pago electrónico, depósito, webhook, WA-003 y espejo del procesador: 217 passed |

Nota de entorno: `PYTHONPATH` con rutas `/c/...` desde Git Bash no lo entiende Python en Windows y carga `whatsapp_service` del repo principal; se usó `C:/...`. La primera corrida de WA se repitió por eso.

### Detectores de pérdida (tras los 5 merges)

- Líneas agregadas por cada rama ausentes en HEAD: sólo `BACKLOG.md`, y son líneas que la propia base (`69197821`/`255511cc`) cambió después del punto de partida de los lotes (`f1ec7503`); no son pérdidas.
- `self.X`: `orders_delivery_whatsapp_client.py:self._client` y `asset_detail_page.py:self._form` faltan en HEAD porque los quitaron a propósito los lotes 21 y 22 (el detector compara contra las otras ramas, que traen la versión de la base). Sin pérdida.
- Nombres sin definir nuevos (F821) en los archivos tocados por los 5 lotes: 0.
- Conflictos resueltos sin tomar un lado entero (registro, log y `main.py`).

### Migraciones (motor oficial, bases temporales, `foreign_keys=ON`)

| Base | Resultado |
|---|---|
| Migrada con el árbol de `255511cc` | 358 versiones, 1683 objetos, `foreign_key_check` vacío, `integrity_check` ok |
| La anterior + motor de HEAD | corren 440, 441, 442, 450, 460, 461; 364 versiones, 1715 objetos, sha `1f9e931de397`; FK vacío, integridad ok |
| Nueva con el motor de HEAD | 364 versiones, 1715 objetos, mismo sha `1f9e931de397`; FK vacío, integridad ok |
| Segunda corrida sobre la nueva | 0 migraciones, mismo sha |

## Fase B — decisiones del 2026-12-01

(pendiente)
