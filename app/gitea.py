"""Un petit client Gitea, partagé par l'agent et par le serveur MCP.
Le serveur MCP lit sans compte (le dépôt est public dans le lab). L'agent a un jeton : il peut créer une branche et une
pull request, mais la branche main est protégée, donc il ne peut pas la modifier lui-même."""
import base64
import os
import re
import time

import httpx

URL = os.environ.get("GITEA_URL", "http://gitea:3000").rstrip("/")
DEPOT = os.environ.get("GITEA_DEPOT", "formation/gitops")
JETON = os.environ.get("GITEA_JETON", "")


class Gitea:
    def __init__(self):
        self.http = httpx.Client(base_url=f"{URL}/api/v1/repos/{DEPOT}", timeout=20, headers={"Authorization": f"token {JETON}"} if JETON else {})

    def _lire(self, chemin: str, **params) -> httpx.Response:
        r = self.http.get(chemin, params=params)
        r.raise_for_status()
        return r

    # ------------------------------------------------------------ lecture

    def commits(self, chemin: str = "", nombre: int = 10, depuis: str = "main") -> list[dict]:
        """Les derniers commits qui touchent ce dossier, du plus récent au plus ancien, avec leurs fichiers."""
        r = self._lire("/commits", path=chemin, limit=min(int(nombre), 30), sha=depuis, files="true", stat="false", verification="false").json()
        return [{"commit": c["sha"][:10], "auteur": c["commit"]["author"]["name"], "date": c["commit"]["author"]["date"],
                 "message": c["commit"]["message"].strip()[:300], "fichiers": [f["filename"] for f in c.get("files") or []],
                 "ajoutes": [f["filename"] for f in c.get("files") or [] if f.get("status") == "added"],
                 "parent": (c.get("parents") or [{}])[0].get("sha", "")} for c in r]

    def diff(self, commit: str) -> str:
        if not re.fullmatch(r"[0-9a-f]{7,40}", commit):
            raise ValueError(f"numéro de commit invalide : {commit!r}")
        return self._lire(f"/git/commits/{commit}.diff").text

    def fichier(self, chemin: str, ref: str = "main") -> dict | None:
        """{"texte", "sha"}, ou None si le fichier n'existe pas à cette version."""
        if ".." in chemin or not re.fullmatch(r"[\w./-]{1,200}", chemin):
            raise ValueError(f"chemin invalide : {chemin!r}")
        r = self.http.get(f"/contents/{chemin.strip('/')}", params={"ref": ref})
        if r.status_code == 404:
            return None
        r.raise_for_status()
        d = r.json()
        if isinstance(d, list):
            raise ValueError(f"{chemin} est un dossier : {', '.join(x['path'] for x in d)}")
        return {"texte": base64.b64decode(d["content"]).decode("utf-8", "replace"), "sha": d["sha"]}

    def lister(self, dossier: str, ref: str = "main") -> list[str]:
        return [x["path"] for x in self._lire(f"/contents/{dossier.strip('/')}", ref=ref).json() if x["type"] == "file"]

    def avant(self, commit: dict) -> dict[str, str | None]:
        """Les fichiers d'un commit, tels qu'ils étaient juste avant lui. None : le fichier n'existait pas, l'annulation le supprime."""
        sortie = {}
        for f in commit["fichiers"]:
            ancien = self.fichier(f, commit["parent"])           # numéro complet : Gitea ne trouve rien avec un numéro raccourci
            if ancien is None and f not in commit["ajoutes"]:
                raise RuntimeError(f"ancienne version de {f} introuvable : rien n'est proposé, pour ne pas supprimer le fichier")
            sortie[f] = ancien and ancien["texte"]
        return sortie

    # ------------------------------------------------------------ écriture (jeton de l'agent) : une branche et une pull request

    def proposer(self, branche: str, fichiers: dict[str, str | None], titre: str, texte: str) -> str:
        """fichiers : {chemin: nouveau contenu, ou None pour supprimer}. Renvoie l'adresse de la pull request."""
        for pr in self._lire("/pulls", state="open", limit=50).json():
            if pr["head"]["ref"].startswith(branche + "-"):
                return f"pull request n°{pr['number']} déjà ouverte : {pr['html_url']}"
        branche = f"{branche}-{int(time.time())}"             # la même correction peut resservir un autre jour
        operations = []
        for chemin, contenu in fichiers.items():
            actuel = self.fichier(chemin)
            if contenu is None and actuel:
                operations.append({"operation": "delete", "path": chemin, "sha": actuel["sha"]})
            elif contenu is not None:
                operations.append({"operation": "update" if actuel else "create", "path": chemin, **({"sha": actuel["sha"]} if actuel else {}),
                                   "content": base64.b64encode(contenu.encode()).decode()})
        r = self.http.post("/contents", json={"branch": "main", "new_branch": branche, "message": titre, "files": operations})
        if r.status_code >= 300:
            raise RuntimeError(f"Gitea refuse la branche « {branche} » : {r.status_code} {r.text[:200]}")
        r = self.http.post("/pulls", json={"base": "main", "head": branche, "title": titre, "body": texte})
        if r.status_code >= 300:
            raise RuntimeError(f"Gitea refuse la pull request : {r.status_code} {r.text[:200]}")
        return f"pull request n°{r.json()['number']} ouverte : {r.json()['html_url']}"
