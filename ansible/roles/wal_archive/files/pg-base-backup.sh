#!/usr/bin/env bash
# Copies the whole database cluster. Archived WAL files are replayed on top of
# this copy to reach any later moment.
set -Eeuo pipefail
umask 027

name="base-$(date -u +%Y%m%dT%H%M%SZ)"
work="/var/backups/homelab-pg/.work/${name}"
mkdir -p /var/backups/homelab-pg/.work

pg_basebackup --pgdata="${work}" --format=tar --gzip --wal-method=none \
  --checkpoint=fast --no-password
(cd "${work}" && sha256sum base.tar.gz backup_manifest > SHA256SUMS)
chmod -R u=rwX,g=rX,o= "${work}"

# The directory is moved last: its presence marks a complete backup.
mv "${work}" /var/backups/homelab-pg/pitr/base/

# WAL files are kept one day longer than the base backups that need them.
find /var/backups/homelab-pg/pitr/base -mindepth 1 -type f -mtime +7 -delete
find /var/backups/homelab-pg/pitr/base -mindepth 1 -type d -empty -delete
find /var/backups/homelab-pg/pitr/wal -type f -mtime +8 -delete

echo "Base backup complete: ${name}"
