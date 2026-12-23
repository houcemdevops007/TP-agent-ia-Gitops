# Dérive du nombre de replicas (OutOfSync sur spec.replicas)

## Symptômes
- L'application est OutOfSync, et le seul champ différent est spec.replicas.
- Le cluster a plus de replicas que Git.

## Correction
- Règle de l'équipe : NE PAS synchroniser. En période de forte charge, l'astreinte augmente les replicas à la main ; synchroniser les supprimerait en pleine charge.
- Reporter dans Git la valeur du cluster. Action de l'agent : reporter_dans_git avec {"replicas": la valeur du cluster}.
- Prévenir l'équipe de l'application, qui décidera de revenir en arrière après le pic.

## Prévention
- Si cela arrive deux fois dans le mois : installer un HorizontalPodAutoscaler et retirer replicas de Git.
