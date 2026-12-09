# Lote 31 — UI / Design System

- **Rama:** `fix/lote-31`, salida de `sdlc/sdlc-sync-006` (e70ae22a).
- **Fecha:** 2026-12-08.
- **Resultado:** 2 ítems LISTO (UI-012, UI-016), 1 PARCIAL (UI-017: el defecto de enlaces profundos queda arreglado; agrupar módulos y restaurar la última página quedan BLOQUEADOS por preguntas abiertas). 3 en ESPERA (UI-010, UI-011, UI-013). Ninguno DESCARTADO.
- **Migraciones:** ninguna. El rango 515–519 quedó sin usar.

## Ítems

| Ítem | Estado | Commit | Prueba que lo cubre |
|---|---|---|---|
| SDLC-UI-012 | LISTO (Inicio fuera de alcance, ver abajo) | 79717fcb | `tests/unit/shell/sidebar/test_sidebar_search.py` (7), `tests/unit/shell/sidebar/test_migrated_modules_navigation.py` (+3) |
| SDLC-UI-016 | LISTO | 0d3ad490 | `tests/integration/shell/test_switch_session_branch.py` (9) |
| SDLC-UI-017 | PARCIAL: deep-links LISTO; agrupación y restaurar página BLOQUEADO | 4e3354f6 | `tests/ui/test_side_nav_deep_link_reveals_group.py` (9) |
| SDLC-UI-010 | ESPERA | — | — |
| SDLC-UI-011 | ESPERA | — | — |
| SDLC-UI-013 | ESPERA | — | — |

Evidencia de rojo antes de cada arreglo:
- **UI-012:** 10 de 17 pruebas fallaban: `keywords` no existía, el grupo seguía siendo `operacion` y el orden no era el aprobado.
- **UI-016:** la prueba no colectaba porque `backend.bootstrap.session_branch_switch` no existía. En HEAD no había ninguna acción «Cambiar sucursal» ni un caso de uso que verificara la contraseña.
- **UI-017:** `test_set_current_row_into_a_collapsed_group_reveals_the_row` fallaba: la fila 4 seguía oculta (`isHidden() == True`) después de `setCurrentRow(4)` en un grupo colapsado.

### SDLC-UI-012 — Menú lateral (AppSidebar)

- Los módulos se reparten en cinco grupos con nombre legible y en el orden que aprobó el responsable (BACKLOG, 2026-11-02). Antes todos iban en un solo grupo `operacion`, que se mostraba tal cual como encabezado. Los grupos son:
  1. Ventas y clientes
  2. Abastecimiento y Distribución
  3. Inventarios y Producción
  4. Administración
  5. Sistema, con Configuración al final
- `NavigationItemDefinition` tiene dos campos nuevos, `group_order` y `keywords`. El registro ordena por `(group_order, group, order, label)`. Las definiciones que no los usan se ordenan igual que antes.
- La búsqueda ya no compara contra el grupo. Ahora compara contra la etiqueta y los sinónimos (`keywords`). Antes «o» u «ope» mostraba todos los módulos.
- «Reportes» es Inteligencia de Negocios: BI lleva `Reportes` y `BI` como sinónimos.
- **Fuera de alcance:** «Inicio (Dashboard)». No existe una pantalla de Inicio, y el intent excluye construirla («va como ítem aparte si se decide»). WhatsApp tampoco tiene módulo de escritorio.
- **Colocación sin decisión explícita:** Caja / Cortes Z y Fidelidad no aparecen en la lista aprobada. Los puse en «Ventas y clientes»: Caja después de POS y Fidelidad después de CRM. Falta que el responsable lo confirme.

### SDLC-UI-016 — Cambiar sucursal

Decisiones aplicadas (2026-11-02):
- cambia la sucursal de la sesión y conserva el anclaje de la estación;
- pide la contraseña otra vez, y niega el cambio si el usuario no tiene acceso a la sucursal destino;
- se permite con un turno de caja abierto, pero no abre otro.

**Backend.** La autorización vive en el backend:
- `ApplicationContextService.switch_session_branch` valida el alcance con el mismo verificador del login (`AccessScopeResolver.covers`). Si la base no tiene verificador de alcance, niega el cambio.
- `SwitchSessionBranchUseCase` (`backend/bootstrap/session_branch_switch.py`):
  - verifica la contraseña del mismo usuario con el verificador del login, que incluye el bloqueo por intentos;
  - reconstruye el contexto con los permisos, roles, flags y capacidades de la sucursal destino;
  - registra cada intento en `audit_logs` con la acción `sesion.cambiar_sucursal`, el módulo `SEGURIDAD` y el resultado `APLICADO` o `RECHAZADO`. Los motivos de rechazo son `WRONG_PASSWORD`, `NOT_ALLOWED` y `BRANCH_NOT_FOUND`;
  - si falla la anotación de un cambio aplicado, el cambio no se entrega.
