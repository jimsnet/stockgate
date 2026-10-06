# ADR-016: Branded Keycloak login theme instead of a custom credential form

## Status

Accepted: 2026-10-06 (owner choice "A", asked for "a proper login page instead of directing to the Keycloak login page")

## Context

1. After ADR-015 the web app had its own landing screen with one button that sent the user to Keycloak's stock login page. Owner feedback: the user should see a proper, product-looking sign-in page, not a generic identity-provider screen.
2. Two ways to get there:
   - **Native form** in the web app that posts the username and password to the BFF, which calls Keycloak with the password grant (ROPC). It gives full control of the markup, but ROPC cannot do temporary-password change, forgot-password, OTP/MFA, WebAuthn, brute-force messages, identity providers or SSO. All of those would need to be rebuilt by hand, and the credentials would pass through our own server code.
   - **Branded Keycloak login theme.** Keycloak keeps owning credentials and the whole authentication flow; we own how every login page looks.

## Decision

- Ship a Keycloak **login theme `wms`** under `infra/keycloak/themes/wms` (mounted read-only into the container) and set it as the realm's `loginTheme`. Client `wms-web` stays confidential, standard flow with PKCE, direct access grants **off**.
- The theme replaces `template.ftl` and the stylesheet, so *every* page (sign in, forgot/reset/update password, OTP, required actions, errors) shares one layout that matches the web app: card, brand header, language switcher, mobile full-bleed layout, RTL, 44px+ touch targets, visible focus, forced-colors and reduced-motion support.
- **White-label:** colours, radii, fonts and the product name come from the tenant's public `/api/platform/v1/bootstrap` (same origin, resolved by Host). `resources/js/brand.js` validates every token with the same rules as `apps/web/src/lib/theme.ts` and sets CSS custom properties through the CSSOM; it never writes the response into markup or CSS text. If the request fails, neutral defaults in `wms.css` stay.
- **Languages:** English, Hindi, Arabic (RTL). Keycloak ships no Hindi bundle, so the theme provides `messages_hi.properties` for the strings a user meets while signing in; missing keys fall back to English.
- **Web app:** `/login` now forwards straight to `/bff/login` unless there is something to show (an error, or "you have been signed out"), so the user's first screen is the branded sign-in page.
- Realm import only runs on first start, so existing environments get the theme through `kcadm update realms/wms -s loginTheme=wms`; the JSON is updated for fresh installs.

## Consequences

- MFA, password policies, temporary passwords, brute-force lockout and (later) SSO/identity providers keep working with no application code.
- The brand appears after one small same-origin request. The brand name is hidden until it is known (or 1.5 s pass) to avoid a flash of the wrong name; colours flash from neutral defaults to the tenant colours only on the very first paint.
- The logo is shown when the bootstrap's `logo_url` is a same-origin path; uploads arrive with the asset route (P2-C03).
- We maintain a template that copies Keycloak's structure; on a Keycloak major upgrade the theme must be re-checked against the new base `template.ftl`. The smoke test asserts the theme and its assets are served.
- Email templates and the account console are not themed yet.
