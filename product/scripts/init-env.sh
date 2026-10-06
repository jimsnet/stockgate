#!/bin/sh
# Create product/.env from a template and generate every secret.
#   scripts/init-env.sh dev                                  # copy .env.example (local development, http://localhost)
#   scripts/init-env.sh prod --host stockgate.flagestrator.com
#   scripts/init-env.sh prod --host localhost                # production-like run on a laptop (self-signed certificate)
# Options: --out FILE (default .env)   --force (overwrite)
# Replaces @HOST@ with the host and every value CHANGE_ME with a random 32-character hex string.
set -eu

profile="${1:-}"; [ "$#" -gt 0 ] && shift
host=""; out=""; force=0
while [ "$#" -gt 0 ]; do
  case "$1" in
    --host) host="$2"; shift 2 ;;
    --out) out="$2"; shift 2 ;;
    --force) force=1; shift ;;
    *) echo "unknown option: $1" >&2; exit 2 ;;
  esac
done

root="$(cd "$(dirname "$0")/.." && pwd)"
out="${out:-$root/.env}"
case "$profile" in
  dev) template="$root/.env.example" ;;
  prod) template="$root/infra/env/prod.env.example"; host="${host:-stockgate.flagestrator.com}" ;;
  *) echo "usage: init-env.sh dev|prod [--host NAME] [--out FILE] [--force]" >&2; exit 2 ;;
esac
case "$host" in *[!A-Za-z0-9.-]*) echo "invalid host name: $host" >&2; exit 2 ;; esac
[ ! -e "$out" ] || [ "$force" -eq 1 ] || { echo "$out exists; use --force to overwrite it (this changes every secret!)" >&2; exit 1; }

rand() { head -c 16 /dev/urandom | od -An -tx1 | tr -d ' \n'; }

: > "$out"
while IFS= read -r line || [ -n "$line" ]; do
  case "$line" in
    *=CHANGE_ME) line="${line%CHANGE_ME}$(rand)" ;;
  esac
  if [ -n "$host" ]; then
    # escape-free replacement of every @HOST@ in the line
    while :; do
      case "$line" in
        *@HOST@*) line="${line%%@HOST@*}$host${line#*@HOST@}" ;;
        *) break ;;
      esac
    done
  fi
  printf '%s\n' "$line" >> "$out"
done < "$template"
chmod 600 "$out" 2>/dev/null || true
echo "wrote $out ($profile${host:+, host $host})"
