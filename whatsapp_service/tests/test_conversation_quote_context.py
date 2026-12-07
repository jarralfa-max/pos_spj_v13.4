import sys
from pathlib import Path
sys.path.append(str(Path(__file__).resolve().parents[1]))
from whatsapp_service.state.conversation import ConversationStore
from whatsapp_service.models.context import ConversationContext, FlowState


def test_quote_context_fields_are_persisted(tmp_path):
    # SDLC-WA-048: `tmp_path` y cierre explícito; en Windows el directorio
    # temporal no se podía borrar con la conexión del store abierta.
    store = ConversationStore(db_path=str(tmp_path / "ctx.db"))
    try:
        ctx = ConversationContext(phone="5215512345678")
        ctx.state = FlowState.COTIZACION_CONFIRMACION
        ctx.current_quote_id = 44
        ctx.current_quote_folio = "COT-WA-44"
        store.save(ctx)

        loaded = store.get(ctx.phone)
        assert loaded.current_quote_id == 44
        assert loaded.current_quote_folio == "COT-WA-44"
    finally:
        store.db.close()
