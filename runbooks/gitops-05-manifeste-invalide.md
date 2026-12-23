# Synchronisation impossible (manifeste refusé)

## Symptômes
- Sync Failed, ComparisonError, cannot unmarshal, Invalid value, unknown field.

## Correction
- Annuler le commit qui a introduit la valeur invalide. Action de l'agent : annuler_commit.
- Relancer la synchronisation ne sert à rien : l'erreur est dans Git.

## Prévention
- Ajouter kubeconform dans la vérification des pull requests.
