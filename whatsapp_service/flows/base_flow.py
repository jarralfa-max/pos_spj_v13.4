# flows/base_flow.py — Base de la state machine
"""
Cada flow recibe el contexto y el mensaje parseado,
ejecuta la lógica del estado actual, y retorna el nuevo estado.
"""
from __future__ import annotations
from typing import TYPE_CHECKING, Optional
from whatsapp_service.models.context import ConversationContext, FlowState
from whatsapp_service.parser.intent_parser import ParsedIntent
from whatsapp_service.erp.bridge import ERPBridge
from whatsapp_service.erp.events import WAEventEmitter

if TYPE_CHECKING:
    from whatsapp_service.erp.business_orchestrator import BusinessOrchestrator


class FlowResult:
    """Resultado de procesar un paso del flow."""
    def __init__(self, new_state: FlowState = FlowState.IDLE,
                 handled: bool = True):
        self.new_state = new_state
        self.handled = handled


class BaseFlow:
    """
    Clase base para todos los flows.

    FASE WA: agrega el orquestador como opcional para no romper flows
    existentes que no lo usen.

    SDLC-WA-006: el motor de recordatorios (`state/reminder_engine.py`) se
    retiró. Nadie lo instanciaba, sus eventos no tenían consumidor y su tabla
    INTEGER chocaba con `wa_reminder_queue.id TEXT` del ERP.
    """

    def __init__(self, erp: ERPBridge, events: WAEventEmitter,
                 orchestrator: Optional["BusinessOrchestrator"] = None):
        self.erp = erp
        self.events = events
        self.orchestrator = orchestrator    # BusinessOrchestrator (opcional)

    async def handle(self, ctx: ConversationContext,
                     intent: ParsedIntent) -> FlowResult:
        raise NotImplementedError
