# OpenBao server config (file storage on a mounted volume; decision Q15).
# The volume also holds init/unseal/root key material written by the bootstrap script (P1-I07).
# Keep that volume out of git and restrict permissions.

ui = true

storage "file" {
  path = "/openbao/file"
}

listener "tcp" {
  address     = "0.0.0.0:8200"
  tls_disable = true   # TLS terminates at the gateway / internal network; enable for prod-compose (P1-I04)
}

api_addr = "http://openbao:8200"
# Note: OpenBao dropped mlock support; disable or encrypt host swap instead (see prod hardening checklist).
