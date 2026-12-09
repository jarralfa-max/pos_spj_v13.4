# SDLC-CORE-014 — La página BI «Producción» no existe

- **Prioridad:** P3
- **Nivel de riesgo:** T1
- **Origen:** decisión del responsable del 2026-12-08 sobre la pregunta de SDLC-CORE-005
- **Estado:** borrador
- **Depende de:** SDLC-CORE-005

## Problema
El módulo de BI declaraba una ruta «Producción» sin página real. SDLC-CORE-005 la oculta del menú (decisión del 2026-12-08: una pantalla vacía confunde y cuenta como terminada sin estarlo); falta construir la página.

## Evidencia
- Reporte `docs/sdlc/lotes/lote-29.md` en la rama `fix/lote-29` (commit `653851d6`): la ruta BI «Producción» no tiene página y cuatro pruebas la usan como ruta de ejemplo.
- Pendiente de verificar en el Design: qué datos de producción (órdenes, rendimientos, mermas) ya exponen los servicios de consulta de BI.

## Impacto
Bajo: hoy no hay indicadores de producción en BI; nada se rompe porque la ruta queda oculta.

## Objetivo
- Una página BI «Producción» con datos reales, visible sólo para quien tiene el permiso de BI correspondiente.
- La ruta vuelve al menú sólo cuando la página existe.

## Alcance
- **Incluye:** página de lectura con los indicadores que se definan en el Design; volver a mostrar la ruta.
- **No incluye:** cambios a los datos de producción ni nuevos cálculos de costos.

## Restricciones
`CLAUDE.md`; sin SQL en la UI; sólo lectura.

## Trabajo previo relacionado
SDLC-CORE-005 (`fix/lote-29`); memoria BI-0..33.

## Preguntas abiertas
- ¿Qué indicadores debe mostrar la página (rendimiento por especie, mermas, órdenes abiertas/cerradas, costo por kilo)?
