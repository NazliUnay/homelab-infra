#!/bin/sh
# Healthy only if this server really answers both DNS and HTTP.
set -eu

dig +short +time=1 +tries=1 @127.0.0.1 edge.lab.internal A | grep -q '^192\.'
curl --fail --silent --show-error --max-time 1 --output /dev/null http://127.0.0.1/
