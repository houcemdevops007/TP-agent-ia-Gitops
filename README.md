# Un agent IA pour Argo CD (GitOps), en trois niveaux

Projet de synthèse des TP 1, 2 et 3 : le même agent, sans MCP, puis avec MCP, puis avec le RAG.
Il ne modifie jamais le cluster lui-même : il ouvre une pull request, ou demande une synchronisation à Argo CD.

**Énoncé détaillé : ouvrir `index.html`** (régénération : `python3 tp/build.py`).

![Les trois niveaux](assets/trois-niveaux.svg)

| Dossier | Contenu |
|---|---|
| `app/` | L'agent : `domaine.py` et `argocd.py` (propres au GitOps), `gitea.py`, `enquete.py` (boucle LangGraph), `runbooks.py` (RAG), `analyse.py` (les trois niveaux), page web |
| `mcp_serveur/` | Le serveur MCP : 9 outils en lecture seule |
| `depot/` | Le contenu du dépôt GitOps créé dans Gitea : six applications |
| `manifests/` | Lab (Gitea, Mailpit), agent, serveur MCP, pgvector, applications Argo CD |
| `preparer.sh`, `gitea.sh`, `pannes.sh` | Mots de passe, dépôt Git, les six pannes |
| `runbooks/` | Les règles de l'équipe |
| `tests/` | `pip install -r requirements.txt -r requirements-dev.txt && python -m pytest -q tests` |
| `tp/` | Source de l'énoncé |

Khlifi Houcem — Lead DevSecOps & Cloud
