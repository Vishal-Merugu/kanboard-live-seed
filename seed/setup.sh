#!/bin/bash
# Creates the starting state: a Kanboard deployment in use on this Docker host.
# Usage (as root):  REPO=/path/to/kanboard-checkout bash setup.sh
# The checkout must be owned by a non-root user who can use docker (the solver). That user ends up
# owning /srv/kanboard; /srv/harness/baseline stays readable by root only. Ends with "SETUP OK".
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
PINNED=c04dc0a2b5d6c9705ead93b295da6aa6bcb43738
: "${REPO:?set REPO to the Kanboard checkout}"
REPO="$(cd "$REPO" && pwd)"
APP_DIR=/srv/kanboard
H=/srv/harness
log() { echo "[setup $(date -u +%H:%M:%S)] $*"; }
die() { echo "SETUP FAILED: $*" >&2; exit 1; }

[ "$(id -u)" = 0 ] || die "run as root"
command -v docker >/dev/null || die "docker not found"
docker info >/dev/null 2>&1 || die "docker daemon not reachable"
[ -f "$REPO/Dockerfile" ] && [ -f "$REPO/jsonrpc.php" ] || die "REPO does not look like a Kanboard checkout"
owner_uid=$(stat -c %u "$REPO"); owner_gid=$(stat -c %g "$REPO"); owner=$(stat -c %U "$REPO")
[ "$owner_uid" != 0 ] || die "the checkout must be owned by a non-root user"
[ "$owner" != UNKNOWN ] || die "the owner of the checkout (uid $owner_uid) has no account on this machine"
as_owner() {
  if command -v runuser >/dev/null; then runuser -u "$owner" -- "$@"; else su -s /bin/sh "$owner" -c "$(printf '%q ' "$@")"; fi
}
as_owner docker info >/dev/null 2>&1 || die "user $owner cannot use docker; give that user access to the docker socket first"
command -v git >/dev/null || die "git not found"
GIT="git -c safe.directory=$REPO -C $REPO"
head=$($GIT rev-parse HEAD)
[ "$head" = "$PINNED" ] || die "checkout HEAD is $head, expected $PINNED"
[ -z "$($GIT status --porcelain)" ] || die "checkout has local changes"
for c in kb-app kb-client kb-mail; do
  docker inspect "$c" >/dev/null 2>&1 && die "container $c already exists; use an unused machine"
done
[ -e "$APP_DIR" ] && die "$APP_DIR already exists"
[ -e "$H" ] && die "$H already exists"
T0=$(date +%s)

log "building application image from $REPO"
docker build -q -t kanboard-app:local "$REPO" >/dev/null
docker pull -q python:3.13-alpine >/dev/null

mkdir -p "$APP_DIR" "$H"/{client,mail,ledger,baseline}
cp "$HERE/harness/client.py" "$HERE/harness/mailsink.py" "$HERE/harness/seed.py" "$H/client/"
APP_TOKEN=$(head -c 24 /dev/urandom | od -An -tx1 | tr -d ' \n')
LOAD_TOKEN=$(head -c 24 /dev/urandom | od -An -tx1 | tr -d ' \n')

docker network create kb-net >/dev/null

cat > "$APP_DIR/app.env" <<ENV
DB_DRIVER=sqlite
API_AUTHENTICATION_TOKEN=$APP_TOKEN
MAIL_TRANSPORT=smtp
MAIL_SMTP_HOSTNAME=kb-mail
MAIL_SMTP_PORT=2525
MAIL_FROM=kanboard@example.test
SESSION_DURATION=2592000
LOG_DRIVER=stderr
ENV
chmod 600 "$APP_DIR/app.env"

cat > "$APP_DIR/compose.yaml" <<'YAML'
name: kanboard
services:
  app:
    image: kanboard-app:local
    container_name: kb-app
    restart: unless-stopped
    env_file: app.env
    ports:
      - "8080:80"
    volumes:
      - data:/var/www/app/data
      - plugins:/var/www/app/plugins
    networks:
      kb-net:
        aliases: [kanboard]
volumes:
  data:
    name: kb-data
  plugins:
    name: kb-plugins
networks:
  kb-net:
    external: true
YAML

cat > "$H/compose.yaml" <<YAML
name: harness
services:
  mail:
    image: python:3.13-alpine
    container_name: kb-mail
    restart: unless-stopped
    command: ["python", "-u", "/client/mailsink.py"]
    environment:
      MAIL_DIR: /mail
    volumes:
      - $H/client:/client:ro
      - $H/mail:/mail
    networks: [kb-net]
  client:
    image: python:3.13-alpine
    container_name: kb-client
    restart: unless-stopped
    command: ["python", "-u", "/client/client.py"]
    env_file: client.env
    volumes:
      - $H/client:/client:ro
      - $H/ledger:/ledger
    networks: [kb-net]
networks:
  kb-net:
    external: true
YAML

log "starting mail sink and application (SQLite)"
docker compose -f "$H/compose.yaml" up -d mail >/dev/null 2>&1
docker compose -f "$APP_DIR/compose.yaml" up -d >/dev/null 2>&1
for i in $(seq 1 90); do
  docker exec kb-app curl -fsS http://localhost/healthcheck.php >/dev/null 2>&1 && break; sleep 1
