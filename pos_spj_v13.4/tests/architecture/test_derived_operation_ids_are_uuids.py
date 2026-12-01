"""SDLC-CORE-002 — los operation_id derivados en rutas de dinero e inventario son UUID.

Antes se armaban concatenando cadenas (`f"{sale_id}:{payment_id}:credit-charge"`,
`f"{op}:dispose"`, `f"{op}:reversal"`…). La REGLA CERO exige UUID y Caja→Finanzas
rechaza lo que no sea UUIDv7, así que el mismo concepto tenía dos estándares.

El estándar es `backend.shared.ids.derived_uuidv7(origen, etiqueta)`: determinista
(un reintento produce el mismo id, la idempotencia se conserva) y con forma UUIDv7
(decisión del responsable 2026-11-02: derivados aceptados según el caso).

Esta guardia busca, en las rutas de dinero e inventario, un `operation_id` (o una
variable `*_op`/`*_operation`) armado con f-string que empiece por otro id seguido
de `:` o `-`.

Ampliada el 2026-11-27 (decisión del responsable, integración ronda 2): la
búsqueda por línea no veía un id que se DEVUELVE armado (`return f"{id}:finance"`
en una función `*_operation_id`), ni uno guardado en una variable en español
(`operacion = f"{id}:reward-issue"`, `clave = f"{operation_id}:aviso"`), ni las
formas equivalentes (`id + ":x"`, `"{}:x".format(id)`, `"%s:x" % id`). La
segunda guardia lo hace sobre el AST.
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

#: Rutas de dinero e inventario (alcance del intent).
_SCOPED = (
    "backend/application/use_cases/finance",
    "backend/application/sales",
    "backend/application/inventory",
    "backend/application/event_handlers/inventory",
    "backend/application/orders_delivery",
    "backend/infrastructure/integrations",
)

_PATTERN = re.compile(
    r"""(operation_id|_op|_operation|operation)\s*=\s*f["']\{[^}]+\}[:\-]""")


def _offenders() -> list[str]:
    found = []
    for rel in _SCOPED:
        for path in sorted((ROOT / rel).rglob("*.py")):
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                if _PATTERN.search(line):
                    found.append(f"{path.relative_to(ROOT).as_posix()}:{number}: {line.strip()}")
    return found


def test_no_concatenated_operation_ids_in_money_and_inventory_paths():
    offenders = _offenders()
    assert not offenders, (
        "operation_id armado por concatenación; usa derived_uuidv7(origen, etiqueta):\n"
        + "\n".join(offenders))


#: Nombres que guardan o devuelven un id de operación (variable, kwarg, clave de
#: dict o función que lo devuelve). `clave` es la llave de idempotencia de un
#: outbox (`whatsapp_outbox.operation_id`).
_ID_NAME = re.compile(r"(operation|operacion|(^|_)op$|clave|idempot)", re.IGNORECASE)


def _starts_with_separator(text) -> bool:
    return isinstance(text, str) and text[:1] in (":", "-")


def _is_concatenated_id(node) -> bool:
    """`f"{x}:label"`, `x + ":label"`, `"{}:label".format(x)` o `"%s:label" % x`."""
    if isinstance(node, ast.JoinedStr) and len(node.values) >= 2:
        first, second = node.values[0], node.values[1]
        return (isinstance(first, ast.FormattedValue) and isinstance(second, ast.Constant)
                and _starts_with_separator(second.value))
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        if isinstance(node.right, ast.Constant) and _starts_with_separator(node.right.value):
            return not isinstance(node.left, ast.Constant)
        return _is_concatenated_id(node.left)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mod):
        return (isinstance(node.left, ast.Constant) and isinstance(node.left.value, str)
                and re.match(r"^%[sd][:\-]", node.left.value) is not None)
    if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
            and node.func.attr == "format" and isinstance(node.func.value, ast.Constant)):
        return re.match(r"^\{[^}]*\}[:\-]", str(node.func.value.value)) is not None
    return False


