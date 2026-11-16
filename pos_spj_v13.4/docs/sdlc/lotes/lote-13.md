# Lote 13 — Clientes y fidelidad (ronda 2)

- **Rama:** `fix/lote-13`, desde `claude/erp-financial-bounded-context-uqxz6b` (`a6ae261a`).
- **SDLC-CRM-001 — LISTO** (`16338ed4`). Prueba: `tests/integration/crm43/test_sdlc_crm_001_merge_credit_loyalty.py` (7 de 8 fallaban antes).
- **SDLC-CRM-002 — LISTO** (`60c86fb5`). Prueba: `tests/integration/crm43/test_sdlc_crm_002_anonymize_everywhere.py` (falla sin el arreglo).
- **SDLC-CRM-003 — ESPERA**: depende de SDLC-WA-003, que está bloqueado.
- **SDLC-LOY-001 — en curso.**
- **Falta:** LOY-001, las suites de CRM, crédito, fidelidad y privacidad, `tests/architecture` y el informe completo.
- **Decisiones a confirmar:**
  - CRM-001: si ambos clientes tienen perfil de crédito y el fusionado tiene saldo, su perfil queda abierto y la deuda no se reasigna (F06: los documentos contables no se reescriben). ¿Basta así, o hay que traspasar las CxC?
  - CRM-002: fuera de alcance quedaron `customer_orders`/`order_addresses`, `leads` convertidos, `cotizaciones`, `delivery_orders` y las notas libres del CRM. ¿Se anonimizan?
