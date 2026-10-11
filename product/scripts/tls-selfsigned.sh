#!/bin/sh
# Create a self-signed certificate for tests or an isolated network. Real deployments use a certificate from the
# organisation's CA or a public CA (full chain in tls.crt).
#   scripts/tls-selfsigned.sh --host stockgate.flagestrator.com [--out data/tls] [--days 825]
set -eu
host=""; out=""; days=825
while [ "$#" -gt 0 ]; do
  case "$1" in
    --host) host="$2"; shift 2 ;;
    --out) out="$2"; shift 2 ;;
    --days) days="$2"; shift 2 ;;
    *) echo "unknown option: $1" >&2; exit 2 ;;
  esac
done
[ -n "$host" ] || { echo "usage: tls-selfsigned.sh --host NAME [--out DIR] [--days N]" >&2; exit 2; }
case "$host" in *[!A-Za-z0-9.-]*) echo "invalid host name: $host" >&2; exit 2 ;; esac
root="$(cd "$(dirname "$0")/.." && pwd)"
out="${out:-$root/data/tls}"
mkdir -p "$out"
[ ! -e "$out/tls.key" ] || { echo "$out/tls.key exists; delete it first to replace the certificate" >&2; exit 1; }
umask 077
openssl req -x509 -newkey rsa:2048 -nodes -days "$days" -keyout "$out/tls.key" -out "$out/tls.crt" \
  -subj "/CN=$host" -addext "subjectAltName=DNS:$host,DNS:localhost,IP:127.0.0.1" 2>/dev/null
chmod 644 "$out/tls.crt"
echo "wrote $out/tls.crt and $out/tls.key for $host (self-signed, $days days)"
