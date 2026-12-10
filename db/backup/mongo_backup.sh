#!/bin/sh
# Sauvegarde et test de restauration MongoDB, base « market » (catalogue) — volet 1.
#
#   backup : mongodump de la base market (archive compressée) + nombre de documents et d'index par collection
#   verify : restaure la DERNIÈRE archive dans une base séparée (market_restore_check), compare les nombres de
#            documents et d'index avec ceux notés à la sauvegarde, puis supprime la base de contrôle.
#            Code de sortie 1 si la moindre différence est trouvée.
#
# Lancement (PowerShell, dossier du projet) :
#   docker compose --profile backup run --rm mongo-backup backup
#   docker compose --profile backup run --rm mongo-backup verify
# Les fichiers vont dans ./backups/mongo (exclu de Git).
set -eu

MODE="${1:-backup}"
DIR="${BACKUP_DIR:-/backups}/mongo"
KEEP="${BACKUP_KEEP:-7}"
DB="market"
CHECK_DB="market_restore_check"
mkdir -p "$DIR"

AUTH="--host ${MONGO_HOST:-mongo} --username $MONGO_INITDB_ROOT_USERNAME --password $MONGO_INITDB_ROOT_PASSWORD --authenticationDatabase admin"

# Empreinte d'une base : « collection.documents|n » et « collection.index|n » par ligne.
fingerprint() {
    # shellcheck disable=SC2086
    mongosh $AUTH --quiet --eval "
        const d = db.getSiblingDB('$1');
        d.getCollectionNames().sort().forEach(c => {
            print(c + '.documents|' + d[c].countDocuments());
            print(c + '.index|' + d[c].getIndexes().length);
            print(c + '.validateur|' + (d.getCollectionInfos({name: c})[0].options.validator ? 'oui' : 'non'));
        });"
}

case "$MODE" in
backup)
    ts="$(date -u +%Y%m%d_%H%M%S)"
    # shellcheck disable=SC2086
    mongodump $AUTH --db "$DB" --gzip --archive="$DIR/market_$ts.archive" --quiet
    fingerprint "$DB" > "$DIR/market_$ts.counts"
    echo "Sauvegarde : $DIR/market_$ts.archive ($(du -h "$DIR/market_$ts.archive" | cut -f1))"
    awk -F'|' '{printf "  %-28s %10s\n", $1, $2}' "$DIR/market_$ts.counts"
    ls -1t "$DIR"/market_*.archive | tail -n +"$((KEEP + 1))" | while read -r old; do
        rm -f "$old" "${old%.archive}.counts"; echo "Ancienne sauvegarde supprimée : $(basename "$old")"
    done
    ;;
verify)
    latest="$(ls -1t "$DIR"/market_*.archive 2>/dev/null | head -n 1)"
    [ -n "$latest" ] || { echo "Aucune sauvegarde dans $DIR : lancer d'abord « backup »." >&2; exit 1; }
    expected="${latest%.archive}.counts"
    echo "Restauration de $(basename "$latest") dans la base $CHECK_DB…"
    # shellcheck disable=SC2086
    mongosh $AUTH --quiet --eval "db.getSiblingDB('$CHECK_DB').dropDatabase()" > /dev/null
    # shellcheck disable=SC2086
    mongorestore $AUTH --gzip --archive="$latest" --nsFrom "$DB.*" --nsTo "$CHECK_DB.*" --drop --quiet
    fingerprint "$CHECK_DB" > /tmp/restored.counts
    # shellcheck disable=SC2086
    mongosh $AUTH --quiet --eval "db.getSiblingDB('$CHECK_DB').dropDatabase()" > /dev/null

    status=0
    awk -F'|' 'NR == FNR { got[$1] = $2; next }
               BEGIN { printf "\n  %-28s %12s %12s\n", "élément", "sauvegardé", "restauré" }
               { r = ($1 in got) ? got[$1] : "absent"; ok = (r == $2) ? "OK" : "DIFFÉRENT"
                 if (ok != "OK") bad = 1
                 printf "  %-28s %12s %12s  %s\n", $1, $2, r, ok }
               END { exit bad }' /tmp/restored.counts "$expected" || status=1
    echo
    if [ "$status" -eq 0 ]; then
        echo "RESTAURATION VÉRIFIÉE : collections, documents, index et validateur identiques à la sauvegarde."
    else
        echo "ÉCHEC : la restauration ne correspond pas à la sauvegarde." >&2
    fi
    exit "$status"
    ;;
*)
    echo "Usage : mongo_backup.sh backup|verify" >&2; exit 2 ;;
esac
