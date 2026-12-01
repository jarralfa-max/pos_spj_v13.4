# Lote 24 — Permisos, sesiones y seguridad (rama `fix/lote-24`)

Base: `claude/erp-financial-bounded-context-uqxz6b` @ `f1ec7503`. Corrección directa
de intents aprobados (sin spec/plan). Fecha: 2026-11-30.

## Estado por ítem (se actualiza tras cada commit)

- SDLC-ARQ-PERM-005 · LISTO · `90f8b9ac`
- SDLC-ARQ-SCOPE-001 · LISTO (parcial: Transferencias por nodo + T3; sesión sin sucursal queda como pregunta) · `932b55fe`
- SDLC-SEC-003 · LISTO parcial (Compras/RRHH fail-closed) + BLOQUEADO la validación central por tipo de evento (pregunta) · `ed6be2e0`
- SDLC-SEC-004 · LISTO · `d03ad88e`
- SDLC-SEC-006 · LISTO · `637256f2`
- SDLC-ARQ-PERM-006 · LISTO · `aa80b20a`

Migraciones: ninguna (no se usó el rango 470–479).

## SDLC-ARQ-PERM-005 — módulo, acción, recurso, ámbito y condiciones

- Seguía vigente: `backend/security/permissions/codes.py` sólo conoce la cadena; nada describía recurso, ámbito ni condiciones.
- Hecho: `backend/security/permissions/descriptor.py` (puro). `describe_permission(code)` lee `MODULO.accion` en módulo, acción, recurso y ámbito. El ámbito sale del sufijo de la acción (`ver.sucursal_propia`, `ver.todas_sucursales`, `ver.propia`…) y puede ser `OWN`, `BRANCH`, `ASSIGNED_BRANCHES`, `ALL_BRANCHES`, `COMPANY` o `GLOBAL`. El código sigue siendo la identidad: no cambia `rol_permisos` ni `require()`.
- Condiciones declaradas en el catálogo (`PERMISSION_CONDITIONS`, con evidencia):
  - `CAJA.movimiento.autorizar_exceso` → `cash_operation_limits`
  - `COMPRAS.limite.sobrescribir` → `user_purchase_limits`
  - `MERMA.aprobar_sobre_limite` → parámetro `losses.approval.manager_threshold_pct`
- Catálogo consultable: `permission_catalog.catalog_entries(module=None)`, como contrato (el intent admite «tabla o contrato»). No se agregó tabla: el catálogo vive en código y una tabla sería una segunda fuente.
- Prueba: `tests/unit/security/test_permission_descriptor.py` (16; las 3 del catálogo fallaban antes).
- Fuera de alcance: que la UI de administración consuma el contrato, y que los módulos dejen de codificar el ámbito en el nombre (el intent lo divide en Design).

## SDLC-ARQ-SCOPE-001 — almacenes y plantas sin sucursal anclada

- Seguía vigente: `backend/application/transfers/session_scope_checker.py` recibía `warehouse_id`/`location_id` y los ignoraba. Un almacén de Chihuahua declarado como Centro pasaba con el alcance de Centro, y un nodo de almacén sin sucursal se negaba.
- Hecho: el nodo se resuelve a su sitio real (ubicación → almacén → `warehouses.branch_id`), y ese sitio se coteja con el alcance (`AccessScopeResolver` vía `BranchScopeQueryService`).
  - Un nodo incoherente o un almacén inexistente se niega, también con alcance global.
  - Un nodo de almacén sin sucursal usa la sucursal del almacén.
  - No lee la sesión, así que no depende de la sucursal activa. Los nodos de sólo sucursal se comportan como antes.
- Pruebas:
  - `tests/integration/security/test_transfer_node_scope.py` (10; 8 fallaban), incluida §15 T3: un operador con la planta y la región Norte opera planta → Chihuahua entre almacenes, y un destino fuera de su alcance se niega.
  - Siguen verdes (116): `test_scope_single_resolver.py`, `tests/unit/transfers`, `tests/integration/transfers` y las guardias `test_transfers_*`.
- **No hecho (pregunta abierta):** «sesión sin sucursal para perfiles transversales». Hoy `ApplicationContextBuilder` sólo deja entrar sin ancla a quien puede re-anclar, y esa sesión no tiene módulos operativos (SDLC-ARQ-TERM-002). Para abrir una sesión de Logística sin sitio hay que decidir qué perfil o permiso la habilita, qué módulos se le ofrecen sin capacidades de sitio y cómo convive con TERM-002.
- Otros pendientes del mismo ítem:
  - `LogisticsAuthorizationPolicy` sigue sin alcance por sucursal (sólo comprueba el permiso).
  - La pantalla de Transferencias aún no ofrece nodos de almacén (sólo sucursal → sucursal).
- `warehouses.branch_id NOT NULL` no se tocó (es el modelo de inventario, SDLC-INV-003).

## SDLC-SEC-003 — alcance de seguridad abierto

- Seguía vigente: dos `require_branch` retornaban sin comprobar nada si el verificador no tenía `can_access_branch`:
  - `PurchaseAuthorizationPolicy.require_branch` (`backend/application/procurement/authorization.py:41-43`)
  - `AuthorizationPolicy.require_branch` de RRHH (`backend/domain/hr/policies/authorization_policy.py:112-114`)
- Hecho:
  - Ambos niegan ahora.
  - Los verificadores de sesión de producción ya lo implementan (verificado: `procurement/session_authorization.py:29` y `hr/session_authorization.py:39`).
  - Los dobles `AllowAll/DenyAllHRPermissionCheckerForTests` declaran su alcance.
  - Los dobles de las pruebas de Compras, RRHH y nómina en Finanzas declaran `can_access_branch` explícito (14 archivos de prueba).