- `available_branches` devuelve las sucursales activas que alcanza el usuario, sin contar la actual.
- La composición está en `ApplicationContextBuilder.switch_session_branch_use_case`.

**Shell.**
- La acción «Cambiar sucursal» está en Archivo y en el menú de usuario. Sólo se habilita si el usuario alcanza otra sucursal.
- Usa `SwitchBranchDialog`, un `StandardDialog` con `BrandLabel`, `SearchableComboBox` y `PasswordInput`. Todos son componentes estándar.
- `SessionBranchSwitcher` aplica el contexto nuevo con `InstallationBranchFollower.apply`, extraído de `follow()` sin cambiar su comportamiento. Así la sesión compartida, el router, las barras y el menú se recalculan.

**Decisión implícita que conviene confirmar.** El permiso plano `APPLICATION_CONTEXT_SWITCH` de `change_branch()` no está en el catálogo y nadie lo tiene. Siguiendo la respuesta del responsable («si el usuario no tiene credenciales para esa sucursal niega el acceso»), la nueva ruta autoriza por contraseña y alcance, sin ese permiso. `change_branch()` no se tocó.

**No se cubrió:**
- La nota de SDLC-ARQ-AUD-001 pide `build_security_audit_sink(conn)`, que no existe en esta rama. Por eso la auditoría se escribe directo con `SqliteAuditLogRepository`.
- El registro `UserSession.branch_id` del `SessionManager` conserva la sucursal del login. Sólo cambia el contexto.

### SDLC-UI-017 — ModuleSidebar

- **Arreglado:**
  - `SideNav.setCurrentRow` ahora expande el grupo de la fila, como `select()`. Así los enlaces de Finanzas (`open_route`), RRHH (`set_active_submodule`), Compras (`navigate_to`), Clientes/CRM, Fidelidad y Activos (`select_route`) ya no dejan oculta la fila de la página.
  - Elegí sobrescribir el método en lugar de cambiar las cinco llamadas a `select()` porque la guardia de SQL de CRM (`test_customers_crm_ui_has_no_sql.py`) marca el texto `.select(`. Además, así quedan cubiertas también las llamadas futuras.
  - La guardia combina una prueba de comportamiento de `SideNav` y un chequeo de que esos seis menús son `SideNav`.
- **BLOQUEADO**, con preguntas sin responder en el BACKLOG que bloquean el diseño:
  - «¿Qué módulos planos deben agruparse primero?»
  - «¿Se debe restaurar la última página dentro del módulo al reabrir?»
- Badge y permiso por grupo: no se usan ni se retiraron. Depende de la misma decisión de agrupación.
- Finanzas → «Activos fijos» y el módulo «Activos» quedan separados, según la decisión del responsable. No requirió cambios.

## Ítems en espera
- **SDLC-UI-010, SDLC-UI-011, SDLC-UI-013:** esperan dependencias que no han terminado, según el encargo del lote. No se tocaron.

## Pruebas finales (desde `pos_spj_v13.4/`, `QT_QPA_PLATFORM=offscreen`)

- `python -m compileall -q .` → rc=0.
- Áreas tocadas:
  - `tests/unit/shell/sidebar` (60), `tests/ui/shell/test_global_sidebar.py`, `test_application_window_sidebar.py`, `tests/integration/shell/test_migrated_modules_sidebar.py`, `tests/unit/losses/test_losses_navigation_unittest.py`, `tests/architecture/test_permission_catalog_matches_menu_modules.py` → 86 passed.
  - `test_switch_session_branch.py`, `test_installation_branch_session_follow.py`, `test_session_lock_shell.py`, `tests/unit/bootstrap/test_application_context_service.py`, `tests/ui/shell/test_top_bar.py`, `test_user_session_controls.py`, `test_application_window.py`, `test_shell_ui_contracts.py` → 80 passed.
  - SideNav: `test_side_nav_deep_link_reveals_group.py`, `test_side_nav_icon_binding.py`, `test_design_system_navigation_visuals.py` (20), `test_module_sidebar_layout.py` (36), `test_density_round_trip.py`, `test_density_side_nav_toggle.py` → todo verde.
  - Enlaces de los módulos: `test_purchasing_sidebar_icons.py`, `tests/unit/assets/test_assets_ui_pages.py`, `test_crm_32_navigation_intent.py`, `test_customers_crm_ui_workspace.py`, `test_fidelidad_workspace.py` → 47 passed.
