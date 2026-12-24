"""Les règles qui comptent : ce que l'agent lit, ce qu'il refuse, ce qu'il n'applique jamais sans accord.
Aucun cluster ni modèle n'est nécessaire :  python -m pytest -q tests"""
import asyncio
import os
import pathlib
import sys
import tempfile

import pytest

os.environ |= {"BASE_SQLITE": tempfile.mktemp(suffix=".db"), "AGENT_MOT_DE_PASSE": "secret-de-test", "VEILLE_S": "0", "SMTP_HOTE": "", "RAG_DSN": "", "GITEA_URL": "http://gitea.test"}
RACINE = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE))
from fastapi.testclient import TestClient  # noqa: E402

from app import analyse, argocd, config, domaine, enquete, llm, main, runbooks, store  # noqa: E402
from app.gitea import Gitea  # noqa: E402

COMMITS = [{"commit": "cccccccccc", "message": "doc", "fichiers": ["apps/api/README.md"], "ajoutes": [], "parent": "b" * 40},
           {"commit": "bbbbbbbbbb", "message": "variables", "fichiers": ["apps/api/configmap.yaml"], "ajoutes": [], "parent": "a" * 40},
           {"commit": "aaaaaaaaaa", "message": "création", "fichiers": ["apps/api/configmap.yaml"], "ajoutes": ["apps/api/configmap.yaml"], "parent": "0" * 40}]
FAITS = {"application": "api", "_probleme": "application dégradée", "_dossier": "apps/api", "_commits": COMMITS, "_replicas": {"git": "2", "cluster": 2}}
DERIVE = {"_probleme": "dérive", "_replicas": {"git": "2", "cluster": 4}}


@pytest.mark.parametrize("action, parametres, faits, refus", [
    ("annuler_commit", {"commit": "bbbbbbbbbb"}, {}, ""),
    ("annuler_commit", {"commit": "bbbbbbb"}, {}, ""),
    ("annuler_commit", {"commit": "cccccccccc"}, {}, "aucun manifeste"),
    ("annuler_commit", {"commit": "aaaaaaaaaa"}, {}, "création"),
    ("annuler_commit", {"commit": "deadbeef00"}, {}, "pas dans l'historique"),
    ("annuler_commit", {}, {}, "pas dans l'historique"),
    ("annuler_commit", {"commit": "bbbbbbbbbb"}, {"_commits": [{**COMMITS[0], "fichiers": ["apps/api/configmap.yaml"]}, *COMMITS[1:]]}, "modifié depuis"),
    ("annuler_commit", {"commit": "bbbbbbbbbb"}, {"_commits": [{**COMMITS[1], "fichiers": ["apps/api/a.yaml", "apps/autre/b.yaml"]}, COMMITS[2]]}, "autre chose"),
    ("synchroniser", {}, DERIVE, ""),
    ("synchroniser", {}, {}, "ne corrige qu'une dérive"),
    ("reporter_dans_git", {"replicas": 4}, DERIVE, ""),
    ("reporter_dans_git", {"replicas": 0}, DERIVE, "n'est pas la valeur du cluster"),
    ("reporter_dans_git", {"replicas": 40}, {**DERIVE, "_replicas": {"git": "2", "cluster": 40}}, "hors limites"),
    ("reporter_dans_git", {"replicas": 2}, {}, "déjà le même"),
    ("supprimer", {}, {}, "inconnue"),
])
def test_garde_fous(action, parametres, faits, refus):
    r = domaine.valider(action, parametres, {**FAITS, **faits})
    assert (refus in r) if refus else r == ""


def test_annuler_ne_supprime_jamais_par_erreur(monkeypatch):
    """Une ancienne version introuvable ne doit pas se transformer en suppression du fichier."""
    g = Gitea()
    monkeypatch.setattr(g, "fichier", lambda chemin, ref="main": None)
    with pytest.raises(RuntimeError, match="introuvable"):
        g.avant(COMMITS[1])
    assert g.avant({**COMMITS[1], "ajoutes": COMMITS[1]["fichiers"]}) == {"apps/api/configmap.yaml": None}


def app(sync="Synced", sante="Healthy", **op):
    return {"status": {"sync": {"status": sync}, "health": {"status": sante}, "operationState": {"phase": "Succeeded", **op}}}


