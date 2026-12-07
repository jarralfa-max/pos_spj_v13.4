"""SDLC-WA-048 — las pruebas del canal corren en CI y no dependen de la base real.

Antes CI sólo corría `pos_spj_v13.4/tests/{architecture,unit,integration,ui}`:
ninguna de las pruebas de `whatsapp_service/tests/` corría, y en una copia
limpia 22 fallaban porque leían secretos de la base de la instalación
(`data/spj_pos_database.db`), que sólo existe en la máquina del desarrollador.
"""
from __future__ import annotations

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = REPO_ROOT / ".github" / "workflows" / "ci-segmented.yml"


def test_a_ci_job_runs_the_channel_tests():
    text = WORKFLOW.read_text(encoding="utf-8")
    assert "pytest whatsapp_service/tests" in text


def test_the_ci_job_puts_backend_and_the_channel_package_on_the_path():
    text = WORKFLOW.read_text(encoding="utf-8")
    job = text[text.index("whatsapp-service:"):]
    job = job[:job.index("pytest whatsapp_service/tests")]
    assert "PYTHONPATH: ${{ github.workspace }}/pos_spj_v13.4:${{ github.workspace }}" in job


def test_channel_tests_never_read_the_installation_database():
    from whatsapp_service.config import settings

    assert settings.ERP_DB_PATH == ""
    # Sin base configurada el SecretStore cae al valor de entorno, no revienta.
    assert settings.get_secret_store().get("app_secret", "env-value") == "env-value"


def test_no_erp_root_test_imports_the_deleted_core_package_for_whatsapp():
    """Las pruebas legacy del canal en `pos_spj_v13.4/tests/` importaban
    `core.*` (borrado) o sembraban `productos` con ids enteros; se movieron a
    esta carpeta sobre el esquema real o se borraron."""
    tests_dir = REPO_ROOT / "pos_spj_v13.4" / "tests"
    gone = ("test_wa_bridge.py", "test_wa_refactor.py", "test_wa_parser.py",
            "test_wa_orchestrator.py", "test_wa_phase9_regression.py",
            "test_remediacion_c_wa_uuid.py")
    assert [name for name in gone if (tests_dir / name).exists()] == []
