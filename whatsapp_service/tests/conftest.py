import sys
from pathlib import Path

import pytest

# Ensure whatsapp_service package-relative imports (flows/, parser/, config/) work
# regardless of pytest collection order.
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


@pytest.fixture(autouse=True)
def _no_real_erp_database(monkeypatch):
    """SDLC-WA-048: ninguna prueba del canal lee la base real del ERP.

    `config/settings.ERP_DB_PATH` cae por omisión en la ruta canónica de la
    base de la instalación (`data/spj_pos_database.db`). En la máquina del
    desarrollador esa base existe y las pruebas leían de ella sus secretos;
    en CI o en una copia limpia no existe y el `SecretStore` revienta. Cada
    prueba arranca sin base configurada (el `SecretStore` cae al valor de
    entorno) y la que necesita una base la apunta a su copia temporal.
    """
    from whatsapp_service.config import settings

    monkeypatch.setattr(settings, "ERP_DB_PATH", "")