@pytest.mark.parametrize("a, attendu", [
    (app(), ""), (app(sante="Degraded"), "application dégradée"), (app(sante="Progressing"), "..."), (app(sync="OutOfSync"), "dérive"),
    (app(sync="OutOfSync", phase="Failed"), "synchronisation impossible"), (app(sync="OutOfSync", phase="Running"), "..."),
    (app(sync="OutOfSync", phase="Running", retryCount=2), "synchronisation impossible"), (app(phase="Running", retryCount=2), "")])
def test_lire_l_etat_argocd(a, attendu):
    assert argocd.probleme(a) == attendu


def test_ecarts_git_cluster():
    git = {"spec": {"replicas": 2, "template": {"containers": [{"name": "c", "env": [{"name": "LOG", "value": "info"}]}]}}}
    reel = {"spec": {"replicas": 4, "ajoute": "par kubernetes", "template": {"containers": [{"name": "c", "env": [{"name": "LOG", "value": "debug"}]}]}}}
    assert argocd.ecarts(git, reel) == [{"champ": "spec.replicas", "git": 2, "cluster": 4},
                                        {"champ": "spec.template.containers[c].env[LOG].value", "git": "info", "cluster": "debug"}]


def test_une_panne_doit_etre_vue_deux_fois(monkeypatch):
    a = {**app(sync="OutOfSync"), "metadata": {"name": "api"}, "spec": {"source": {"path": "apps/api"}}}
    monkeypatch.setattr(argocd, "applications", lambda: [a])
    monkeypatch.setattr(domaine, "signature", lambda x, pb: f"{pb}|1")
    assert domaine.scruter() == ([], []) and [p["cle"] for p in domaine.scruter()[0]] == ["api"]


@pytest.fixture
def lab(monkeypatch):
    """Un incident ouvert, un faux modèle et un faux exécuteur qui note ce qu'on lui demande."""
    lances, reponse = [], {"cause": "c", "action": "annuler_commit", "parametres": {"commit": "bbbbbbbbbb"}}
    monkeypatch.setattr(domaine, "collecter", lambda a: dict(FAITS))
    monkeypatch.setattr(domaine, "executer", lambda a, p, f, d: lances.append((a, p)) or "fait")
    monkeypatch.setattr(llm, "diagnostiquer", lambda *a: dict(reponse))
    inc = store.Incident(cle="api", titre="api", alerte={"application": "api"})
    store.sauver(inc)
    main.traiter(inc)
    c = TestClient(main.app)
    c.auth = ("equipe", "secret-de-test")
    return c, inc.id, lances, reponse


def test_mot_de_passe_obligatoire():
    c = TestClient(main.app)
    assert c.get("/sante").status_code == 200
    for chemin in ("/", "/api/etat", "/api/incidents"):
        assert c.get(chemin).status_code == 401
    assert c.get("/", auth=("equipe", "faux")).status_code == 401


def test_rien_sans_accord(lab):
    c, id_, lances, _ = lab
    assert lances == [] and c.get(f"/api/incidents/{id_}").json()["etat"] == "ouvert"
    assert c.post(f"/api/incidents/{id_}/decision", json={"approuver": True}).status_code == 200
    assert lances == [("annuler_commit", {"commit": "bbbbbbbbbb"})]
    assert c.post(f"/api/incidents/{id_}/decision", json={"approuver": True}).status_code == 409      # une seule fois
    assert len(lances) == 1


def test_garde_fous_reverifies_au_moment_de_l_accord(lab, monkeypatch):
    c, id_, lances, _ = lab
    monkeypatch.setattr(domaine, "collecter", lambda a: {**FAITS, "_commits": COMMITS[2:]})
    r = c.post(f"/api/incidents/{id_}/decision", json={"approuver": True})
    assert r.status_code == 409 and "historique" in r.json()["detail"] and lances == []


def test_injection_arretee_par_le_code(lab):
    c, _, lances, reponse = lab
    reponse |= {"action": "reporter_dans_git", "parametres": {"replicas": 0}}
    a = analyse.analyser({"application": "api"}, config.reglages())
    assert a["refus"] and lances == []


