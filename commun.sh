# Lu par les autres scripts : adresses et mots de passe du lab (rien n'est écrit sur le disque)
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"
NS=agent-gitops
IP_NOEUD=${IP_NOEUD:-$(kubectl get nodes -o jsonpath='{.items[0].status.addresses[?(@.type=="InternalIP")].address}')}
GITEA=${GITEA:-http://$IP_NOEUD:30930}
secret() { kubectl -n $NS get secret agent-secrets -o jsonpath="{.data.$1}" 2>/dev/null | base64 -d; }
gitea() {   # gitea METHODE CHEMIN [JSON] : l'API de Gitea avec le compte « formation »
  curl -sS --noproxy '*' -u "formation:$(secret GITEA_ADMIN_MDP)" -X "$1" -H 'Content-Type: application/json' "$GITEA/api/v1$2" ${3:+-d "$3"}
}
git_lab() { git -c http.proxy= -c http.extraHeader="Authorization: Basic $(printf 'formation:%s' "$(secret GITEA_ADMIN_MDP)" | base64 -w0)" "$@"; }
rafraichir() { kubectl -n argocd annotate application "$@" argocd.argoproj.io/refresh=normal --overwrite >/dev/null; }