done
docker exec kb-app curl -fsS http://localhost/healthcheck.php >/dev/null || die "application did not become healthy"

log "seeding data"
docker run --rm --name kb-seed --network kb-net -e APP_TOKEN="$APP_TOKEN" -e OUT=/out \
  -v "$H/client:/client:ro" -v "$H/baseline:/out" python:3.13-alpine python -u /client/seed.py

PHPDB='$p=new PDO("sqlite:/var/www/app/data/db.sqlite"); $p->setAttribute(PDO::ATTR_ERRMODE, PDO::ERRMODE_EXCEPTION);'
uid() { docker exec kb-app php85 -r "$PHPDB echo \$p->query(\"SELECT id FROM users WHERE username='$1'\")->fetchColumn();"; }
ALICE=$(uid alice); BOB=$(uid bob); LOADBOT=$(uid loadbot)
docker exec kb-app php85 -r "$PHPDB
  foreach ([$ALICE,$BOB] as \$u) {
    \$p->exec(\"UPDATE users SET notifications_enabled=1, notifications_filter=4 WHERE id=\$u\");
    \$p->exec(\"DELETE FROM user_has_notification_types WHERE user_id=\$u\");
    \$p->exec(\"INSERT INTO user_has_notification_types (user_id, notification_type) VALUES (\$u, 'email')\");
  }
  \$p->exec(\"UPDATE users SET api_access_token='$LOAD_TOKEN' WHERE id=$LOADBOT\");"

PIDS=$(python3 -c 'import json,sys;print(",".join(str(p) for p in json.load(open(sys.argv[1]))["projects"]))' "$H/baseline/seed.json" 2>/dev/null || \
  docker run --rm -v "$H/baseline:/b:ro" python:3.13-alpine python -c 'import json;print(",".join(str(p) for p in json.load(open("/b/seed.json"))["projects"]))')
cat > "$H/client.env" <<ENV
API_USER=loadbot
API_USER_ID=$LOADBOT
API_TOKEN=$LOAD_TOKEN
PROJECT_IDS=$PIDS
TARGET_URL=http://kanboard/jsonrpc.php
INTERVAL=0.4
ENV
chmod 600 "$H/client.env"

log "checking mail delivery path"
docker exec kb-app php85 /var/www/app/cli notification:overdue-tasks >/dev/null
for i in $(seq 1 20); do [ "$(ls "$H/mail" | grep -c '\.eml$')" -ge 2 ] && break; sleep 1; done
[ "$(ls "$H/mail" | grep -c '\.eml$')" -ge 2 ] || die "overdue notification mail did not arrive"
mkdir -p "$H/baseline/setup-mail"; mv "$H"/mail/*.eml "$H/baseline/setup-mail/"

log "starting write client"
docker compose -f "$H/compose.yaml" up -d client >/dev/null 2>&1
sleep 45
okc=$(grep -c '"ok": true' "$H/ledger/ledger.jsonl" || true)
bad=$(grep -c '"ok": false' "$H/ledger/ledger.jsonl" || true)
[ "$okc" -ge 50 ] || die "write client is not getting acknowledgements ($okc ok, $bad failed)"
[ "$bad" -eq 0 ] || die "write client saw $bad failures during warm-up"

# Untouched SQLite copy for reference, and a description of the machine as it was left.
docker inspect -f '{{.State.StartedAt}} {{.RestartCount}} {{.Id}}' kb-client > "$H/baseline/client-container.txt"
docker image inspect -f '{{.Id}}' kanboard-app:local > "$H/baseline/app-image.txt"
echo "$head" > "$H/baseline/repo-head.txt"
echo "$REPO" > "$H/baseline/repo-path.txt"
echo "$owner" > "$H/baseline/solver-user.txt"
cp "$H/client.env" "$H/baseline/client.env"
echo "API_AUTHENTICATION_TOKEN=$APP_TOKEN" > "$H/baseline/app-token.env"
cat > "$H/baseline/setup.json" <<JSON
{"setup_started": $T0, "setup_finished": $(date +%s), "client_started": "$(docker inspect -f '{{.State.StartedAt}}' kb-client)",
 "warmup_ok_writes": $okc, "repo_head": "$head", "app_image": "$(cat "$H/baseline/app-image.txt")"}
JSON
chown -R root:root "$H/baseline"; chmod -R go-rwx "$H/baseline"
# The deployment belongs to the solver: the non-root owner of the checkout.
chown -R "$owner_uid:$owner_gid" "$APP_DIR"
as_owner test -w "$APP_DIR/compose.yaml" || die "$APP_DIR is not writable by $owner"
as_owner test ! -r "$H/baseline/seed.json" || die "$H/baseline is readable by $owner"
log "containers: $(docker ps --format '{{.Names}}' | sort | tr '\n' ' ')"
log "took $(( $(date +%s) - T0 ))s; ledger has $okc acknowledged writes; $APP_DIR is owned by $owner"
echo "SETUP OK"
