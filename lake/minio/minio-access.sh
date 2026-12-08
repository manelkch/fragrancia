#!/bin/sh
# Volet 2 : accès au lake par compte, moindre privilège.
#
#   compte                    peut lire                    ne voit pas
#   MINIO_ROOT_USER           tout (jobs du lake, admin)   —
#   MINIO_LAKE_READER_USER    curated, consumption         raw (emails et noms des clients), staging
#
# Le compte lecteur est celui à donner aux consommateurs du lake (API du tableau de bord, analystes) :
# ils n'ont jamais accès aux données personnelles encore présentes dans raw (ADR-006).
# Lancé automatiquement par « docker compose up » (service minio-access), après la création des buckets.
# Utilise le client mc présent dans l'image MinIO ; relançable sans risque.
set -eu
: "${MINIO_LAKE_READER_USER:?MINIO_LAKE_READER_USER manquant dans .env}"
: "${MINIO_LAKE_READER_PASSWORD:?MINIO_LAKE_READER_PASSWORD manquant dans .env}"
MC="mc --quiet"
ENDPOINT="${MINIO_ENDPOINT:-http://minio:9000}"

until $MC alias set lake "$ENDPOINT" "$MINIO_ROOT_USER" "$MINIO_ROOT_PASSWORD" >/dev/null 2>&1; do sleep 2; done

cat > /tmp/lake-reader.json <<'JSON'
{
  "Version": "2012-10-17",
  "Statement": [
    { "Effect": "Allow",
      "Action": ["s3:GetBucketLocation", "s3:ListBucket"],
      "Resource": ["arn:aws:s3:::curated", "arn:aws:s3:::consumption"] },
    { "Effect": "Allow",
      "Action": ["s3:GetObject"],
      "Resource": ["arn:aws:s3:::curated/*", "arn:aws:s3:::consumption/*"] }
  ]
}
JSON

# Syntaxe récente de mc, puis l'ancienne si besoin (selon la version du client présent dans l'image).
$MC admin policy create lake lake-reader /tmp/lake-reader.json >/dev/null 2>&1 \
  || $MC admin policy add lake lake-reader /tmp/lake-reader.json >/dev/null
$MC admin user add lake "$MINIO_LAKE_READER_USER" "$MINIO_LAKE_READER_PASSWORD" >/dev/null
$MC admin policy attach lake lake-reader --user "$MINIO_LAKE_READER_USER" >/dev/null 2>&1 \
  || $MC admin policy set lake lake-reader user="$MINIO_LAKE_READER_USER" >/dev/null 2>&1 \
  || true   # déjà attachée lors d'un lancement précédent

# Vérification immédiate avec le compte lecteur : consumption lisible, raw refusé.
$MC alias set reader "$ENDPOINT" "$MINIO_LAKE_READER_USER" "$MINIO_LAKE_READER_PASSWORD" >/dev/null
ok=1
if $MC ls reader/consumption >/dev/null 2>&1; then echo "lecteur -> consumption : lecture autorisée (attendu)"
else echo "lecteur -> consumption : REFUSÉ (anormal)"; ok=0; fi
if $MC ls reader/raw >/dev/null 2>&1; then echo "lecteur -> raw         : AUTORISÉ (anormal : données personnelles exposées)"; ok=0
else echo "lecteur -> raw         : accès refusé (attendu)"; fi
if echo test | $MC pipe reader/consumption/ecriture-interdite.txt >/dev/null 2>&1; then
  echo "lecteur -> écriture   : AUTORISÉE (anormal)"; $MC rm lake/consumption/ecriture-interdite.txt >/dev/null; ok=0
else echo "lecteur -> écriture   : refusée (attendu)"; fi
[ "$ok" -eq 1 ] && echo "Compte lecteur du lake prêt : $MINIO_LAKE_READER_USER (curated et consumption, lecture seule)" || exit 1
