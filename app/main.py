"""L'agent : il surveille, analyse, propose, et n'agit qu'avec l'accord d'un humain."""
import contextlib
import logging
import pathlib
import secrets
import threading
import time

from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException
from fastapi.responses import HTMLResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from pydantic import BaseModel, Field

from . import analyse, config, domaine, enquete, mail, runbooks, store

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)
log = logging.getLogger("agent")
_analyses = threading.Semaphore(1)         # une analyse à la fois : le modèle est souvent partagé
_arret = threading.Event()


# ---------------------------------------------------------------- la veille et le traitement

def traiter(inc: store.Incident) -> None:
    with _analyses:
        def suivre(a):
            inc.analyse = a
            store.sauver(inc)
        try:
            inc.analyse = analyse.analyser(inc.alerte, config.reglages(), suivre)
        except Exception as e:
            log.exception("analyse impossible")
            inc.analyse = {**inc.analyse, "erreur": f"{type(e).__name__} : {e}"}
    a, d = inc.analyse, inc.analyse.get("diagnostic") or {}
    for r in a.get("remarques", []):
        inc.noter("repli", r)
    inc.noter("diagnostic", f"{d.get('action', 'erreur')} ({a.get('duree_s', '?')} s)" if d else a.get("erreur", ""))
    if a.get("refus"):
        inc.noter("refusee_par_le_code", a["refus"])
    if (actuel := store.lire(inc.id)) and actuel.etat == "resolu":        # réparé pendant l'analyse
        inc.etat, inc.fin = "resolu", actuel.fin
        inc.noter("resolu", "réparé pendant l'analyse")
        return
    inc.etat = "ouvert"
    inc.noter("email", mail.envoyer(inc))


def passage() -> None:
    """Un tour de veille : ouvrir les nouvelles pannes, fermer celles qui sont réparées."""
    pannes, saines = domaine.scruter()
    for p in pannes:
        inc = store.ouvert(p["cle"])
        if inc and inc.signature == p["signature"]:
            continue
        if inc:                                                           # la panne a changé : l'ancien incident est remplacé
            inc.etat, inc.fin = "resolu", time.time()
            inc.noter("remplace", "une nouvelle panne remplace celle-ci")
        inc = store.Incident(cle=p["cle"], titre=p["titre"], alerte={"titre": p["titre"], **p["alerte"]}, signature=p["signature"])
        inc.noter("detecte", p["titre"])
        threading.Thread(target=traiter, args=(inc,), daemon=True).start()
    for cle in saines:
        if inc := store.ouvert(cle):
            inc.etat, inc.fin = "resolu", time.time()
            inc.noter("resolu", "la veille ne voit plus la panne")


def veiller() -> None:
    while not _arret.is_set():
        try:
            passage()
            store.ecrire_valeur("veille", f"ok|{time.time()}")
        except Exception as e:
            log.warning("veille : %s", e)
            store.ecrire_valeur("veille", f"{type(e).__name__} : {str(e)[:200]}|{time.time()}")
        _arret.wait(config.VEILLE_S)


@contextlib.asynccontextmanager
async def vie(_app):
    for inc in store.lister():
        if inc.etat == "en_analyse":                                      # l'agent a redémarré au milieu d'une analyse
            threading.Thread(target=traiter, args=(inc,), daemon=True).start()
    if config.VEILLE_S > 0:
        threading.Thread(target=veiller, daemon=True).start()
    yield
    _arret.set()


app = FastAPI(title=domaine.NOM, lifespan=vie)
_basic = HTTPBasic(realm="agent")


def equipe(c: HTTPBasicCredentials = Depends(_basic)) -> str:
    ok = config.MOT_DE_PASSE and secrets.compare_digest(c.password.encode(), config.MOT_DE_PASSE.encode()) and c.username == "equipe"
    if not ok:
        raise HTTPException(401, "identifiants refusés (utilisateur : equipe)", {"WWW-Authenticate": "Basic"})
    return c.username


def _incident(id_: str) -> store.Incident:
    if inc := store.lire(id_):
        return inc
    raise HTTPException(404, "incident inconnu")


# ---------------------------------------------------------------- la page web et son API

@app.get("/sante")
def sante() -> dict:
    return {"etat": "ok"}


@app.get("/", response_class=HTMLResponse)
def page(_: str = Depends(equipe)) -> str:
    return (pathlib.Path(__file__).parent / "static/index.html").read_text(encoding="utf-8")


def _essai(f) -> dict:
    try:
        return {"ok": True, "detail": f()}
    except Exception as e:
        return {"ok": False, "detail": enquete.cause(e)}


