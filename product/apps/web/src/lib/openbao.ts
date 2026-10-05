import { readFile } from "node:fs/promises";
import { join } from "node:path";

/**
 * Minimal OpenBao client: AppRole login + KV v2 reads. The web app gets its own AppRole whose policy only
 * allows `oidc/web` and `app` (infra/openbao/policies/wms-web.hcl).
 */
export interface OpenBaoOptions {
  addr: string;
  approleDir: string;
  fetchImpl?: typeof fetch;
}

export class OpenBaoError extends Error {
  constructor(
    message: string,
    readonly status?: number,
  ) {
    super(message);
    this.name = "OpenBaoError";
  }
}

export class OpenBao {
  private token: string | null = null;
  private readonly fetchImpl: typeof fetch;

  constructor(private readonly options: OpenBaoOptions) {
    this.fetchImpl = options.fetchImpl ?? fetch;
  }

  private async login(): Promise<string> {
    const [roleId, secretId] = await Promise.all(
      ["role_id", "secret_id"].map(async (name) => (await readFile(join(this.options.approleDir, name), "utf8")).trim()),
    );
    const response = await this.fetchImpl(`${this.options.addr}/v1/auth/approle/login`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ role_id: roleId, secret_id: secretId }),
      cache: "no-store",
    });
    if (!response.ok) throw new OpenBaoError("OpenBao AppRole login failed", response.status);
    const body = (await response.json()) as { auth?: { client_token?: string } };
    const token = body.auth?.client_token;
    if (!token) throw new OpenBaoError("OpenBao login returned no token");
    this.token = token;
    return token;
  }

  /** Reads a KV v2 secret, logging in first and once more if the token was rejected. */
  async read(env: string, path: string): Promise<Record<string, string>> {
    for (let attempt = 0; attempt < 2; attempt++) {
      const token = this.token ?? (await this.login());
      const response = await this.fetchImpl(`${this.options.addr}/v1/secret/data/wms/${env}/${path}`, {
        headers: { "x-vault-token": token },
        cache: "no-store",
      });
      if (response.status === 403 && attempt === 0) {
        this.token = null;
        continue;
      }
      if (!response.ok) throw new OpenBaoError(`OpenBao read of ${path} failed`, response.status);
      const body = (await response.json()) as { data?: { data?: Record<string, string> } };
      if (!body.data?.data) throw new OpenBaoError(`OpenBao secret ${path} is empty`);
      return body.data.data;
    }
    throw new OpenBaoError(`OpenBao read of ${path} was denied`, 403);
  }
}
