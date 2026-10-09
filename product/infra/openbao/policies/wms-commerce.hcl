# Service 'commerce'
# Secrets live under secret/wms/<env>/...; '+' matches the environment segment.

path "secret/data/wms/+/db/commerce" {
  capabilities = ["read"]
}

path "secret/data/wms/+/app" {
  capabilities = ["read"]
}

# E-invoice / e-way bill portal credentials, one entry per tenant (operators write them; never seeded).
path "secret/data/wms/+/einvoice/*" {
  capabilities = ["read"]
}
