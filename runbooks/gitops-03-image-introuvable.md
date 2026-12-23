# Image introuvable après une mise à jour (ImagePullBackOff)

## Symptômes
- ImagePullBackOff, ErrImagePull, manifest unknown, not found juste après un commit qui change un tag.

## Diagnostic
1. Comparer le tag du commit avec les tags qui existent dans le registre.
2. L'ancien pod tourne encore : le service n'est pas coupé.

## Correction
- Annuler le commit qui a changé le tag. Action de l'agent : annuler_commit.
- Ne pas corriger le tag avec kubectl : le prochain déploiement remettrait l'erreur.