- Guardias de `tests/architecture` relevantes, corridas archivo por archivo: ver la tabla de abajo.

| Guardia | Resultado |
|---|---|
| test_design_system_guardrails | 28 passed, 2 xfailed |
| test_dialogs_capture_only | 2 passed |
| test_frontend_infrastructure_imports_ratchet | 2 passed |
| test_icon_catalog | 33 passed |
| test_main_database_bootstrap_is_single_sequence | 5 passed |
| test_no_commit_rollback_in_frontend | 1 passed |
| test_no_external_frontend_backend_imports | 1 passed |
| test_no_hardcoded_numeric_defaults_in_ui | 1 xfailed (preexistente, línea base 2026-10-28) |
| test_no_hardcoded_paths | 1 xfailed (preexistente, línea base 2026-10-28) |
| test_no_sql_in_frontend / test_no_sql_in_pyqt_modules / test_sql_in_ui_ratchet | 1 / 1 / 1 passed |
| test_permission_catalog_matches_menu_modules | 4 passed |
| test_permission_codes_contract | 11 passed |
| test_purchasing_desktop_shell | 10 passed |
| test_shell_cutover_ratchet | 4 passed |
| test_single_authentication_system | 5 passed |
| test_standard_dialog_ownership | 36 passed |
| test_uuid_identity_guard | 4 passed |
| test_customers_crm_ui_has_no_sql | 1 passed |
| test_assets_use_design_system / test_customers_crm_uses_canonical_design_system | 2 / 2 passed |

## Fallos preexistentes (no los causa este lote)
- `tests/ui/test_module_layout.py`: 92 failed, 1 passed, tanto con este lote como con `side_nav.py` de la rama base (`assert None == 'standard'` en `moduleLayoutVariant` de `PricingWorkspace`). No tiene relación con estos ítems.
- Los dos `xfailed` de la tabla ya figuran como fallas en `docs/sdlc/baseline/2026-10-28.md` (SDLC-CORE-009).

## Ajustes por decisiones del 2026-12-08

### SDLC-UI-012 — orden de «Ventas y clientes» (commit 160be0e5)

- Decisión: el grupo abre con POS, Caja, Clientes (CRM), Fidelidad.
- La configuración de 79717fcb **ya tenía ese orden** (`order` 10/20/30/40 en `migrated_modules_navigation.py`), así que no se movió ninguna entrada. Se cambió el comentario («pendiente de confirmar» → decisión del 2026-12-08) y se agregó `test_ventas_y_clientes_opens_with_pos_caja_crm_fidelidad_decision_2026_12_08`, que fija esos cuatro primeros.
- Pedidos y Reparto (los «Repartos» de la lista del 2026-11-02) sigue en quinto lugar del grupo: la decisión no lo menciona y no se movió.

### SDLC-UI-016 — «Cambiar sucursal» sólo fuera de POS (commit 34e663ea)

Decisión: se acepta sin `APPLICATION_CONTEXT_SWITCH` con la condición de SDLC-ARQ-SCOPE-001. El cambio sólo se ofrece en estaciones LOGISTICS, BACK_OFFICE y ADMIN; una estación POS sigue anclada a su sucursal.

- **Dominio.** `session_branch_switch_allowed()` en `backend/domain/organization/branchless_session.py` usa el mismo conjunto (`BRANCHLESS_WORKSTATION_TYPES`) y la misma normalización (`BACKOFFICE`→BACK_OFFICE, `ADMINISTRATION`→ADMIN, `DELIVERY_COORDINATION`→LOGISTICS). No se agregó vocabulario.
- **Backend.**
  - `ApplicationContextService` recibe un puerto nuevo, `station_type_loader`. El builder lo compone con `_station_type()`, que lee `workstations.workstation_type` de esta terminal en vivo.
  - `switch_session_branch` lanza `WorkstationSwitchNotAllowedError` (subclase de `ContextSwitchNotAllowedError`) si la estación es POS, si el tipo es desconocido o vacío, si no hay fila en `workstations`, si no hay lector o si la lectura falla. En todos esos casos falla cerrado.
  - `SwitchSessionBranchUseCase` revisa la estación **antes** de verificar la contraseña. Así, en POS no se consume un intento del bloqueo. Si rechaza, deja el intento en `audit_logs` (`sesion.cambiar_sucursal`, `RECHAZADO`, motivo `STATION_NOT_ALLOWED`), y en ese caso `available_branches()` devuelve `()`. Los cambios aplicados se siguen auditando como `APLICADO`, igual que antes.
