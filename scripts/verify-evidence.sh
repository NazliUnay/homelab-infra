#!/usr/bin/env bash
# Checks the signature of the latest restore test and matches it with the backup file.
# Usage: scripts/verify-evidence.sh [--local]   (--local checks the files fetched before)
set -Eeuo pipefail

mkdir -p "${HOME}/.cache/homelab-evidence"
cd "${HOME}/.cache/homelab-evidence"

on_mon() {
  ssh -i "${HOME}/.ssh/homelab" -o ConnectTimeout=10 vagrant@192.168.56.13 "$@"
}

if [[ "${1:-}" != "--local" ]]; then
  latest="$(on_mon "ls /var/lib/homelab-evidence" | grep '\.json$' | tail -n 1)"
  on_mon "cat /var/lib/homelab-evidence/${latest}" > evidence.json
  on_mon "cat /var/lib/homelab-evidence/${latest}.sig" > evidence.json.sig
  backup="$(python3 -c 'import json; print(json.load(open("evidence.json"))["backup"])')"
  on_mon "sudo cat /var/backups/homelab-pg/${backup}.dump" > backup.dump
fi

cat evidence.json

if ! ssh-keygen -Y verify -f "${HOME}/.homelab_allowed_signers" -I mon-01 \
  -n homelab-restore -s evidence.json.sig < evidence.json; then
  echo "REJECTED: the record was changed or signed by an unknown key" >&2
  exit 1
fi

expected="$(python3 -c 'import json; print(json.load(open("evidence.json"))["backup_sha256"])')"
actual="$(sha256sum backup.dump | cut -d ' ' -f 1)"
if [[ "${expected}" != "${actual}" ]]; then
  echo "REJECTED: the backup is not the file that was tested" >&2
  exit 1
fi

result="$(python3 -c 'import json; print(json.load(open("evidence.json"))["result"])')"
if [[ "${result}" != "passed" ]]; then
  echo "REJECTED: the record is genuine, but the restore test failed" >&2
  exit 1
fi
echo "VERIFIED: this backup was restored successfully"
