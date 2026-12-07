# ADR-005 — Traefik comme API gateway

**Statut :** acceptée (07/12/2026)

## Contexte

**Besoin :** un point d'entrée unique devant les 5 microservices (consignes : la gateway vérifie le jeton et
limite le nombre d'appels).

**Contraintes :**
- **Fonctions demandées :** orienter chaque chemin vers le bon service, vérifier le JWT, limiter les appels.
- **Simplicité :** une petite équipe, peu de temps ; la configuration doit être courte et lisible.
- **Docker :** tout doit démarrer avec `docker compose up`.
- **Coût :** une solution gratuite et open source.

## Options

| Option | Points forts | Points faibles |
|---|---|---|
| **Traefik** | Pensé pour les conteneurs ; vérification du jeton (forwardAuth), limite d'appels et métriques Prometheus intégrées ; un seul conteneur, deux petits fichiers YAML ; tableau de bord inclus | Moins de fonctions avancées que Kong (pas de portail développeur, peu de plugins) |
| Kong | Très complet (plugins JWT, quotas, portail) | Plus lourd : base de données ou mode déclaratif à apprendre ; beaucoup de fonctions dont nous n'avons pas besoin |
| Nginx | Très rapide et très répandu | Pas de vérification de JWT ni de métriques Prometheus sans modules ou scripts en plus ; configuration plus longue à écrire |

## Décision

Nous choisissons **Traefik** (configuration dans `gateway/traefik.yml` et `gateway/dynamic.yml`).

**Pourquoi :** il fait exactement ce que les consignes demandent (routage, JWT, limite d'appels), sans module
en plus, avec la configuration la plus courte. Les trois options sont proposées par le sujet (« Kong, Traefik
ou NGINX ») : Traefik est le meilleur compromis entre fonctions et simplicité pour notre besoin.

## Conséquences

- **Ce que ça apporte :** un seul port public (8080) ; les jetons invalides sont refusés avant d'atteindre les
  services ; le login est limité à 5 essais par minute ; les métriques de la gateway sont dans Prometheus.
- **Ce que ça coûte :** la vérification du jeton passe par un appel au service Auth (`/v1/auth/verify`) à chaque
  requête.
- **Risque :** si le service Auth tombe, plus aucune requête ne passe la gateway.
- **Plan B :** vérifier la signature du JWT directement dans Traefik (plugin JWT), sans appeler Auth ; ou passer
  à Kong si le projet a besoin de quotas par client ou d'un portail développeur.
