# Argo CD ne voit pas un changement récent

## Symptômes
- Le commit est fusionné, mais l'application garde l'ancienne révision.

## Correction
- Argo CD lit Git toutes les deux à trois minutes. Attendre, ou cliquer sur Refresh dans l'application.
- Si rien ne change après cinq minutes : lire les logs de argocd-repo-server, puis prévenir l'équipe plateforme.
