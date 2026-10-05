from __future__ import annotations

import jwt
import pytest

from wms_common.auth import JwksCache, TokenVerifier
from wms_common.errors import Forbidden, ProblemError, Unauthenticated
from wms_common.settings import ServiceSettings

from .conftest import AUDIENCE, ISSUER, ISSUER_2, TENANT, Clock, FakeIdp, Keys


async def test_valid_token_yields_principal(verifier: TokenVerifier, keys: Keys) -> None:
    principal = await verifier.verify(keys.token())
    assert str(principal.tenant_id) == TENANT
    assert principal.user_id == "user-1"
    assert principal.username == "operator@example.com"
    assert principal.roles == {"operator"}
    assert principal.can_access_facility("WH-01.A.3")
    assert not principal.can_access_facility("WH-02")
    assert principal.issuer == ISSUER


async def test_expired_token(verifier: TokenVerifier, keys: Keys) -> None:
    with pytest.raises(Unauthenticated) as err:
        await verifier.verify(keys.token(exp=1))
    assert err.value.code == "TOKEN_EXPIRED"


async def test_issuer_must_be_allowed(verifier: TokenVerifier, keys: Keys) -> None:
    with pytest.raises(Unauthenticated) as err:
        await verifier.verify(keys.token(iss="http://evil.example/auth/realms/wms"))
    assert err.value.code == "INVALID_TOKEN"


async def test_second_allowed_issuer_and_trailing_slash(verifier: TokenVerifier, keys: Keys) -> None:
    assert (await verifier.verify(keys.token(iss=ISSUER_2))).issuer == ISSUER_2
    assert (await verifier.verify(keys.token(iss=ISSUER + "/"))).issuer == ISSUER


async def test_audience_must_match(verifier: TokenVerifier, keys: Keys) -> None:
    with pytest.raises(Unauthenticated):
        await verifier.verify(keys.token(aud="some-other-api"))


async def test_audience_may_be_a_list(verifier: TokenVerifier, keys: Keys) -> None:
    assert await verifier.verify(keys.token(aud=["account", AUDIENCE]))


@pytest.mark.parametrize("tenant", [None, "", "not-a-uuid"])
async def test_tenant_claim_is_mandatory(verifier: TokenVerifier, keys: Keys, tenant: str | None) -> None:
    with pytest.raises(Forbidden) as err:
        await verifier.verify(keys.token(tenant_id=tenant))
    assert err.value.code == "TENANT_CLAIM_MISSING"


async def test_roles_fall_back_to_realm_access(verifier: TokenVerifier, keys: Keys) -> None:
    token = keys.token(roles=None, realm_access={"roles": ["supervisor"]})
    assert (await verifier.verify(token)).roles == {"supervisor"}


async def test_scopes_as_single_string(verifier: TokenVerifier, keys: Keys) -> None:
    assert (await verifier.verify(keys.token(facility_scopes="*"))).scopes.unrestricted


async def test_none_algorithm_rejected(verifier: TokenVerifier) -> None:
    token = jwt.encode({"sub": "x", "iss": ISSUER, "exp": 9999999999}, key="", algorithm="none")
    with pytest.raises(Unauthenticated):
        await verifier.verify(token)


async def test_hmac_algorithm_rejected(verifier: TokenVerifier) -> None:
    token = jwt.encode(
        {"sub": "x", "iss": ISSUER, "exp": 9999999999, "aud": AUDIENCE},
        key="a-shared-secret-that-is-long-enough-123456",
        algorithm="HS256",
        headers={"kid": "test-key-1"},
    )
    with pytest.raises(Unauthenticated):
        await verifier.verify(token)


async def test_token_signed_by_other_key_rejected(verifier: TokenVerifier) -> None:
    attacker = Keys()  # same kid, different key material
    with pytest.raises(Unauthenticated):
        await verifier.verify(attacker.token())


async def test_garbage_token(verifier: TokenVerifier) -> None:
    with pytest.raises(Unauthenticated):
        await verifier.verify("not.a.jwt")


async def test_unknown_kid_triggers_one_refresh_then_is_rate_limited(
    verifier: TokenVerifier, idp: FakeIdp, clock: Clock
) -> None:
    rotated = Keys("rotated-key")
    # prime the cache with the original key
    await verifier.verify(idp.keys[0].token())
    assert idp.fetches == 1

    # unknown kid right after: refresh is rate limited (min_refresh 30s), so no extra fetch
    with pytest.raises(Unauthenticated):
        await verifier.verify(rotated.token())
    assert idp.fetches == 1

    # after the window, the provider has rotated keys: one refresh picks them up
    clock.now += 31
    idp.keys = [rotated]
    assert await verifier.verify(rotated.token())
    assert idp.fetches == 2


async def test_idp_outage_with_warm_cache_keeps_working(
    verifier: TokenVerifier, idp: FakeIdp, clock: Clock, keys: Keys
) -> None:
    await verifier.verify(keys.token())
    idp.down = True
    clock.now += 601  # TTL expired -> refresh attempted, fails, cached keys retained
    assert await verifier.verify(keys.token())


async def test_idp_outage_with_cold_cache_is_503(verifier: TokenVerifier, idp: FakeIdp, keys: Keys) -> None:
    idp.down = True
    with pytest.raises(ProblemError) as err:
        await verifier.verify(keys.token())
    assert err.value.status == 503
    assert err.value.code == "IDENTITY_PROVIDER_UNAVAILABLE"


def test_verifier_requires_an_issuer(jwks: JwksCache) -> None:
    with pytest.raises(ValueError):
        TokenVerifier(ServiceSettings(service="demo", oidc_allowed_issuers=[]), jwks)
