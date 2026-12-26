#!/bin/sh
# Copies one WAL file to the archive. PostgreSQL calls this script and tries
# again later if it fails, so it must never report success too early.
set -eu
umask 027

source_file="$1"
name="$2"
archive=/var/backups/homelab-pg/pitr/wal

if [ -e "${archive}/${name}.gz" ]; then
  # Archiving the same file twice is fine, replacing it with other data is not.
  gzip --decompress --stdout "${archive}/${name}.gz" | cmp --silent - "${source_file}"
  exit
fi

gzip --stdout "${source_file}" > "${archive}/.${name}.tmp"
sync "${archive}/.${name}.tmp"
mv "${archive}/.${name}.tmp" "${archive}/${name}.gz"
sync "${archive}"
