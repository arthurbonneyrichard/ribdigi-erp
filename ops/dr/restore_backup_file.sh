#!/usr/bin/env sh
# Restore drill for a REAL backup file (for example last night's download from R2).
# production_restore_drill.sh takes a fresh dump; this proves the stored file itself restores.
#
# Nothing touches a live database. The file is restored into a throwaway Postgres on a private
# network with no route out, the books are checked, the schema is brought up to the given release,
# the API is booted against the copy, and everything is removed.
#
# Usage:
#   API_IMAGE=<backend image> sh ops/dr/restore_backup_file.sh <file.sql.gz | file.dump>
#
# Dokploy's Postgres backups are `pg_dump -Fc | gzip` (named .sql.gz). Plain custom-format dumps
# work too. The report holds counts only, no company data.
set -eu

FILE="${1:?name the backup file}"
API_IMAGE="${API_IMAGE:?set API_IMAGE to the backend image}"
[ -s "$FILE" ] || { echo "No such file, or it is empty: $FILE"; exit 2; }
STAMP="$(date -u +%Y%m%dT%H%M%SZ)-$$"
WORK="$(mktemp -d)"
NET="rrestore-$STAMP"
PG="restore-pg-$STAMP"

cleanup() {
  docker rm -f "$PG" >/dev/null 2>&1 || true
  docker network rm "$NET" >/dev/null 2>&1 || true
  rm -rf "$WORK"
}
trap cleanup EXIT

fail() { echo "$1"; echo "RESULT=FAIL"; exit 1; }
sql() { docker exec "$PG" psql -U drill -d drill -Atq -v ON_ERROR_STOP=1 -c "$1"; }

echo "RIBDIGI backup file restore drill $STAMP"
echo "file_bytes=$(wc -c < "$FILE" | tr -d ' ') sha256=$(sha256sum "$FILE" | cut -c1-64)"
if [ "$(head -c 2 "$FILE" | od -An -tx1 | tr -d ' \n')" = "1f8b" ]; then
  gzip -dc "$FILE" > "$WORK/r.dump" || fail "gzip=CORRUPT"
else
  cp "$FILE" "$WORK/r.dump"
fi
[ "$(head -c 5 "$WORK/r.dump")" = "PGDMP" ] || fail "format=NOT_A_POSTGRES_CUSTOM_DUMP"

docker network create --internal "$NET" >/dev/null
docker run -d --name "$PG" --network "$NET" -e POSTGRES_USER=drill -e POSTGRES_PASSWORD=drill -e POSTGRES_DB=drill postgres:16-alpine >/dev/null
# -h 127.0.0.1: the image's first-start server listens on the socket only, then restarts.
i=0
until docker exec "$PG" pg_isready -h 127.0.0.1 -U drill -d drill >/dev/null 2>&1; do
  i=$((i + 1)); [ "$i" -lt 90 ] || fail "postgres=DID_NOT_START"; sleep 1
done

# Piped in, so it also works where `docker cp` paths differ.
docker exec -i "$PG" pg_restore -U drill -d drill --no-owner --no-privileges --exit-on-error < "$WORK/r.dump" \
  || fail "restore=FAILED"
echo "restore=OK"

TABLES="$(sql "SELECT count(*) FROM pg_tables WHERE schemaname='public'")"
COMPANIES="$(sql "SELECT count(*) FROM tenants")" || fail "tenants_table=MISSING"
echo "tables=$TABLES companies=$COMPANIES users=$(sql "SELECT count(*) FROM users")"
[ "$COMPANIES" -gt 0 ] || fail "companies=NONE (an empty backup is not a backup)"

UNBALANCED="$(sql "SELECT count(*) FROM (SELECT e.id FROM journal_entries e JOIN journal_entry_lines l ON l.journal_entry_id=e.id GROUP BY e.id HAVING abs(sum(l.debit)-sum(l.credit))>0.01) x")" || fail "books=CHECK_FAILED"
ORPHANS="$(sql "SELECT count(*) FROM journal_entry_lines l LEFT JOIN journal_entries e ON e.id=l.journal_entry_id WHERE e.id IS NULL")" || fail "books=CHECK_FAILED"
echo "unbalanced_entries=$UNBALANCED orphan_journal_lines=$ORPHANS"
[ "$UNBALANCED" = 0 ] && [ "$ORPHANS" = 0 ] || fail "books=NOT_BALANCED"

URL="postgresql+asyncpg://drill:drill@$PG:5432/drill"
docker run --rm --network "$NET" --entrypoint sh -e DATABASE_URL="$URL" "$API_IMAGE" -c \
  "python -m alembic upgrade head >/tmp/m.log 2>&1 || { tail -5 /tmp/m.log; exit 1; }; echo migrated_to=\$(python -m alembic current 2>/dev/null | tail -1)" \
  || fail "migrate=FAILED"
docker run --rm --network "$NET" --entrypoint sh -e DATABASE_URL="$URL" -e APP_ENV=development \
  -e CELERY_ENABLED=false -e SMS_ENABLED=false -e EMAIL_ENABLED=false "$API_IMAGE" -c \
  "python -m uvicorn app.main:app --host 127.0.0.1 --port 8099 >/dev/null 2>&1 & for i in \$(seq 1 90); do python -c \"import urllib.request;urllib.request.urlopen('http://127.0.0.1:8099/api/v1/health',timeout=2)\" 2>/dev/null && echo api_health=OK && exit 0; sleep 1; done; exit 1" \
  || fail "api_health=FAILED"

echo "RESULT=PASS"