- Pruebas:
  - `tests/unit/security/test_branch_scope_fail_closed.py` (7; 5 fallaban).
  - Siguen verdes: `tests/unit/hr` + `tests/unit/procurement` (219), `tests/integration/hr` (142), `tests/integration/procurement` + inventario↔compras (297), y e2e de compras, nómina en Finanzas, organización, precios y permisos (143).
- **BLOQUEADO (pregunta):** «el central valida tipo de evento contra capacidades de la estación/usuario». `StationScopedAuthorizer.allows` sigue devolviendo `True`. Falta decidir:
  1. Qué capacidad de estación habilita qué `aggregate_type`/`event_type`. Hoy `sync_stations.capabilities` es texto libre, sin vocabulario, y suele venir vacío.
  2. Qué pasa con las estaciones ya enroladas sin capacidades: negar todo detendría su sincronización.
  3. La validación por usuario necesita usuarios y permisos replicados al central (Slice 7, que no existe).

## SDLC-SEC-004 — autenticación duplicada y muerta

- `security/auth.py` sólo lo importaba `database/conexion.verificar_password`, que no tenía llamadores (`git grep`). Se retiran ambos, junto con `security/__init__.py`. `installer/windows/spj.spec` deja de recolectar `security`.
- Los docstrings de `password_hasher.py` y `authentication_schema.py` remitían a `core/services/auth_service.py` (inexistente); ahora apuntan al login canónico.
- `LegacySessionAdapter.es_gerente` ya no existía: esa parte se DESCARTA. La fijan `tests/unit/bootstrap/test_legacy_session_adapter.py:54` y `tests/integration/security/test_company_wide_operation_policy.py:59`.
- Prueba: `tests/architecture/test_single_authentication_system.py` (5; 4 fallaban).

## SDLC-SEC-006 — redacción de secretos en logs

- Seguía vigente: ningún manejador instalaba `SensitiveDataRedactionFilter`, y `Bearer <token>` no se enmascaraba.
- Hecho: `install_redaction_filter()` (idempotente) pone el filtro en los manejadores del logger raíz, en los de cualquier logger con manejadores propios (uvicorn) y en `logging.lastResort`. Se llama en:
  - `frontend/desktop/logging_setup.configure_logging` (escritorio)
  - `backend/api/service_host._configure_logging` (API móvil)
  - `backend/api/central_app._from_environment` (central bajo uvicorn)
  - `whatsapp_service/service_host._configure_logging` y `whatsapp_service/main.py`
- Patrones nuevos:
  - `Bearer <token>`
  - `access_token` / `refresh_token`
  - `APP_USR-…` / `TEST-…`, con al menos 16 caracteres después del prefijo para no tocar folios como `TEST-1`
  - `x-signature`, `x-hub-signature(-256)` y `x-request-signature`
- El filtro ahora revisa también el mensaje ya formateado. Un secreto partido entre plantilla y argumentos («Authorization: Bearer %s» con el token aparte) no lo veía ninguna de las dos mitades.
- Prueba: `tests/unit/security/test_redaction_filter_installed.py` (17; antes fallaba al recolectar). Incluye un log real del escritorio a archivo con el token enmascarado.

## SDLC-ARQ-PERM-006 — matriz de perfiles de referencia

- Hecho: `scripts/permission_reference_matrix.py` genera `docs/sdlc/arquitectura/matriz-permisos-perfiles.md` desde una base nacida limpia en memoria (o desde `--db` en sólo lectura) y el catálogo. No crea roles ni concede nada.
- Perfil → rol:
  - Directos: cajero→`cajero`, gerente→`gerente`, almacén→`almacen`, administración→`admin`/`system_owner` (comodín).
  - Aproximados, y así lo dice el documento: logística→`repartidor`, compras→`almacen`.
  - Sin rol (brecha): supervisor de caja, producción y finanzas.
- Hallazgo del propio documento: hay concesiones guardadas fuera del catálogo. `DELIVERY.ver`/`DELIVERY.editar` (de `repartidor` y `solo_lectura`) y las gruesas de `almacen` no son otorgables desde la matriz.
- Prueba: `tests/unit/security/test_permission_reference_matrix.py` (4; fallaba sin el documento).
- Supuesto: el intent dice en Objetivo «se crean roles y se conceden privilegios», pero en Alcance «No incluye: Crear roles», y §3 prohíbe crearlos sin aprobación. Se siguió el Alcance.

## Pruebas finales (2026-12-01)

- `python -m compileall -q .` → sin errores.
- `tests/architecture`, archivo por archivo (275, sin `test_uuidv7_cutover_protection.py`): los 275 pasan. 15 contienen `xfail` declarados (ya estaban, p. ej. `test_permission_matrix_uses_catalog.py`). `test_clean_birth_guardrails.py`: 38 passed en 6 min.
- `tests/unit/security` + `tests/integration/security`: 422 passed.
- Áreas tocadas (ver cada ítem): transfers 116, hr/procurement 219 + 142 + 297, e2e de compras/finanzas/org 143, WhatsApp/API/central 73 + 18, bootstrap y central_sync 229.

## Fallos preexistentes (no causados por este lote)

- `whatsapp_service/tests/test_main_production_gate.py`: 4 pruebas fallan con o sin los cambios («WhatsApp configuration database does not exist; check ERP_DB_PATH»). No están en `tests/known_failures.txt`.
- Entorno: `import whatsapp_service` desde la carpeta del lote resuelve a la copia del repositorio principal (el `sys.path` del equipo lo apunta ahí). Las pruebas del microservicio se repitieron con `PYTHONPATH` apuntando al lote.
