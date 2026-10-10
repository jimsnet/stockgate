# Service 'notification'
# Secrets live under secret/wms/<env>/...; '+' matches the environment segment.

path "secret/data/wms/+/db/notification" {
  capabilities = ["read"]
}

path "secret/data/wms/+/smtp" {
  capabilities = ["read"]
}

path "secret/data/wms/+/oidc/notification" {
  capabilities = ["read"]
}

path "secret/data/wms/+/app" {
  capabilities = ["read"]
}
