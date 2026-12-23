"""Serveur MCP « gitops » : des outils pour enquêter sur une application Argo CD, tous en LECTURE SEULE.

Son compte Kubernetes (mcp-lecture) ne peut que lire, et il lit Git sans compte : même détourné, il ne peut rien changer."""
import functools
import json
import os

import httpx
from kubernetes.client import ApiException
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations

from app import argocd
from app.gitea import Gitea

HOTES = [h for h in os.environ.get("MCP_HOTES_AUTORISES", "mcp:8080,localhost:*,127.0.0.1:*").split(",") if h]
mcp = FastMCP("gitops", host="0.0.0.0", port=int(os.environ.get("PORT", "8080")), stateless_http=True,
              instructions="Outils pour enquêter sur une application Argo CD. Commencez par decrire_application.",
              transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=True, allowed_hosts=HOTES,
                                                           allowed_origins=[f"http://{h}" for h in HOTES]))
LECTURE = ToolAnnotations(readOnlyHint=True, openWorldHint=False)


def outil(f):
    """Un outil MCP : la réponse part en JSON compact, et une erreur devient un message que le modèle comprend."""
    @functools.wraps(f)
    def enveloppe(*a, **k) -> str:
        try:
            r = f(*a, **k)
        except ApiException as e:
            return f"Kubernetes répond {e.status} ({e.reason}) : nom introuvable, ou accès refusé au compte de lecture"
        except httpx.HTTPStatusError as e:
            return f"Gitea répond {e.response.status_code} : commit ou fichier introuvable"
        except (httpx.HTTPError, ValueError) as e:
            return f"{type(e).__name__} : {e}"
        return r if isinstance(r, str) else json.dumps(r, ensure_ascii=False, default=str)
    return mcp.tool(annotations=LECTURE)(enveloppe)


@outil
def lister_applications() -> str:
    """Toutes les applications, avec leur synchronisation et leur santé."""
    return [{k: r[k] for k in ("application", "synchronisation", "sante")} for r in map(argocd.resume, argocd.applications())]


@outil
def decrire_application(application: str) -> str:
    """Une application Argo CD : synchronisation, santé, message de la dernière opération, erreurs, et chaque ressource."""
    return argocd.resume(argocd.application(application))


@outil
def comparer_git_et_cluster(application: str) -> str:
    """Les champs dont la valeur dans le cluster n'est pas celle écrite dans Git : {champ, git, cluster}.
    Pour une dérive, c'est la preuve de ce qui a été modifié à la main."""
    return argocd.comparer(argocd.application(application), Gitea()) or "aucune différence : le cluster est comme dans Git"


@outil
def historique_git(application: str, nombre: int = 5) -> str:
    """Les derniers commits de l'application : numéro, auteur, date, message, fichiers changés. Du plus récent au plus ancien."""
    return [{k: v for k, v in c.items() if k not in ("parent", "ajoutes")} for c in Gitea().commits(argocd.chemin(argocd.application(application)), max(1, nombre))]


@outil
def lire_commit(commit: str) -> str:
    """Ce qu'un commit a changé, ligne par ligne (- avant, + après). commit : un numéro lu dans historique_git."""
    return Gitea().diff(commit)[:6000]


@outil
def lire_fichier_git(chemin: str) -> str:
    """Le contenu actuel d'un fichier du dépôt, par exemple apps/boutique/deployment.yaml."""
    f = Gitea().fichier(chemin)
    return f["texte"][:6000] if f else f"{chemin} n'existe pas dans la branche main"


def _pods(application: str) -> list:
    argocd.application(application)            # vérifie que l'application fait partie du lab
    return argocd.k8s().CoreV1Api().list_namespaced_pod(argocd.NS_DEMO, label_selector=f"app={application}").items


@outil
def decrire_pods(application: str) -> str:
    """Les pods de l'application : phase, image, prêt ou non, redémarrages, raison du blocage, code de sortie."""
    sortie = []
    for p in _pods(application):
        for s in p.status.container_statuses or []:
            attente, arret = s.state.waiting if s.state else None, (s.last_state.terminated if s.last_state else None) or (s.state.terminated if s.state else None)
            sortie.append({"pod": p.metadata.name, "phase": p.status.phase, "image": s.image, "pret": s.ready, "redemarrages": s.restart_count,
                           **({"bloque": f"{attente.reason} : {(attente.message or '')[:300]}"} if attente else {}),
                           **({"code_de_sortie": arret.exit_code, "raison": arret.reason} if arret else {})})
        if not p.status.container_statuses:
            sortie.append({"pod": p.metadata.name, "phase": p.status.phase, "raison": "; ".join(c.message or "" for c in p.status.conditions or [] if c.status == "False")[:300]})
    return sortie or "aucun pod"


@outil
def logs_pod(application: str, lignes: int = 40) -> str:
    """Les dernières lignes de log du pod en difficulté (à défaut, du plus récent). Après un redémarrage, le log d'avant l'arrêt."""
    pods = _pods(application)
    if not pods:
        return "aucun pod"
    def ennui(p):
        s = (p.status.container_statuses or [None])[0]
        return (not (s and s.ready), s.restart_count if s else 0, str(p.metadata.creation_timestamp))
    pod = max(pods, key=ennui)
    s = (pod.status.container_statuses or [None])[0]
    arrete = bool(s and s.restart_count and not s.ready)
    texte = argocd.k8s().CoreV1Api().read_namespaced_pod_log(pod.metadata.name, argocd.NS_DEMO, tail_lines=max(1, min(int(lignes), 100)), previous=arrete)
    return f"pod {pod.metadata.name}{' (avant le dernier redémarrage)' if arrete else ''} :\n{texte or 'log vide'}"


@outil
def evenements(application: str) -> str:
    """Les derniers événements Kubernetes de l'application : image introuvable, sonde en échec, quota dépassé…"""
    argocd.application(application)
    ev = [e for e in argocd.k8s().CoreV1Api().list_namespaced_event(argocd.NS_DEMO).items if (e.involved_object.name or "").startswith(application)]
    ev.sort(key=lambda e: str(e.last_timestamp or e.event_time or e.metadata.creation_timestamp))
    return [{"type": e.type, "objet": f"{e.involved_object.kind}/{e.involved_object.name}", "raison": e.reason, "message": (e.message or "")[:300], "fois": e.count or 1}
            for e in ev[-15:]] or "aucun événement"


if __name__ == "__main__":
    mcp.run(transport="streamable-http")
