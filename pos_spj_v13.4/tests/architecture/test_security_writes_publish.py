"""Guardias de SDLC-SYNC-006 (criterios 2 y 3).

Criterio 2 — quien escribe (INSERT/UPDATE/DELETE) en una tabla que concede o
quita permisos lo hace por un camino que publica la foto en `security_outbox`:

* el archivo mismo llama al publicador (`SecurityChangePublisher`), o
* es un repositorio cuyos ÚNICOS importadores son orquestadores que publican
  o lectores conocidos (con su motivo); un importador nuevo hace fallar la
  guardia hasta que alguien decida si publica, o
* es una excepción con motivo, y sólo toca las columnas que la excepción
  permite (contraseña, bloqueo por contraseña, vínculo con RR. HH.).

Criterio 3 — ningún payload lleva `password_hash`, `intentos_fallidos`,
`bloqueado_hasta` ni `locked_reason`: el publicador valida con
`assert_no_forbidden`, su repositorio no lee esas columnas y las fotos del
dominio no tienen esos campos.

Cada guardia se prueba también con un archivo sembrado que debe hacerla fallar.
"""

from __future__ import annotations

import ast
import dataclasses
import re
from pathlib import Path

APP_ROOT = Path(__file__).resolve().parents[2]

SECURITY_TABLES = ("usuarios", "roles", "rol_permisos", "usuario_permisos",
                   "usuario_sucursal_permisos", "usuarios_sucursales", "user_role_assignments")
_WRITE_RE = re.compile(
    r"\b(INSERT(?:\s+OR\s+\w+)?\s+INTO|UPDATE(?:\s+OR\s+\w+)?|DELETE\s+FROM|REPLACE\s+INTO)"
    r"\s+[\"`\[]?(" + "|".join(SECURITY_TABLES) + r")\b(?![\w])", re.I)
_SET_RE = re.compile(r"\bSET\s+(.*?)\s+WHERE\b", re.I | re.S)
_PUBLISHER_RE = re.compile(r"\bSecurityChangePublisher\b|\.publish_(user|role|assignment)\(")

FORBIDDEN = ("password_hash", "intentos_fallidos", "bloqueado_hasta", "locked_reason")

#: Escritores que NO publican, con su motivo y las únicas columnas que tocan.
EXCEPTIONS: dict[str, tuple[str, frozenset[str]]] = {
    "backend/security/authentication/user_credentials.py": (
        "contraseña: update_password_hash no se replica (D5)", frozenset({"password_hash"})),
    "backend/application/services/user_security_service.py": (
        "desbloqueo: sólo el bloqueo por contraseña, que no se replica (DV1)",
        frozenset({"intentos_fallidos", "bloqueado_hasta", "locked_reason", "updated_at"})),
    "backend/infrastructure/db/repositories/hr/employee_repository.py": (
        "usuarios.personal_id: vínculo con RR. HH., no concede permisos",
        frozenset({"personal_id"})),
}

#: Repositorios escritores → orquestadores que publican y lectores conocidos.
REPOSITORIES: dict[str, dict[str, dict[str, str] | tuple[str, ...]]] = {
    "backend/infrastructure/db/repositories/settings/user_directory_repository.py": {
        "orchestrators": ("backend/application/configuracion/settings_services.py",),
        "others": {
            "backend/infrastructure/desktop/configuracion_factory.py":
                "composición: arma el repositorio junto con el publicador",
            "backend/application/queries/configuracion/workspace_query_service.py":
                "sólo lectura (listas y formularios)",
            "backend/application/queries/module_settings_query_service.py": "sólo lectura",
        },
    },
    "backend/infrastructure/db/repositories/security/role_permission_repository.py": {
        "orchestrators": ("backend/application/use_cases/save_role_permissions_use_case.py",),
        "others": {
            "backend/application/security/role_permission_matrix.py": "sólo lectura (matriz)",
            "backend/application/security/user_permission_matrix.py": "sólo lectura (matriz)",
        },
    },
    "backend/infrastructure/db/repositories/security/user_permission_repository.py": {
        "orchestrators": ("backend/application/use_cases/save_user_permissions_use_case.py",),
        "others": {
            "backend/application/security/user_permission_matrix.py": "sólo lectura (matriz)",
        },
    },
    "backend/infrastructure/db/repositories/security/role_assignment_repository.py": {
        "orchestrators": ("backend/application/security/role_assignment_service.py",),
        "others": {},
    },
}