@app.get("/api/etat")
def etat(_: str = Depends(equipe)) -> dict:
    veille = store.lire_valeur("veille") or "en attente|0"
    return {"nom": domaine.NOM, "objet": domaine.OBJET, "actions": domaine.ACTIONS, "niveaux": config.NIVEAUX, "reglages": config.reglages(),
            "veille": {"ok": veille.startswith("ok"), "detail": veille.split("|")[0]}, "liens": domaine.LIENS}


@app.get("/api/composants")
def composants(_: str = Depends(equipe)) -> dict:
    """Ce qu'il faut pour chaque niveau, essayé pour de vrai."""
    import asyncio

    async def outils():
        async with asyncio.timeout(10), enquete.session() as s:
            return ", ".join(sorted(t.name for t in await enquete.outils_en_lecture(s)))
    return {"1": _essai(domaine.verifier_source), "2": _essai(lambda: asyncio.run(outils())),
            "3": _essai(lambda: f"{runbooks.compter()} morceaux indexés")}


class Reglages(BaseModel):
    niveau: int | None = Field(None, ge=1, le=3)
    llm_api: str | None = Field(None, pattern="^(ollama|openai)$")
    llm_url: str | None = Field(None, pattern=r"^https?://\S+$", max_length=300)
    modele: str | None = Field(None, min_length=1, max_length=120)
    temperature: float | None = Field(None, ge=0, le=1)
    consignes: str | None = Field(None, max_length=4000)
    tours: int | None = Field(None, ge=2, le=15)
    extraits: int | None = Field(None, ge=1, le=6)


@app.put("/api/reglages")
def changer(r: Reglages, _: str = Depends(equipe)) -> dict:
    return config.enregistrer(r.model_dump(exclude_none=True))


@app.get("/api/incidents")
def incidents(_: str = Depends(equipe)) -> list[dict]:
    return [{"id": i.id, "cle": i.cle, "titre": i.titre, "etat": i.etat, "debut": i.debut, "fin": i.fin, "niveau": i.analyse.get("niveau"),
             "cause": (i.analyse.get("diagnostic") or {}).get("cause", ""), "action": (i.analyse.get("diagnostic") or {}).get("action", "")}
            for i in store.lister()]


@app.get("/api/incidents/{id_}")
def incident(id_: str, _: str = Depends(equipe)) -> dict:
    return _incident(id_).__dict__


class Decision(BaseModel):
    approuver: bool
    raison: str = Field("", max_length=300)


@app.post("/api/incidents/{id_}/decision")
def decider(id_: str, d: Decision, qui: str = Depends(equipe)) -> dict:
    """L'accord humain. Les garde-fous sont revérifiés ici : la situation a pu changer depuis le diagnostic."""
    inc = _incident(id_)
    diag = inc.analyse.get("diagnostic") or {}
    if inc.etat != "ouvert":
        raise HTTPException(409, f"incident « {inc.etat} » : il n'attend plus de décision")
    if not d.approuver:
        inc.noter("refusee", f"par {qui} : {d.raison or 'sans raison'}")
        return {"message": "refus noté"}
    if diag.get("action", "aucune") == "aucune":
        raise HTTPException(409, "aucune action à appliquer")
    faits = domaine.collecter(inc.alerte)
    if refus := domaine.valider(diag["action"], diag["parametres"], faits):
        inc.noter("refusee_par_le_code", refus)
        raise HTTPException(409, f"refusé par les garde-fous : {refus}")
    try:
        message = domaine.executer(diag["action"], diag["parametres"], faits, diag)
    except Exception as e:
        inc.noter("echec_action", str(e)[:300])
        raise HTTPException(502, f"action impossible : {str(e)[:300]}")
    inc.etat = "action_appliquee"
    inc.noter("action_appliquee", f"{message} (accord : {qui})")
    return {"message": message}


@app.post("/api/incidents/{id_}/comparer")
def comparer(id_: str, taches: BackgroundTasks, _: str = Depends(equipe)) -> dict:
    """Rejoue l'analyse aux trois niveaux, sans rien appliquer."""
    inc = _incident(id_)

    def travail():
        for n in (1, 2, 3):
            with _analyses:
                try:
                    a = analyse.analyser(inc.alerte, {**config.reglages(), "niveau": n})
                except Exception as e:
                    a = {"niveau": n, "erreur": f"{type(e).__name__} : {e}"}
            frais = _incident(id_)
            frais.comparaison[str(n)] = a
            store.sauver(frais)
    inc.comparaison = {}
    store.sauver(inc)
    taches.add_task(travail)
    return {"message": "comparaison lancée"}


class Avis(BaseModel):
    note: int = Field(ge=-1, le=1)


@app.post("/api/incidents/{id_}/avis")
def avis(id_: str, a: Avis, qui: str = Depends(equipe)) -> dict:
    inc = _incident(id_)
    inc.avis = a.note
    inc.noter("avis", f"{'juste' if a.note > 0 else 'faux'} (par {qui})")
    return {"message": "avis enregistré"}
