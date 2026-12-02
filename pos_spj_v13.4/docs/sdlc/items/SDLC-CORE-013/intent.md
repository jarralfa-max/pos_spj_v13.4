# SDLC-CORE-013 — Las pruebas dependen del PYTHONPATH de cada job para encontrar el ERP

- **Prioridad:** P3
- **Nivel de riesgo:** T2
- **Origen:** decisión del responsable del 2026-12-02 sobre la pregunta de SDLC-WA-016
- **Estado:** aprobado (2026-12-02, Alfred)
- **Depende de:** SDLC-WA-016

## Problema
`tests/architecture/test_whatsapp_runtime_imports.py::test_import_is_independent_of_desktop_and_does_not_change_python_path` sigue en `tests/known_failures.txt` aunque SDLC-WA-016 ya lo resolvió en el código: sólo pasa si el job fija `PYTHONPATH` con `pos_spj_v13.4`, y el job de arquitectura de `ci-segmented.yml` no lo hace.

## Evidencia
- `tests/architecture/test_whatsapp_runtime_imports.py:25-35` (rama `fix/sdlc-wa-016`): la prueba importa `whatsapp_service.main` en un **subproceso** (`subprocess.run` sin `env`, `cwd` = raíz del repo). El subproceso hereda el `PYTHONPATH` del entorno, no el `sys.path` de pytest.
- `tests/conftest.py:4` ya agrega `pos_spj_v13.4` a `sys.path` del proceso de pytest; por eso las demás pruebas no necesitan `PYTHONPATH`.
- `whatsapp_service/service_host.py:46-47`: el servicio real agrega la raíz del ERP a `sys.path` una sola vez, en el punto de entrada, antes de importar `main`.
- `pyproject.toml` (raíz) no tiene sección `[tool.pytest.ini_options]`; `pos_spj_v13.4/` no tiene archivo de configuración de pytest.
- `.github/workflows/ci-segmented.yml:41` corre `python -m pytest tests/architecture -q` sin `PYTHONPATH`.

## Impacto
Bajo: una prueba resuelta queda marcada como fallo conocido y el ratchet no puede encoger; las corridas locales y las del CI se comportan distinto.

## Objetivo
- Las pruebas encuentran el ERP igual en la PC y en todos los jobs, sin que cada job fije `PYTHONPATH`.
- La prueba del subproceso pasa en el job de arquitectura y se retira de `known_failures.txt`.

## Alcance
- **Incluye:** declarar la ruta en la configuración de pytest (`[tool.pytest.ini_options] pythonpath = ["."]` en el archivo de configuración de pytest de `pos_spj_v13.4`, propuesta del responsable) y hacer que el subproceso de la prueba reciba la misma ruta que le da `service_host.py` (p. ej. `env` con `PYTHONPATH` = raíz del ERP), porque la opción `pythonpath` de pytest no llega a subprocesos; retirar la entrada de `known_failures.txt`.
- **No incluye:** empaquetado instalable (`pip install -e .`).

## Restricciones
`CLAUDE.md`; `known_failures.txt` sólo puede encoger; no cambiar cómo arranca el servicio real.

## Trabajo previo relacionado
SDLC-WA-016 (`fix/sdlc-wa-016`), memoria «bare pytest carries pre-existing failures».

## Preguntas abiertas
- ~~Confirmar el mecanismo~~ → respondida 2026-12-02: `pythonpath` en la configuración de pytest; el objetivo manda (la prueba pasa en todos los jobs sin que cada uno fije `PYTHONPATH`), así que el subproceso de la prueba recibe la misma ruta.