#: La composición de escritorio tiene que entregar el publicador a los servicios.
COMPOSITION = "backend/infrastructure/desktop/configuracion_factory.py"


def _strings(source: str) -> list[tuple[int, str]]:
    """Literales de texto del módulo (los f-strings con sus huecos vacíos)."""
    salida = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            salida.append((node.lineno, node.value))
        elif isinstance(node, ast.JoinedStr):
            salida.append((node.lineno, "".join(
                v.value if isinstance(v, ast.Constant) else "{}" for v in node.values)))
    return salida


def _py_files(root: Path):
    for base in ("backend", "frontend"):
        carpeta = root / base
        if not carpeta.exists():
            continue
        for path in carpeta.rglob("*.py"):
            if "__pycache__" not in path.parts:
                yield path


def security_writes(root: Path) -> dict[str, list[tuple[int, str]]]:
    """`{archivo: [(línea, sentencia normalizada)]}` de escrituras a las tablas."""
    salida: dict[str, list[tuple[int, str]]] = {}
    for path in _py_files(root):
        for linea, texto in _strings(path.read_text(encoding="utf-8")):
            plano = " ".join(texto.split())
            if _WRITE_RE.search(plano):
                salida.setdefault(path.relative_to(root).as_posix(), []).append((linea, plano))
    return salida


def _importers(root: Path, module_path: str) -> set[str]:
    modulo = module_path[:-3].replace("/", ".")
    return {p.relative_to(root).as_posix() for p in _py_files(root)
            if modulo in p.read_text(encoding="utf-8")
            and p.relative_to(root).as_posix() != module_path}


def _publishes(root: Path, rel: str) -> bool:
    path = root / rel
    return path.exists() and bool(_PUBLISHER_RE.search(path.read_text(encoding="utf-8")))


def criterion_2_violations(root: Path) -> list[str]:
    violaciones = []
    for rel, sentencias in sorted(security_writes(root).items()):
        if rel in EXCEPTIONS:
            permitidas = EXCEPTIONS[rel][1]
            for linea, sql in sentencias:
                cambio = _SET_RE.search(sql)
                columnas = {c.split("=")[0].strip().lower() for c in cambio.group(1).split(",")
                            } if cambio and sql.upper().startswith("UPDATE") else None
                if columnas is None or not columnas <= permitidas:
                    violaciones.append(f"{rel}:{linea} excepción fuera de su motivo: {sql[:90]}")
            continue
        if rel in REPOSITORIES:
            regla = REPOSITORIES[rel]
            conocidos = set(regla["orchestrators"]) | set(regla["others"])
            for nuevo in sorted(_importers(root, rel) - conocidos):
                violaciones.append(f"{nuevo} usa el escritor {rel} sin estar en la guardia")
            for orquestador in regla["orchestrators"]:
                if not _publishes(root, orquestador):
                    violaciones.append(f"{orquestador} escribe con {rel} y no publica")
            continue
        if not _publishes(root, rel):
            linea, sql = sentencias[0]
            violaciones.append(f"{rel}:{linea} escribe sin publicar: {sql[:90]}")
    if (root / COMPOSITION).exists() and not _publishes(root, COMPOSITION):
        violaciones.append(f"{COMPOSITION} no entrega el publicador a los servicios")
    return violaciones


