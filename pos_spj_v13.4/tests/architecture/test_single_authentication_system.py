"""SDLC-SEC-004 — un solo sistema de autenticación.

`security/auth.py` era un segundo sistema (bcrypt, bloqueo en memoria,
`crear_usuario`, ids enteros) sin llamadores en la app; su único importador era
`database/conexion.verificar_password`, que tampoco tenía llamadores. El login
canónico es `backend/security/authentication/authenticate_user_use_case.py`.
Reactivarlo por un import olvidado reabriría una ruta sin las reglas del login
canónico (bloqueo persistente, auditoría, sesión), así que se fija aquí.
"""
from __future__ import annotations

import ast
from pathlib import Path

APP_ROOT = Path(__file__).resolve().parents[2]
_SCAN = ("backend", "frontend", "database", "migrations", "utils", "installer", "scripts")


def _python_files():
    for root in _SCAN:
        base = APP_ROOT / root
        if not base.is_dir():
            continue
        for path in base.rglob("*.py"):
            if "__pycache__" not in path.parts:
                yield path


def test_el_sistema_de_autenticacion_paralelo_no_existe():
    assert not (APP_ROOT / "security" / "auth.py").exists()


def test_nadie_importa_el_paquete_raiz_security():
    culpables = []
    for path in _python_files():
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except (SyntaxError, UnicodeDecodeError):
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
                if node.module == "security" or node.module.startswith("security."):
                    culpables.append(f"{path.relative_to(APP_ROOT)}:{node.lineno}")
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name == "security" or alias.name.startswith("security."):
                        culpables.append(f"{path.relative_to(APP_ROOT)}:{node.lineno}")
    assert culpables == []


def test_el_instalador_no_empaqueta_el_paquete_retirado():
    spec = (APP_ROOT / "installer" / "windows" / "spj.spec").read_text(encoding="utf-8")
    assert 'collect_submodules("security")' not in spec


def test_ningun_modulo_remite_a_un_servicio_de_autenticacion_inexistente():
    """`password_hasher.py` remitía a `core/services/auth_service.py`, que ya no
    existe: quien lo leyera buscaría el verificador vivo en el lugar equivocado."""
    assert not (APP_ROOT / "core" / "services" / "auth_service.py").exists()
    mencionan = [str(p.relative_to(APP_ROOT)) for p in _python_files()
                 if "core/services/auth_service.py" in p.read_text(encoding="utf-8",
                                                                   errors="ignore")]
    assert mencionan == []


def test_la_sesion_no_tiene_su_propia_lista_de_administradores():
    from backend.bootstrap.legacy_session_adapter import LegacySessionAdapter
    assert not hasattr(LegacySessionAdapter, "es_gerente")
