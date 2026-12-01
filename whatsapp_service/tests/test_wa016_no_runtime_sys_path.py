"""SDLC-WA-016 (parcial): ningún módulo del canal modifica `sys.path` en
ejecución. Sólo el lanzador empaquetado (`service_host.py`) fija la ruta del
paquete del ERP al iniciar el proceso."""
from __future__ import annotations

import re
from pathlib import Path

_SERVICE = Path(__file__).resolve().parents[1]
_MUTA = re.compile(r"sys\.path\.(insert|append|extend)\(")


def test_no_runtime_sys_path_mutation():
    culpables = []
    for path in _SERVICE.rglob("*.py"):
        if "tests" in path.parts or path.name == "service_host.py":
            continue
        if _MUTA.search(path.read_text(encoding="utf-8")):
            culpables.append(str(path.relative_to(_SERVICE)))
    assert culpables == []