def criterion_3_violations(root: Path) -> list[str]:
    violaciones = []
    publicador = root / "backend/application/security/security_change_publisher.py"
    if "assert_no_forbidden(" not in publicador.read_text(encoding="utf-8"):
        violaciones.append("el publicador no valida la foto con assert_no_forbidden")
    repo = root / "backend/infrastructure/db/repositories/security/security_outbox_repository.py"
    for linea, texto in _strings(repo.read_text(encoding="utf-8")):
        if not re.search(r"\b(SELECT|INSERT)\b", texto, re.I):
            continue
        for campo in FORBIDDEN:
            if re.search(rf"\b{campo}\b", texto):
                violaciones.append(f"{repo.relative_to(root).as_posix()}:{linea} lee {campo}")
    return violaciones


# ── pruebas ─────────────────────────────────────────────────────────────────
def test_every_security_writer_publishes_or_is_a_justified_exception():
    assert criterion_2_violations(APP_ROOT) == []


def test_the_scan_still_sees_the_known_writers():
    """Que la guardia no pase por no ver nada."""
    vistos = set(security_writes(APP_ROOT))
    assert set(REPOSITORIES) <= vistos
    assert set(EXCEPTIONS) <= vistos
    assert "backend/security/provisioning/create_initial_owner_use_case.py" in vistos


def test_no_outbox_payload_can_carry_passwords_or_lockouts():
    assert criterion_3_violations(APP_ROOT) == []
    from backend.domain.security.replication_snapshot import (
        FORBIDDEN_FIELDS,
        RoleAssignmentSnapshot,
        RoleSnapshot,
        UserSecuritySnapshot,
    )
    assert set(FORBIDDEN) == set(FORBIDDEN_FIELDS)
    for clase in (UserSecuritySnapshot, RoleSnapshot, RoleAssignmentSnapshot):
        assert not {f.name for f in dataclasses.fields(clase)} & FORBIDDEN_FIELDS


def _seed(tmp_path: Path, rel: str, contenido: str) -> None:
    destino = tmp_path / rel
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_text(contenido, encoding="utf-8")


def _copy(tmp_path: Path, *rels: str) -> None:
    for rel in rels:
        _seed(tmp_path, rel, (APP_ROOT / rel).read_text(encoding="utf-8"))


def test_seeded_writer_without_publisher_fails(tmp_path):
    _seed(tmp_path, "backend/application/sembrado.py",
          'def f(conn):\n    conn.execute("UPDATE rol_permisos SET permitido=1 WHERE id=?", (1,))\n')
    assert any("backend/application/sembrado.py" in v for v in criterion_2_violations(tmp_path))


def test_seeded_new_importer_of_a_writer_repository_fails(tmp_path):
    rel = "backend/infrastructure/db/repositories/security/role_permission_repository.py"
    _copy(tmp_path, rel, *REPOSITORIES[rel]["orchestrators"])
    _seed(tmp_path, "frontend/desktop/sembrado.py",
          "from backend.infrastructure.db.repositories.security.role_permission_repository"
          " import SqliteRolePermissionRepository\n")
    assert any("frontend/desktop/sembrado.py" in v for v in criterion_2_violations(tmp_path))


def test_seeded_exception_outside_its_reason_fails(tmp_path):
    _seed(tmp_path, "backend/security/authentication/user_credentials.py",
          'def f(c):\n    c.execute("UPDATE usuarios SET rol = ? WHERE id = ?", ("admin", 1))\n')
    assert any("excepción fuera de su motivo" in v for v in criterion_2_violations(tmp_path))


def test_seeded_payload_leak_fails(tmp_path):
    _seed(tmp_path, "backend/application/security/security_change_publisher.py",
          "def publish():\n    pass\n")
    _seed(tmp_path,
          "backend/infrastructure/db/repositories/security/security_outbox_repository.py",
          'SQL = "SELECT id, password_hash FROM usuarios WHERE id=?"\n')
    violaciones = criterion_3_violations(tmp_path)
    assert any("assert_no_forbidden" in v for v in violaciones)
    assert any("password_hash" in v for v in violaciones)