- **Shell.**
  - `TopBar.switch_branch_action` nace oculta.
  - `ApplicationWindow.refresh_branch_switch_action` la muestra sólo si `SessionBranchSwitcher.offered()` (es decir, el backend) dice que esta estación la ofrece. Es una sola `QAction`, así que queda oculta en Archivo y en el menú de usuario a la vez.
  - `open_dialog` también se niega si no se ofrece.

### Pruebas (desde `pos_spj_v13.4/`, `QT_QPA_PLATFORM=offscreen`)

| Suite | Resultado |
|---|---|
| `tests/integration/shell/test_switch_session_branch.py` (9 previas + 16 nuevas: tabla de dominio, POS rechazado con clave buena y mala y auditado, 3 tipos permitidos aceptados y auditados, 7 tipos no permitidos rechazados, estación sin fila rechazada, servicio que falla cerrado sin lector, con error, con POS, vacío u «OTRO», acción oculta en POS, acción visible en oficina) | 25 passed |
| `tests/unit/shell/sidebar` | 61 passed |
| Sidebar: `tests/unit/shell/sidebar`, `test_global_sidebar.py`, `test_application_window_sidebar.py`, `test_migrated_modules_sidebar.py`, `test_losses_navigation_unittest.py`, `test_permission_catalog_matches_menu_modules.py` | 87 passed |
| Sesión/shell: `test_installation_branch_session_follow.py`, `test_session_lock_shell.py`, `test_application_context_service.py`, `test_top_bar.py`, `test_user_session_controls.py`, `test_application_window.py`, `test_shell_ui_contracts.py`, `tests/integration/configuracion/test_branchless_session.py` | 85 passed |
| `test_side_nav_deep_link_reveals_group.py`, `test_desktop_shell_window_composition.py`, `test_cash_register_module_migration.py`, `test_cash_register_shell_registration.py` | 28 passed |
| Guardias: `test_dialogs_capture_only`, `test_frontend_infrastructure_imports_ratchet`, `test_no_commit_rollback_in_frontend`, `test_no_external_frontend_backend_imports`, `test_no_sql_in_frontend`, `test_no_sql_in_pyqt_modules`, `test_sql_in_ui_ratchet`, `test_single_authentication_system`, `test_shell_cutover_ratchet`, `test_uuid_identity_guard` | 22 passed |
| Guardias: `test_permission_codes_contract`, `test_icon_catalog`, `test_standard_dialog_ownership` | 80 passed |
| `test_design_system_guardrails` | 28 passed, 2 xfailed |
| `test_main_database_bootstrap_is_single_sequence`, `test_no_hardcoded_numeric_defaults_in_ui`, `test_no_hardcoded_paths`, `test_permission_catalog_matches_menu_modules`, `test_purchasing_desktop_shell` | 19 passed, 2 xfailed (los dos xfailed son preexistentes, línea base 2026-10-28) |

`tests/ui/test_module_layout.py` no se corrió: sus 92 fallos son de la base (ver arriba).

### Supuestos

- La tabla `workstations` real tiene un CHECK con el vocabulario local (`POS`, `BACKOFFICE`, `WAREHOUSE`, `RECEIVING`, `PRODUCTION`, `PROCESSING`, `DELIVERY_COORDINATION`, `CUSTOMER_SERVICE`, `ADMINISTRATION`, `MOBILE`, `KIOSK_FUTURE`). Por eso, en la práctica, sólo `BACKOFFICE`, `ADMINISTRATION` y `DELIVERY_COORDINATION` habilitan el cambio. Los nombres del enrolamiento (`LOGISTICS`, `BACK_OFFICE`, `ADMIN`) se aceptan en la regla de dominio, pero esa tabla no los puede guardar.
- `WAREHOUSE`, `RECEIVING`, `PRODUCTION`, `PROCESSING`, `CUSTOMER_SERVICE`, `MOBILE` y `KIOSK_FUTURE` se rechazan porque la decisión enumera sólo tres tipos.
- Una terminal nueva se registra como `POS` (`DEFAULT_WORKSTATION_TYPE`). Hasta que Configuración → Estaciones le cambie el tipo, no ofrece «Cambiar sucursal». Lo mismo pasa en una base sin registro de terminales (migración 392): sin tipo legible, falla cerrado.
- Si la estación cambia de tipo con la sesión abierta, el backend usa el tipo vigente al momento de ejecutar el cambio. La visibilidad de la acción se recalcula al montar la ventana y después de cada cambio aplicado.
- No hubo migraciones.

