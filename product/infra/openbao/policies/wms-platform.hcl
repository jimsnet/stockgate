# Service 'platform'
# Secrets live under secret/wms/<env>/...; '+' matches the environment segment.

path "secret/data/wms/+/db/platform" {
  capabilities = ["read"]
}

path "secret/data/wms/+/s3" {
  capabilities = ["read"]
}

path "secret/data/wms/+/app" {
  capabilities = ["read"]
}
