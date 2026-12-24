"""Le déroulé d'une analyse. C'est ici qu'on voit la différence entre les trois niveaux :

    niveau 1   le CODE choisit les faits                       → modèle → garde-fous
    niveau 2   le MODÈLE cherche les faits avec les outils MCP → modèle → garde-fous
    niveau 3   comme le 2, plus les RUNBOOKS de l'équipe       → modèle → garde-fous
"""
import json
import time

from . import config, domaine, enquete, llm, runbooks, suivi


def prompt_systeme(r: dict) -> str:
    consignes = str(r["consignes"]).strip()
    return domaine.SYSTEME + (f"\nConsignes de l'équipe, à appliquer en priorité :\n{consignes}" if consignes else "")


def analyser(alerte: dict, r: dict, suivre=lambda a: None) -> dict:
    """suivre(analyse) est appelée à chaque progrès : la page web l'affiche en direct."""
    niveau, debut = int(r["niveau"]), time.time()
    a = {"niveau": niveau, "modele": r["modele"], "remarques": [], "runbooks": [], "enquete": {}, "diagnostic": {}, "refus": ""}
    with suivi.trace(alerte.get("titre", "incident"), alerte, niveau) as (rappels, conclure):
        # Le code lit toujours ces faits : au niveau 1 ils vont au modèle, aux niveaux 2 et 3 seuls les garde-fous s'en servent.
        faits = a["faits"] = domaine.collecter(alerte)
        lu = json.dumps(domaine.faits_pour_le_modele(faits), ensure_ascii=False, indent=1, default=str)
        if niveau >= 2:
            def progres(evenements):
                a["enquete"] = {"evenements": evenements}
                suivre(a)
            try:
                methode = domaine.METHODE + (f"\n\nConsignes de l'équipe :\n{r['consignes']}" if str(r["consignes"]).strip() else "")
                a["enquete"] = enquete.mener(alerte, methode, domaine.VERIFICATIONS, r, progres, rappels)
                lu = enquete.pour_le_diagnostic(a["enquete"])
            except Exception as e:
                a["remarques"].append(f"enquête MCP impossible, retour aux faits du niveau 1 : {e}")
        message = f"ALERTE :\n{json.dumps(alerte, ensure_ascii=False)}\n\nFAITS :\n{lu}"
        if niveau >= 3:
            try:
                a["question"] = domaine.question(alerte, lu)
                a["runbooks"] = runbooks.chercher(a["question"], int(r["extraits"]))
            except Exception as e:
                a["remarques"].append(f"runbooks indisponibles : {type(e).__name__} : {str(e)[:200]}")
            if a["runbooks"]:
                message += "\n\n" + runbooks.pour_le_prompt(a["runbooks"])
        a["message"], a["systeme"] = message, prompt_systeme(r)
        suivre(a)
        refusees = []

        def controler(d):
            return "" if d["action"] == "aucune" else domaine.valider(d["action"], d["parametres"], faits)
        try:
            d = a["diagnostic"] = llm.diagnostiquer(a["systeme"], message, r, domaine.ACTIONS, rappels, controler, refusees)
            if refusees:
                a["remarques"].append(f"première proposition refusée ({refusees[0]['action']} : {refusees[0]['raison']}) ; le modèle a répondu une seconde fois")
            d["runbook"] = runbooks.citation(d.get("runbook"), a["runbooks"])
            a["refus"] = controler(d)      # le code vérifie et peut faire répondre une fois de plus ; il ne corrige jamais lui-même
        except Exception as e:
            a["erreur"] = f"{type(e).__name__} : {str(e)[:300]}"
        conclure({"diagnostic": a["diagnostic"], "refus": a["refus"], "erreur": a.get("erreur", "")})
    a["duree_s"] = round(time.time() - debut, 1)
    return a
