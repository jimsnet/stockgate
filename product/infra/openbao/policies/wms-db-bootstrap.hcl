# One-shot job that creates Postgres roles from db/* secrets
# Secrets live under secret/wms/<env>/...; '+' matches the environment segment.

path "secret/data/wms/+/db/*" {
  capabilities = ["read"]
}
