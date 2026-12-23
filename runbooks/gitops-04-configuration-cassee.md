# Un conteneur s'arrête après un changement de ConfigMap (CrashLoopBackOff)

## Symptômes
- CrashLoopBackOff, et le log parle d'une variable absente ou d'un fichier invalide.
- Un commit récent change une ConfigMap de la même application.

## Diagnostic
1. Lire le log du conteneur, puis les derniers commits qui touchent la ConfigMap. Le dernier commit n'est pas toujours le coupable.

## Correction
- Annuler le commit qui a changé la ConfigMap, pas les commits de documentation faits après. Action de l'agent : annuler_commit.
- L'équipe refait ensuite son changement en modifiant le code et la configuration ensemble.
