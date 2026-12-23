"""Les incidents, dans une base SQLite : une ligne JSON par incident."""
import json
import sqlite3
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field

from . import config

_verrou = threading.Lock()


@dataclass
class Incident:
    cle: str                          # ce qui est en panne : un job, une application
    titre: str
    alerte: dict                      # ce que l'agent sait au départ
    signature: str = ""               # change quand la panne change : même clé + même signature = même incident
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:10])
    etat: str = "en_analyse"          # en_analyse → ouvert → action_appliquee → resolu
    debut: float = field(default_factory=time.time)
    fin: float = 0
    analyse: dict = field(default_factory=dict)       # voir analyse.analyser
    comparaison: dict = field(default_factory=dict)   # {"1": analyse, "2": …, "3": …}
    chronologie: list = field(default_factory=list)
    avis: int = 0

    def noter(self, etape: str, detail: str = "") -> None:
        self.chronologie.append({"t": time.time(), "etape": etape, "detail": detail})
        sauver(self)


def _cnx() -> sqlite3.Connection:
    c = sqlite3.connect(config.BASE, timeout=20)
    c.execute("CREATE TABLE IF NOT EXISTS incidents (id TEXT PRIMARY KEY, cle TEXT, etat TEXT, debut REAL, contenu TEXT)")
    c.execute("CREATE TABLE IF NOT EXISTS valeurs (nom TEXT PRIMARY KEY, valeur TEXT)")
    return c


def sauver(i: Incident) -> None:
    with _verrou, _cnx() as c:
        c.execute("REPLACE INTO incidents VALUES (?,?,?,?,?)", (i.id, i.cle, i.etat, i.debut, json.dumps(asdict(i), ensure_ascii=False, default=str)))


def lire(id_: str) -> Incident | None:
    with _verrou, _cnx() as c:
        l = c.execute("SELECT contenu FROM incidents WHERE id = ?", (id_,)).fetchone()
    return Incident(**json.loads(l[0])) if l else None


def lister(limite: int = 50) -> list[Incident]:
    with _verrou, _cnx() as c:
        lignes = c.execute("SELECT contenu FROM incidents ORDER BY debut DESC LIMIT ?", (limite,)).fetchall()
    return [Incident(**json.loads(l[0])) for l in lignes]


def ouvert(cle: str) -> Incident | None:
    """L'incident en cours pour cette clé, s'il y en a un."""
    with _verrou, _cnx() as c:
        l = c.execute("SELECT contenu FROM incidents WHERE cle = ? AND etat != 'resolu' ORDER BY debut DESC LIMIT 1", (cle,)).fetchone()
    return Incident(**json.loads(l[0])) if l else None


def lire_valeur(nom: str) -> str:
    with _verrou, _cnx() as c:
        l = c.execute("SELECT valeur FROM valeurs WHERE nom = ?", (nom,)).fetchone()
    return l[0] if l else ""


def ecrire_valeur(nom: str, valeur: str) -> None:
    with _verrou, _cnx() as c:
        c.execute("REPLACE INTO valeurs VALUES (?,?)", (nom, valeur))
