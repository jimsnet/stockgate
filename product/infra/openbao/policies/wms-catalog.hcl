# Service 'catalog'
# Secrets live under secret/wms/<env>/...; '+' matches the environment segment.

path "secret/data/wms/+/db/catalog" {
  capabilities = ["read"]
}

path "secret/data/wms/+/app" {
  capabilities = ["read"]
}
