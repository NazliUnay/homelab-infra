#!/usr/bin/env bash
# Fetches the latest backup, restores it into an empty database, compares row counts
# and signs a record of the result.
set -Eeuo pipefail
umask 027

success=0
backup_time=0
duration=0
rows=0
name=""

write_evidence() {
  local file result=failed
  [[ "${success}" == 1 ]] && result=passed
  file="/var/lib/homelab-evidence/$(date -u +%Y%m%dT%H%M%SZ).json"
  cat > "${file}" <<EVIDENCE
{
  "backup": "${name}",
  "backup_sha256": "$(sha256sum "${name}.dump" | cut -d ' ' -f 1)",
  "result": "${result}",
  "rows": ${rows},
  "restore_seconds": ${duration},
  "tested_at": "$(date -u +%Y-%m-%dT%H:%M:%SZ)",
  "code_version": "$(cat /etc/homelab-release)"
}
EVIDENCE
  ssh-keygen -q -Y sign -f /root/.ssh/restore-evidence -n homelab-restore "${file}"
}

finish() {
  docker rm --force --volumes homelab-restore-test > /dev/null 2>&1 || true
  umask 022
  if [[ -n "${name}" ]]; then
    write_evidence || success=0
  fi
  cat > /var/lib/prometheus/node-exporter/homelab_restore.prom.tmp <<METRICS
# HELP homelab_restore_success Whether the last restore test passed.
# TYPE homelab_restore_success gauge
homelab_restore_success ${success}
# HELP homelab_restore_last_run_timestamp_seconds When the last restore test finished.
# TYPE homelab_restore_last_run_timestamp_seconds gauge
homelab_restore_last_run_timestamp_seconds $(date +%s)
# HELP homelab_restore_backup_timestamp_seconds When the tested backup was taken.
# TYPE homelab_restore_backup_timestamp_seconds gauge
homelab_restore_backup_timestamp_seconds ${backup_time}
# HELP homelab_restore_duration_seconds How long the restore took.
# TYPE homelab_restore_duration_seconds gauge
homelab_restore_duration_seconds ${duration}
# HELP homelab_restore_rows Rows found in the restored database.
# TYPE homelab_restore_rows gauge
homelab_restore_rows ${rows}
METRICS
  mv /var/lib/prometheus/node-exporter/homelab_restore.prom.tmp \
    /var/lib/prometheus/node-exporter/homelab_restore.prom
  if [[ "${success}" == 1 ]]; then
    echo "RESTORE TEST PASSED"
  else
    echo "RESTORE TEST FAILED" >&2
  fi
}
trap finish EXIT

cd /var/backups/homelab-pg

echo "Fetching backups from app-01"
rsync --recursive --times --exclude='.work' \
  --rsh="ssh -i /root/.ssh/pgbackup -o BatchMode=yes -o ConnectTimeout=10" \
  pgbackup@10.10.20.12:./ /var/backups/homelab-pg/

latest="$(find . -maxdepth 1 -name 'homelab-*.sha256' -printf '%f\n' | sort | tail -n 1)"
if [[ -z "${latest}" ]]; then
  echo "No backup found" >&2
  exit 1
fi
name="${latest%.sha256}"
stamp="${name#homelab-}"
backup_time="$(date -u -d "${stamp:0:8} ${stamp:9:2}:${stamp:11:2}:${stamp:13:2}" +%s)"

echo "Checking checksum of ${name}"
sha256sum --check --quiet "${latest}"

echo "Starting an empty database"
docker rm --force --volumes homelab-restore-test > /dev/null 2>&1 || true
docker run --detach --name homelab-restore-test --network none --memory 384m \
  --env POSTGRES_HOST_AUTH_METHOD=trust postgres:16.16-bookworm > /dev/null
for _ in $(seq 60); do
  # The temporary server used during initialisation does not listen on TCP.
  docker exec homelab-restore-test pg_isready --quiet --host 127.0.0.1 && break
  sleep 1
done
docker exec --user postgres homelab-restore-test createdb restored

echo "Restoring"
start="$(date +%s.%N)"
docker exec --interactive --user postgres homelab-restore-test \
  pg_restore --exit-on-error --no-owner --no-privileges --dbname restored < "${name}.dump"
duration="$(awk -v a="${start}" -v b="$(date +%s.%N)" 'BEGIN { printf "%.2f", b - a }')"

echo "Comparing row counts"
docker exec --interactive --user postgres homelab-restore-test \
  psql -qAtX -v ON_ERROR_STOP=1 -d restored \
  < /usr/local/share/homelab-row-counts.sql > .restored.counts
rows="$(awk -F'\t' '{ total += $2 } END { print total + 0 }' .restored.counts)"
diff --unified "${name}.counts" .restored.counts
if [[ "${rows}" -eq 0 ]]; then
  echo "The backup contains no rows" >&2
  exit 1
fi

# Old copies are removed only after a successful test.
find /var/backups/homelab-pg -maxdepth 1 -type f -name 'homelab-*' -mtime +14 -delete

success=1
echo "Backup ${name}: ${rows} rows restored in ${duration} seconds"