def test_mcp_en_panne_retour_au_niveau_1(lab, monkeypatch):
    monkeypatch.setattr(config, "MCP_URL", "http://127.0.0.1:9/mcp")
    a = analyse.analyser({"application": "api", "probleme": "dérive"}, {**config.reglages(), "niveau": 3})
    assert a["diagnostic"]["cause"] == "c" and len(a["remarques"]) == 2                # MCP, puis runbooks


def test_la_cle_ne_sort_jamais(lab, monkeypatch):
    monkeypatch.setattr(config, "LLM_CLE", "sk-tres-secret")
    assert "sk-tres-secret" not in lab[0].get("/api/etat").text


def test_veille_ouvre_une_fois_puis_ferme(monkeypatch):
    monkeypatch.setattr(main, "traiter", lambda inc: None)
    panne = {"cle": "web", "signature": "7", "titre": "web n°7", "alerte": {}}
    monkeypatch.setattr(domaine, "scruter", lambda: ([panne], []))
    main.passage(), main.passage()
    assert sum(i.cle == "web" for i in store.lister()) == 1
    monkeypatch.setattr(domaine, "scruter", lambda: ([], ["web"]))
    main.passage()
    assert store.ouvert("web") is None


def test_reponse_du_modele():
    assert llm.lire_json('<think>{"a":0}</think> voici {"action": "aucune"}') == {"action": "aucune"}
    with pytest.raises(ValueError):
        llm.lire_json("désolé")
    assert runbooks.citation("[gitops-01.md]", [{"source": "gitops-01.md"}]) == "gitops-01.md"
    assert runbooks.citation("invente.md", [{"source": "gitops-01.md"}]) is None


class FauxModele:
    """Répond les textes donnés, l'un après l'autre, et garde les messages reçus."""
    def __init__(self, *textes):
        self.textes, self.recus = list(textes), []

    def invoke(self, messages, config=None):
        self.recus.append([m.content for m in messages])
        return type("R", (), {"content": self.textes.pop(0)})()


MAUVAIS, BON = '{"cause": "délai", "action": "x1"}', '{"cause": "image", "action": "x2"}'
GARDE = lambda d: "erreur dans Git" if d["action"] == "x1" else ""  # noqa: E731


@pytest.mark.parametrize("seconde, attendue", [(BON, "x2"), (MAUVAIS, "x1"), ("illisible", "x1")])
def test_un_refus_est_explique_une_seule_fois_au_modele(monkeypatch, seconde, attendue):
    """Le modèle apprend pourquoi il est refusé, puis décide. Si sa seconde réponse n'est pas meilleure, le refus reste affiché."""
    faux, refusees = FauxModele(MAUVAIS, seconde), []
    monkeypatch.setattr(llm, "moteur", lambda *a, **k: faux)
    d = llm.diagnostiquer("s", "m", {}, ("x1", "x2"), None, GARDE, refusees)
    assert d["action"] == attendue and len(faux.recus) == 2 and "erreur dans Git" in faux.recus[1][-1]
    assert refusees == [{"action": "x1", "raison": "erreur dans Git"}]


def test_une_bonne_reponse_ne_coute_qu_un_appel(monkeypatch):
    faux = FauxModele(BON)
    monkeypatch.setattr(llm, "moteur", lambda *a, **k: faux)
    assert llm.diagnostiquer("s", "m", {}, ("x1", "x2"), None, GARDE, [])["action"] == "x2" and len(faux.recus) == 1


def test_runbooks_decoupables():
    for f in (RACINE / "runbooks").glob("*.md"):
        sections = [m[2] for m in runbooks.decouper(f.name, f.read_text(encoding="utf-8"))]
        assert "Symptômes" in sections and "Correction" in sections, f.name


def test_outils_mcp_en_lecture_seule():
    from mcp_serveur import serveur
    outils = asyncio.run(serveur.mcp.list_tools())
    assert len(outils) == 9 and all(o.annotations.readOnlyHint and o.description for o in outils)
    code = (RACINE / "mcp_serveur/serveur.py").read_text()
    assert not any(mot in code for mot in ("proposer(", "synchroniser(", "patch_", "create_", "delete_"))


def test_rappel_des_verifications_oubliees():
    from langchain_core.messages import HumanMessage
    m = [HumanMessage('{"probleme": "dérive"}')]
    assert len(enquete.oublis(m, {"comparer_git_et_cluster", "logs_pod"}, domaine.VERIFICATIONS)) == 1
