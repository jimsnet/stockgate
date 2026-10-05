# Service 'workflow'
# Secrets live under secret/wms/<env>/...; '+' matches the environment segment.

path "secret/data/wms/+/db/workflow" {
  capabilities = ["read"]
}

path "secret/data/wms/+/app" {
  capabilities = ["read"]
}