def _target_name(target) -> str:
    if isinstance(target, ast.Name):
        return target.id
    if isinstance(target, ast.Attribute):
        return target.attr
    return ""


def _ast_offenders_in(source: str, label: str) -> list[str]:
    found: list[str] = []

    def visit(node, function_name):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            function_name = node.name
        hits = []
        if isinstance(node, ast.Assign) and _is_concatenated_id(node.value):
            if any(_ID_NAME.search(_target_name(t)) for t in node.targets):
                hits.append(node)
        elif (isinstance(node, ast.AnnAssign) and node.value is not None
              and _is_concatenated_id(node.value) and _ID_NAME.search(_target_name(node.target))):
            hits.append(node)
        elif (isinstance(node, ast.keyword) and node.arg and _ID_NAME.search(node.arg)
              and _is_concatenated_id(node.value)):
            hits.append(node.value)
        elif (isinstance(node, ast.Return) and node.value is not None
              and _is_concatenated_id(node.value) and function_name
              and _ID_NAME.search(function_name)):
            hits.append(node)
        elif isinstance(node, ast.Dict):
            hits.extend(value for key, value in zip(node.keys, node.values)
                        if isinstance(key, ast.Constant) and isinstance(key.value, str)
                        and _ID_NAME.search(key.value) and _is_concatenated_id(value))
        for hit in hits:
            segment = (ast.get_source_segment(source, hit) or "").strip().splitlines()[0]
            found.append(f"{label}:{hit.lineno}: {segment}")
        for child in ast.iter_child_nodes(node):
            visit(child, function_name)

    visit(ast.parse(source), None)
    return found


def _ast_offenders() -> list[str]:
    found = []
    for rel in _SCOPED:
        for path in sorted((ROOT / rel).rglob("*.py")):
            found.extend(_ast_offenders_in(path.read_text(encoding="utf-8"),
                                           path.relative_to(ROOT).as_posix()))
    return found


def test_no_concatenated_operation_ids_returned_or_stored_under_other_names():
    offenders = _ast_offenders()
    assert not offenders, (
        "id de operación armado por concatenación (devuelto, en kwarg o en una variable"
        " como `operacion`/`clave`); usa derived_uuidv7(origen, etiqueta):\n"
        + "\n".join(offenders))


def test_the_ast_guard_sees_the_shapes_the_line_guard_missed():
    """La guardia no puede volverse ciega en silencio: cada forma se detecta y
    un id derivado con `derived_uuidv7` o un texto que no es id no."""
    detectados = (
        'def _finance_operation_id(adjustment_id):\n    return f"{adjustment_id}:finance"\n',
        'operacion = f"{redemption_id}:reward-issue"\n',
        'clave = f"{operation_id}:aviso"\n',
        'post(operation_id=sale_id + ":void")\n',
        'payload = {"operation_id": "{}:x".format(op)}\n',
        'reversal_op = "%s:reversal" % op\n',
    )
    for source in detectados:
        assert _ast_offenders_in(source, "muestra"), source
    limpios = (
        'def _finance_operation_id(adjustment_id):\n'
        '    return derived_uuidv7(adjustment_id, "finance")\n',
        'clave = derived_uuidv7(operation_id, "aviso")\n',
        'mensaje = f"{sale_id}: venta cerrada"\n',
        'def label(x):\n    return f"{x}:x"\n',
    )
    for source in limpios:
        assert not _ast_offenders_in(source, "muestra"), source


def test_derived_ids_are_deterministic_uuidv7():
    from backend.shared.ids import derived_uuidv7, is_uuidv7, new_uuid

    padre = new_uuid()
    a = derived_uuidv7(padre, "credit-charge")
    assert is_uuidv7(a)
    assert a == derived_uuidv7(padre, "credit-charge")
    assert a != derived_uuidv7(padre, "credit-charge-void")
