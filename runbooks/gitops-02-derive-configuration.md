# Dérive de configuration (variable d'environnement, image, limite modifiée à la main)

## Symptômes
- L'application est OutOfSync sur un champ de spec.template : env, image, resources.

## Correction
- Git a raison. Synchroniser pour effacer la modification manuelle. Action de l'agent : synchroniser.
- Cas fréquent : LOG_LEVEL=debug oublié après un dépannage. Le mode debug écrit des données clients dans les logs : à corriger le jour même.

## Prévention
- Tout changement durable passe par une pull request.
