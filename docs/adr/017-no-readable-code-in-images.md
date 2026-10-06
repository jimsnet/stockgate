# ADR-017: Released images contain no readable source of our code

- Status: Accepted (2026-10-06, owner requirement: "released/deployed containers and images should not have a readable and extractable code")
- Context: images are distributed to customer servers as `docker save` tarballs; anyone with the tarball or root on the host can unpack every layer.
- Decision: the released images carry compiled artifacts only.

| Part | In the image | Not in the image |
|------|--------------|------------------|
| Python services, worker, `wms-common` | Native extension modules (Nuitka `--module`, docstrings stripped), one `.so` per package | `.py` files, `.pyi`, tests, `pip`, Poetry, compiler, git |
| Alembic migrations | Bytecode only (`.pyc`, Alembic `sourceless = true`) | Migration `.py` files |
| Web (Next.js BFF) | Minified server bundles and static client chunks | TypeScript sources, source maps (browser and server), `npm`/`npx`/`yarn` |
| One-shot jobs | Entry points callable without `python -m` (compiled modules cannot be run with `-m`), for example `wms_platform.seed.run` | |

- Enforced: the Dockerfiles fail the build if a `.py` of ours or a source map is left; `scripts/image-protection-check.sh` (run by `scripts/verify-image-protection.*`) inspects the finished image; CI runs it per image and `scripts/release-images.ps1` refuses to save images that fail it.
- What this does not do (stated so nobody over-promises):
  - Compiled code is much harder to read than Python source or bytecode, but it is not impossible to reverse engineer. String constants (SQL text, error messages, identifier names) remain visible in the binaries.
  - Browser JavaScript is delivered to every user. It is minified without source maps and cannot be hidden. Server-side web code is minified, not obfuscated; a JavaScript obfuscator or a V8 snapshot is possible but fragile with Next.js and not done.
  - A customer with root on the host can still read process memory or the open-source dependencies. Contractual licensing remains the real protection.
  - Encrypted images (OCI image encryption) would need a key service on each host and a container runtime that supports it, which Docker Engine does not; not done.
- Consequences:
  - Image builds are slower (a C compiler runs; `wms-common` is compiled once and cached across services) and need the `tools` stage's packages (`build-essential`, `patchelf`).
  - Stack traces from production show compiled frames without source lines; diagnose with the matching source from the tagged release and structured logs. Developers keep running from source (tests, `docker compose` dev uses the same Dockerfile, so compose builds are compiled too; use the `tools` container for source-level debugging).
  - Code that needs its own source at runtime (`inspect.getsource`, `python -m package.module`, reading its own `.py` files) is not allowed in services.
  - PEP 695 class generics (`class Page[T: BaseModel](BaseModel)`) are not used: compiled, pydantic sees the type parameter as a plain attribute and the service fails at import (`A non-annotated attribute was detected: T = T`). Use `TypeVar` + `Generic[T]`. Tests run from source and do not catch this; the compiled image start (smoke) does.