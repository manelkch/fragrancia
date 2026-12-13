#!/bin/sh
# Sauvegarde et test de restauration PostgreSQL (volet 1).
#
#   backup : pg_dump de toute la base (format compressé) + nombre de lignes de chaque table au même moment
#   verify : restaure la DERNIÈRE sauvegarde dans une base séparée (restore_check), compare les nombres de
#            lignes et la structure (partitions, contraintes, index) avec ceux notés à la sauvegarde, puis supprime
#            restore_check. Code de sortie 1 si la moindre différence est trouvée.
#
# Lancement (PowerShell, dossier du projet) :
#   docker compose --profile backup run --rm pg-backup backup
#   docker compose --profile backup run --rm pg-backup verify
# Les fichiers vont dans ./backups/postgres (exclu de Git : il contient des données personnelles).
set -eu
export PGOPTIONS='-c client_min_messages=warning'   # pas de NOTICE inutiles

MODE="${1:-backup}"
DIR="${BACKUP_DIR:-/backups}/postgres"
KEEP="${BACKUP_KEEP:-7}"              # nombre de sauvegardes conservées
CHECK_DB="restore_check"
TABLES="orders.customers orders.orders orders.order_items orders.idempotency_keys payments.payments
        inventory.warehouses inventory.stock inventory.reservations auth.users auth.roles auth.user_roles"
mkdir -p "$DIR"

# Empreinte d'une base : « élément|valeur » par ligne (lignes par table + structure qui doit survivre).
fingerprint() {
    for t in $TABLES; do
        echo "$t|$(psql -d "$1" -tAc "SELECT count(*) FROM $t")"
    done
    echo "partitions_orders|$(psql -d "$1" -tAc "SELECT count(*) FROM pg_inherits WHERE inhparent = 'orders.orders'::regclass")"
    echo "contraintes_check|$(psql -d "$1" -tAc "SELECT count(*) FROM pg_constraint c JOIN pg_namespace n ON n.oid = c.connamespace
        WHERE c.contype = 'c' AND n.nspname IN ('orders','payments','inventory','auth') AND c.conislocal")"
    echo "cles_etrangeres|$(psql -d "$1" -tAc "SELECT count(*) FROM pg_constraint c JOIN pg_namespace n ON n.oid = c.connamespace
        WHERE c.contype = 'f' AND n.nspname IN ('orders','payments','inventory','auth') AND c.conparentid = 0")"
    echo "index|$(psql -d "$1" -tAc "SELECT count(*) FROM pg_indexes WHERE schemaname IN ('orders','payments','inventory','auth')")"
}

case "$MODE" in
backup)
    ts="$(date -u +%Y%m%d_%H%M%S)"
    pg_dump --format=custom --compress=6 -d "$PGDATABASE" -f "$DIR/fragrancia_$ts.dump"
    fingerprint "$PGDATABASE" > "$DIR/fragrancia_$ts.counts"
    echo "Sauvegarde : $DIR/fragrancia_$ts.dump ($(du -h "$DIR/fragrancia_$ts.dump" | cut -f1))"
    awk -F'|' '{printf "  %-24s %10s\n", $1, $2}' "$DIR/fragrancia_$ts.counts"
    # Rétention : on garde les $KEEP plus récentes.
    ls -1t "$DIR"/fragrancia_*.dump | tail -n +"$((KEEP + 1))" | while read -r old; do
        rm -f "$old" "${old%.dump}.counts"; echo "Ancienne sauvegarde supprimée : $(basename "$old")"
    done
    ;;
verify)
    latest="$(ls -1t "$DIR"/fragrancia_*.dump 2>/dev/null | head -n 1)"
    [ -n "$latest" ] || { echo "Aucune sauvegarde dans $DIR : lancer d'abord « backup »." >&2; exit 1; }
    expected="${latest%.dump}.counts"
    echo "Restauration de $(basename "$latest") dans la base $CHECK_DB…"
    psql -d postgres -qc "DROP DATABASE IF EXISTS $CHECK_DB WITH (FORCE)" -c "CREATE DATABASE $CHECK_DB"
    pg_restore --exit-on-error --single-transaction -d "$CHECK_DB" "$latest"
    fingerprint "$CHECK_DB" > /tmp/restored.counts
    psql -d postgres -qc "DROP DATABASE $CHECK_DB WITH (FORCE)"

    # Comparaison exacte, élément par élément (jointure sur le nom).
    status=0
    awk -F'|' 'NR == FNR { got[$1] = $2; next }
               BEGIN { printf "\n  %-24s %12s %12s\n", "élément", "sauvegardé", "restauré" }
               { r = ($1 in got) ? got[$1] : "absent"; ok = (r == $2) ? "OK" : "DIFFÉRENT"
                 if (ok != "OK") bad = 1
                 printf "  %-24s %12s %12s  %s\n", $1, $2, r, ok }
               END { exit bad }' /tmp/restored.counts "$expected" || status=1
    echo
    if [ "$status" -eq 0 ]; then
        echo "RESTAURATION VÉRIFIÉE : toutes les tables et la structure sont identiques à la sauvegarde."
    else
        echo "ÉCHEC : la restauration ne correspond pas à la sauvegarde." >&2
    fi
    exit "$status"
    ;;
*)
    echo "Usage : postgres_backup.sh backup|verify" >&2; exit 2 ;;
esac
