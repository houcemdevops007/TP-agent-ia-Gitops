"""Langfuse (facultatif) : une trace par analyse, si LANGFUSE_HOST et les deux clés sont définis."""
import contextlib
import logging
import os

log = logging.getLogger("agent")


@contextlib.contextmanager
def trace(nom: str, entree: dict, niveau: int):
    if not (os.environ.get("LANGFUSE_HOST") and os.environ.get("LANGFUSE_PUBLIC_KEY") and os.environ.get("LANGFUSE_SECRET_KEY")):
        yield [], lambda d: None
        return
    with contextlib.ExitStack() as pile:
        rappels, conclure = [], lambda d: None
        try:                                    # Langfuse en panne ne doit jamais empêcher un diagnostic
            from langfuse import get_client, propagate_attributes
            from langfuse.langchain import CallbackHandler
            pile.enter_context(propagate_attributes(trace_name=nom[:200], user_id=os.environ.get("CANDIDAT", "anonyme")[:200], tags=[f"niveau-{niveau}"]))
            racine = pile.enter_context(get_client().start_as_current_observation(name=nom[:200], as_type="agent", input=entree))
            rappels, conclure = [CallbackHandler()], lambda d: racine.update(output=d)
        except Exception as e:
            log.warning("Langfuse indisponible : %s", e)
        yield rappels, conclure
