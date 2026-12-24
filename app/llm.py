"""Le modèle de langage : le même moteur pour le diagnostic (niveau 1) et pour l'enquête (niveaux 2 et 3)."""
import json
import re

from . import config


def moteur(r: dict, json_seul: bool = False):
    if r["llm_api"] == "openai":
        from langchain_openai import ChatOpenAI
        # GPT-5.6 et GPT-6 raisonnent par défaut et refusent alors la température et les outils : on coupe le raisonnement
        options = {"reasoning_effort": "none"} if re.search(r"(^|/)gpt-(5\.6|6)", r["modele"]) else {}
        if json_seul:
            options["model_kwargs"] = {"response_format": {"type": "json_object"}}
        return ChatOpenAI(model=r["modele"], temperature=float(r["temperature"]), base_url=f"{r['llm_url'].rstrip('/').removesuffix('/v1')}/v1",
                          api_key=config.LLM_CLE or "aucune", timeout=config.LLM_TIMEOUT_S, max_retries=1, use_responses_api=False, **options)
    from langchain_ollama import ChatOllama
    # num_ctx : au-delà de son contexte, Ollama coupe le message sans prévenir
    return ChatOllama(model=r["modele"], temperature=float(r["temperature"]), base_url=r["llm_url"], num_ctx=8192,
                      client_kwargs={"timeout": config.LLM_TIMEOUT_S}, **({"format": "json"} if json_seul else {}))


def texte_de(contenu) -> str:
    if isinstance(contenu, str):
        return contenu
    return "\n".join(b.get("text", "") if isinstance(b, dict) else str(b) for b in contenu or [])


def lire_json(texte: str) -> dict:
    """Le dernier objet JSON de la réponse : certains modèles écrivent leur réflexion avant."""
    texte = re.sub(r"<(reasoning|think)>.*?</\1>", "", texte, flags=re.S)
    trouve, i = None, 0
    while (i := texte.find("{", i)) != -1:
        try:
            objet, fin = json.JSONDecoder(strict=False).raw_decode(texte[i:])
        except json.JSONDecodeError:
            i += 1
            continue
        if isinstance(objet, dict):
            trouve = objet
        i += fin
    if trouve is None:
        raise ValueError("la réponse du modèle ne contient pas de JSON")
    return trouve


def diagnostiquer(systeme: str, message: str, r: dict, actions, rappels: list | None = None, controler=None, refusees: list | None = None) -> dict:
    """Un diagnostic structuré. Une réponse inutilisable, ou une action refusée par les garde-fous, est renvoyée UNE fois au modèle avec la raison.

    controler(diagnostic) : les garde-fous, renvoient la raison du refus ou une chaîne vide. refusees : reçoit la première proposition refusée."""
    from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
    premier, messages, m = None, [SystemMessage(systeme), HumanMessage(message)], moteur(r, json_seul=True)
    for essai in (1, 2):
        texte = texte_de(m.invoke(messages, config={"callbacks": rappels or [], "run_name": "diagnostic"}).content)
        try:
            d = lire_json(texte)
            if d.get("action") not in actions:
                raise ValueError(f"action « {d.get('action')} » inconnue ; valeurs permises : {list(actions)}")
            if not str(d.get("cause") or "").strip():
                raise ValueError("le champ « cause » est vide")
            d["parametres"] = d["parametres"] if isinstance(d.get("parametres"), dict) else {}
            if essai == 1 and controler and (refus := controler(d)):
                premier = d
                if refusees is not None:
                    refusees.append({"action": d["action"], "raison": refus})
                messages += [AIMessage(texte), HumanMessage(f"Action « {d['action']} » refusée par les garde-fous : {refus}. Relis les FAITS : ta cause est-elle prouvée, "
                                                            "ou est-ce seulement un effet ? Renvoie le JSON complet, avec une autre action ou d'autres paramètres. « aucune » si rien ne convient.")]
                continue
            return d
        except ValueError as e:
            if essai == 2:
                if premier:                     # la seconde réponse est illisible : on garde la première, avec son refus
                    return premier
                raise
            messages += [AIMessage(texte), HumanMessage(f"Réponse refusée : {e}. Renvoie uniquement le JSON corrigé.")]
