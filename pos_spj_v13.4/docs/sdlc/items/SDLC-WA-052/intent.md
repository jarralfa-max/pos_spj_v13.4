# SDLC-WA-052 — Las plantillas de marketing no llevan el botón de baja y el webhook descarta sus respuestas de botón

- **Prioridad:** P2
- **Nivel de riesgo:** T1
- **Origen:** reglas del responsable del 2026-12-01/02 sobre SDLC-WA-035: la baja aplica a todo mensaje de marketing; el botón «No más promociones» cuenta como baja.
- **Estado:** aprobado (2026-12-02, Alfred — consecuencia directa de las reglas de SDLC-WA-035)
- **Depende de:** SDLC-WA-035

## Problema
SDLC-WA-035 adjunta el botón «No más promociones» a los mensajes interactivos de marketing. Un mensaje de marketing por plantilla (fuera de la ventana de 24 h) no puede recibir un botón al enviarse: los botones de respuesta rápida se definen al aprobar la plantilla en Meta. Además, el webhook no reconoce las respuestas de botón de plantilla y las descarta, así que la baja por ese botón no funcionaría.

## Evidencia
Rutas medidas en la rama `fix/integracion-ronda-3`.

- `pos_spj_v13.4/docs/sdlc/lotes/integracion-ronda-3.md:134`.
- `whatsapp_service/infrastructure/providers/meta_cloud_api/gateway.py:48` (`send_template`): sólo envía la plantilla ya aprobada.
- `whatsapp_service/domain/whatsapp/enums.py:85` y `whatsapp_service/models/message.py:12`: `MessageType` no tiene el valor `button`, así que el mensaje se descarta.

## Impacto
Cumplimiento: un cliente que recibe promociones por plantilla no tiene el botón para darse de baja, y si la plantilla lo trae, su respuesta se pierde.

## Objetivo
- Toda plantilla de categoría MARKETING que el canal envía lleva el botón de respuesta rápida «No más promociones» con payload `promo_baja`; el canal se niega a enviar una plantilla de marketing que no lo tenga.
- El webhook reconoce la respuesta de botón de plantilla (`button`) y la trata igual que el botón interactivo `promo_baja`: registra la baja y manda la confirmación.

## Alcance
- **Incluye:** el tipo `button` en el webhook; la verificación del botón antes de enviar una plantilla de marketing; pruebas con efectos reales (baja registrada, plantilla sin botón no enviada).
- **No incluye:** dar de alta plantillas en Meta (lo hace el responsable en su cuenta); el repositorio de plantillas (SDLC-WA-024).

## Restricciones
`CLAUDE.md`; mensajes transaccionales siguen permitidos tras la baja (decisión 2026-12-01).

## Trabajo previo relacionado
SDLC-WA-035, SDLC-WA-024.

## Preguntas abiertas
- Ninguna.
