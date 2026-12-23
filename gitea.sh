#!/usr/bin/env bash
# ☸ Prépare Gitea : deux comptes, le dépôt formation/gitops, la branche main protégée, le jeton de l'agent. Relançable.
. "$(dirname "$0")/commun.sh"
if [ -z "${GITEA_CLI:-}" ]; then
  kubectl -n $NS rollout status deploy/gitea --timeout=180s
  GITEA_CLI="kubectl -n $NS exec deploy/gitea -- gitea"
fi
compte() {   # compte NOM MOT_DE_PASSE [options]
  local nom=$1 mdp=$2; shift 2
  $GITEA_CLI admin user list | awk '{print $2}' | grep -qx "$nom" ||
    $GITEA_CLI admin user create --username "$nom" --password "$mdp" --email "$nom@lab.local" --must-change-password=false "$@" >/dev/null
  echo "compte $nom : prêt"
}
compte formation "$(secret GITEA_ADMIN_MDP)" --admin
compte agent "$(secret GITEA_AGENT_MDP)"

if gitea GET /repos/formation/gitops | grep -q '"full_name"'; then
  echo "dépôt formation/gitops : existe déjà"
else
  gitea POST /user/repos '{"name": "gitops", "private": false, "default_branch": "main"}' >/dev/null
  tmp=$(mktemp -d)
  git init -q -b main "$tmp"
  cp -r depot/. "$tmp/"
  commit() { git -C "$tmp" add "$1"; git -C "$tmp" -c user.name="Équipe plateforme" -c user.email=plateforme@lab.local commit -q -m "$2"; }
  commit README.md "Création du dépôt"
  for a in depot/apps/*/; do a=$(basename "$a"); commit "apps/$a" "$a : première version"; done
  git_lab -C "$tmp" push -q "$GITEA/formation/gitops.git" main
  echo "dépôt formation/gitops : créé"
fi

# l'agent peut créer une branche, mais ni écrire dans main, ni fusionner : c'est Gitea qui l'interdit
gitea PUT /repos/formation/gitops/collaborators/agent '{"permission": "write"}'
gitea GET /repos/formation/gitops/branch_protections | grep -q '"main"' ||
  gitea POST /repos/formation/gitops/branch_protections '{"rule_name": "main", "enable_push": true, "enable_push_whitelist": true,
    "push_whitelist_usernames": ["formation"], "enable_merge_whitelist": true, "merge_whitelist_usernames": ["formation"]}' >/dev/null
echo "branche main : protégée"

if [ -z "$(secret GITEA_JETON)" ]; then
  jeton=$($GITEA_CLI admin user generate-access-token --username agent --token-name "agent-$(date +%s)" --scopes write:repository --raw | tail -1)
  kubectl -n $NS patch secret agent-secrets --type merge -p "{\"stringData\": {\"GITEA_JETON\": \"$jeton\"}}" >/dev/null
fi
echo "jeton de l'agent : dans le Secret agent-secrets"
