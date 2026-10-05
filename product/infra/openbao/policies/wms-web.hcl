# Service 'web' (BFF)
# Secrets live under secret/wms/<env>/...; '+' matches the environment segment.

path "secret/data/wms/+/oidc/web" {
  capabilities = ["read"]
}

path "secret/data/wms/+/app" {
  capabilities = ["read"]
}
