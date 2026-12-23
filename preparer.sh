#!/usr/bin/env bash
# ☸ Crée le Secret agent-secrets avec des mots de passe aléatoires. Relançable : rien n'est changé s'il existe déjà.
. "$(dirname "$0")/commun.sh"
kubectl create namespace $NS --dry-run=client -o yaml | kubectl apply -f - >/dev/null
mdp() { od -An -N12 -tx1 /dev/urandom | tr -d ' \n'; }
if ! kubectl -n $NS get secret agent-secrets >/dev/null 2>&1; then
  kubectl -n $NS create secret generic agent-secrets \
    --from-literal=AGENT_MOT_DE_PASSE="$(mdp)" --from-literal=RAG_MDP="$(mdp)" \
    --from-literal=GITEA_ADMIN_MDP="$(mdp)" --from-literal=GITEA_AGENT_MDP="$(mdp)" --from-literal=GITEA_JETON=
fi
echo "Gitea       http://$IP_NOEUD:30930   formation / $(secret GITEA_ADMIN_MDP)"
echo "Page agent  http://$IP_NOEUD:30931   equipe    / $(secret AGENT_MOT_DE_PASSE)"
echo "Emails      http://$IP_NOEUD:30932"
