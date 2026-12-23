"""Lire Argo CD et le cluster. Les objets Application sont des ressources Kubernetes : pas besoin de l'API d'Argo CD."""
import os
import re

import yaml

NS_ARGOCD = os.environ.get("NS_ARGOCD", "argocd")
NS_DEMO = os.environ.get("NS_DEMO", "gitops-demo")
_pret = False


def k8s():
    global _pret
    from kubernetes import client
    from kubernetes import config as conf
    if not _pret:
        try:
            conf.load_incluster_config()
        except conf.ConfigException:
            conf.load_kube_config()
        _pret = True
    return client


def nom_valide(nom: str) -> str:
    if not re.fullmatch(r"[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?", nom or ""):
        raise ValueError(f"nom d'application invalide : {nom!r}")
    return nom


def applications() -> list[dict]:
    """Les applications du lab : celles qui déploient dans le namespace de démonstration."""
    tout = k8s().CustomObjectsApi().list_namespaced_custom_object("argoproj.io", "v1alpha1", NS_ARGOCD, "applications")["items"]
    return [a for a in tout if a["spec"]["destination"].get("namespace") == NS_DEMO]


def application(nom: str) -> dict:
    a = k8s().CustomObjectsApi().get_namespaced_custom_object("argoproj.io", "v1alpha1", NS_ARGOCD, "applications", nom_valide(nom))
    if a["spec"]["destination"].get("namespace") != NS_DEMO:
        raise ValueError(f"{nom} ne fait pas partie des applications du lab")
    return a


def synchroniser(nom: str) -> str:
    """Demande une synchronisation : Argo CD remet le cluster comme dans Git."""
    if application(nom).get("operation"):
        raise RuntimeError("une synchronisation est déjà en cours")
    k8s().CustomObjectsApi().patch_namespaced_custom_object("argoproj.io", "v1alpha1", NS_ARGOCD, "applications", nom, {
        "operation": {"initiatedBy": {"username": "agent-ia"}, "sync": {"prune": False}, "info": [{"name": "Raison", "value": "accord donné à l'agent"}]}})
    return f"synchronisation de {nom} demandée à Argo CD"


def chemin(app: dict) -> str:
    return app["spec"]["source"]["path"].strip("/")


def resume(app: dict) -> dict:
    s, op = app.get("status") or {}, (app.get("status") or {}).get("operationState") or {}
    return {"application": app["metadata"]["name"], "synchronisation": (s.get("sync") or {}).get("status", "Unknown"),
            "sante": (s.get("health") or {}).get("status", "Unknown"), "revision": ((s.get("sync") or {}).get("revision") or "")[:10],
            "derniere_operation": {"resultat": op.get("phase", ""), "message": (op.get("message") or "")[:600], "fin": op.get("finishedAt", ""),
                                   "revision": ((op.get("syncResult") or {}).get("revision") or "")[:10]},
            "erreurs": [f"{c['type']} : {c.get('message', '')[:500]}" for c in s.get("conditions") or []],
            "ressources": [{"type": r["kind"], "nom": r["name"], "synchronisation": r.get("status", "")} for r in s.get("resources") or []],
            "deploiement": etat_deploiement(app["metadata"]["name"])}


def etat_deploiement(nom: str) -> dict | None:
    """Argo CD ne garde pas la santé de chaque ressource dans l'objet Application : on la lit sur le Deployment."""
    d = lire_objet("Deployment", nom)
    if d is None:
        return None
    s = d.get("status") or {}
    return {"replicas_demandes": d["spec"].get("replicas"), "replicas_prets": s.get("readyReplicas", 0), "nouveaux_pods": s.get("updatedReplicas", 0),
            "images": [c["image"] for c in d["spec"]["template"]["spec"]["containers"]],
            "conditions": [f"{c['type']}={c['status']} : {c.get('message', '')[:300]}" for c in s.get("conditions") or []]}


def probleme(app: dict) -> str:
    """Ce qui ne va pas, en un mot, ou une chaîne vide. « ... » : trop tôt pour le dire."""
    s = app.get("status") or {}
    op, sync, sante = s.get("operationState") or {}, s.get("sync") or {}, (s.get("health") or {}).get("status")
    sain = sante == "Healthy" and sync.get("status") == "Synced"
    if app.get("operation") or op.get("phase") == "Running":
        if not op.get("retryCount"):
            return "..."
        return "" if sain else "synchronisation impossible"          # Argo CD réessaie : la première tentative a échoué
    if any(c["type"] in ("ComparisonError", "InvalidSpecError", "SyncError") for c in s.get("conditions") or []):
        return "synchronisation impossible"
    if op.get("phase") in ("Failed", "Error") and sync.get("status") != "Synced":
        return "synchronisation impossible"
    if sante == "Degraded":
        return "application dégradée"
    if sync.get("status") == "OutOfSync":
        return "dérive"
    return "" if sain else "..."


# ---------------------------------------------------------------- Git face au cluster

def lire_objet(type_: str, nom: str) -> dict | None:
    c = k8s()
    lire = {"Deployment": c.AppsV1Api().read_namespaced_deployment, "Service": c.CoreV1Api().read_namespaced_service,
            "ConfigMap": c.CoreV1Api().read_namespaced_config_map}.get(type_)
    if lire is None:
        return None
    try:
        return c.ApiClient().sanitize_for_serialization(lire(nom, NS_DEMO))
    except c.ApiException as e:
        if e.status == 404:
            return None
        raise


def ecarts(git, cluster, ou: str = "") -> list[dict]:
    """Chaque valeur écrite dans Git, comparée à la valeur réelle. Ce que Kubernetes ajoute lui-même est ignoré."""
    if isinstance(git, dict):
        d = cluster if isinstance(cluster, dict) else {}
        return [e for k, v in git.items() for e in ecarts(v, d.get(k), f"{ou}.{k}".strip("."))]
    if isinstance(git, list):
        reel = cluster if isinstance(cluster, list) else []
        def pair(i, v):
            if isinstance(v, dict) and "name" in v:
                return next((x for x in reel if x.get("name") == v["name"]), None)
            return reel[i] if i < len(reel) else None
        return [e for i, v in enumerate(git) for e in ecarts(v, pair(i, v), f"{ou}[{v['name'] if isinstance(v, dict) and 'name' in v else i}]")]
    return [] if str(git) == str(cluster) else [{"champ": ou, "git": git, "cluster": cluster}]


def comparer(app: dict, gitea) -> list[dict]:
    """Les différences entre les fichiers de l'application dans Git et les objets du cluster."""
    sortie = []
    for f in gitea.lister(chemin(app)):
        if not f.endswith((".yaml", ".yml")):
            continue
        try:
            objets = [o for o in yaml.safe_load_all(gitea.fichier(f)["texte"]) if o]
        except yaml.YAMLError as e:
            sortie.append({"fichier": f, "erreur": f"YAML illisible : {str(e)[:200]}"})
            continue
        for o in objets:
            type_, nom = o.get("kind", "?"), (o.get("metadata") or {}).get("name", "?")
            reel = lire_objet(type_, nom)
            diff = [{"champ": "l'objet entier", "git": "présent", "cluster": "absent"}] if reel is None else \
                ecarts({k: v for k, v in o.items() if k in ("spec", "data")}, reel)
            if diff:
                sortie.append({"fichier": f, "objet": f"{type_}/{nom}", "ecarts": diff[:15]})
    return sortie
