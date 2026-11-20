# tests/test_fase3_plan_cuentas.py
# Fase 3 — plan_cuentas SAT (migración 059). La 060 (depreciacion_acumulada) se
# retiró con el legacy de activos (SDLC-ASSET-004).
# No importa PyQt5 — usa SQLite en-memoria.

import sys, os, sqlite3
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest
import importlib.util


# ── helpers ───────────────────────────────────────────────────────────────────

def _load_migration(filename):
    base = os.path.dirname(os.path.abspath(__file__))
    path = os.path.join(base, "..", "migrations", "standalone", filename)
    spec = importlib.util.spec_from_file_location("_mig", path)
    mod  = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _mem_db():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    return conn


# ══════════════════════════════════════════════════════════════════════════════
# BLOQUE 1 — Migración 059: plan_cuentas
# ══════════════════════════════════════════════════════════════════════════════

class TestMigracion059PlanCuentas:

    def test_tabla_plan_cuentas_creada(self):
        conn = _mem_db()
        _load_migration("059_plan_cuentas.py").run(conn)
        row = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='plan_cuentas'"
        ).fetchone()
        assert row is not None, "La tabla plan_cuentas debe existir"

    def test_columnas_requeridas(self):
        conn = _mem_db()
        _load_migration("059_plan_cuentas.py").run(conn)
        cols = {r[1] for r in conn.execute("PRAGMA table_info(plan_cuentas)").fetchall()}
        required = {"codigo_sat", "nombre", "tipo", "nivel", "padre_codigo",
                    "activo", "descripcion", "created_at"}
        assert required.issubset(cols), f"Columnas faltantes: {required - cols}"

    def test_codigo_sat_unico(self):
        conn = _mem_db()
        _load_migration("059_plan_cuentas.py").run(conn)
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO plan_cuentas(codigo_sat, nombre, tipo) VALUES('1101','Dupe','activo')"
            )
            conn.commit()

    def test_tipos_validos_insertados(self):
        conn = _mem_db()
        _load_migration("059_plan_cuentas.py").run(conn)
        tipos = {r[0] for r in conn.execute(
            "SELECT DISTINCT tipo FROM plan_cuentas"
        ).fetchall()}
        expected = {"activo", "pasivo", "capital", "ingreso", "costo", "gasto"}
        assert expected == tipos, f"Tipos presentes: {tipos}"

    def test_tipo_invalido_rechazado(self):
        conn = _mem_db()
        _load_migration("059_plan_cuentas.py").run(conn)
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO plan_cuentas(codigo_sat, nombre, tipo) "
                "VALUES('9999','X','invalido')"
            )
            conn.commit()

    def test_catalogo_minimo_insertado(self):
        conn = _mem_db()
        _load_migration("059_plan_cuentas.py").run(conn)
        count = conn.execute("SELECT COUNT(*) FROM plan_cuentas").fetchone()[0]
        assert count >= 30, f"Se esperaban al menos 30 cuentas, hay {count}"

    def test_cuenta_caja_existe(self):
        conn = _mem_db()
        _load_migration("059_plan_cuentas.py").run(conn)
        row = conn.execute(
            "SELECT nombre FROM plan_cuentas WHERE codigo_sat='1101'"
        ).fetchone()
        assert row is not None
        assert "Caja" in row[0]

    def test_cuenta_depreciacion_acumulada_existe(self):
        conn = _mem_db()
        _load_migration("059_plan_cuentas.py").run(conn)
        row = conn.execute(
            "SELECT nombre FROM plan_cuentas WHERE codigo_sat='1302'"
        ).fetchone()
        assert row is not None
        assert "Depreciaci" in row[0]

    def test_cuenta_depreciacion_gasto_existe(self):
        conn = _mem_db()
        _load_migration("059_plan_cuentas.py").run(conn)
        row = conn.execute(
            "SELECT nombre FROM plan_cuentas WHERE codigo_sat='6105'"
        ).fetchone()
        assert row is not None

    def test_idempotente(self):
        conn = _mem_db()
        mod = _load_migration("059_plan_cuentas.py")
        mod.run(conn)
        mod.run(conn)   # segunda vez no debe lanzar
        conn.commit()

    def test_codigo_sat_es_primary_key(self):
        """codigo_sat es la identidad natural (PRIMARY KEY); no hay surrogate id."""
        conn = _mem_db()
        _load_migration("059_plan_cuentas.py").run(conn)
        cols = {r[1]: (r[2].upper(), r[5]) for r in conn.execute(
            "PRAGMA table_info(plan_cuentas)").fetchall()}
        assert cols["codigo_sat"] == ("TEXT", 1), "codigo_sat debe ser TEXT PRIMARY KEY"
        assert "id" not in cols, "no debe existir un surrogate id entero"
