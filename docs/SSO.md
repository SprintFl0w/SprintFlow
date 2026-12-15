# SSO — OpenID Connect (Authentik / Casdoor)

Single sign-on via generic OpenID Connect. **Entirely optional** — password
login is unaffected and the login page simply doesn't show SSO buttons until
a provider is configured.

---

## 1. Configuration

Add to `backend/.env` (or the deployment env):

```bash
# Authentik — BASE_URL is the application endpoint root
AUTHENTIK_OAUTH2_CLIENT_ID=…
AUTHENTIK_OAUTH2_CLIENT_SECRET=…
AUTHENTIK_OAUTH2_BASE_URL=https://authentik.tld/application/o/sprintflow

# Casdoor — BASE_URL is the origin root
CASDOOR_OAUTH2_CLIENT_ID=…
CASDOOR_OAUTH2_CLIENT_SECRET=…
CASDOOR_OAUTH2_BASE_URL=https://casdoor.tld

# Team mapping (both optional, defaults shown)
SSO_TEAM_SYNC=true            # map provider groups → SprintFlow teams by name
SSO_AUTO_CREATE_TEAMS=false   # create missing teams from group names
```

A provider is *enabled* only when all three of its variables are set. All
endpoints degrade cleanly:

| Without config | Behavior |
|---|---|
| Login page | Password login unaffected; no SSO buttons (`GET /api/config/oauth` omits unconfigured providers) |
| Unknown provider slug | `404 Unknown SSO provider` |
| Known but unconfigured | `400 … SSO is not configured on this server` |

## 2. Provider setup

### Authentik

1. Admin → **Applications → Create** (name e.g. `sprintflow`, slug `sprintflow`).
2. Create an **OAuth2/OpenID Connect provider** with:
   - **Client type**: Confidential
   - **Redirect URI**: `https://<sprintflow-host>/api/auth/oauth/oidc/authentik/callback`
   - **Scopes**: `openid email profile` (add `groups` if you want team sync)
3. Copy the **client ID / secret** into the env; set `AUTHENTIK_OAUTH2_BASE_URL`
   to the application endpoint root (`https://authentik.tld/application/o/sprintflow`).
   Discovery is auto-fetched from `{BASE_URL}/.well-known/openid-configuration`.

#### Legacy callback registrations (`*_OAUTH2_REDIRECT_URL`)

If a provider was already registered with a non-canonical callback path (e.g.
`https://your-app.example.com/user/oauth2/authentik/callback`), the OIDC
spec requires the redirect_uri **we send** to match that registration
byte-for-byte. Two pieces make that work without touching the IdP:

```bash
AUTHENTIK_OAUTH2_REDIRECT_URL=https://your-app.example.com/user/oauth2/authentik/callback
CASDOOR_OAUTH2_REDIRECT_URL=   # same idea for Casdoor
```

- The authorize + token exchange use the override as `redirect_uri`.
- A 302 **alias route** forwards the provider's browser redirect to the
  canonical handler — `OAuthCallbackAliasController`
  (`app/domain/accounts/controllers/_oauth_alias.py`): today
  `/user/oauth2/<legacy-alias>/callback → /api/auth/oauth/oidc/authentik/callback`
  with `?code&state` intact.
- ⚠️ The alias path sits **outside `/api`** — your reverse proxy
  must route it to the backend (the bundled `Caddyfile` matches
  `@backend path … /user/oauth2/*`). Once the IdP registration
  is updated to the canonical callback, clear the env override and the alias
  becomes dormant.

**Example values:**
`AUTHENTIK_OAUTH2_BASE_URL=https://auth.example.com/application/o/sprint`
(slug `sprint` — discovery: `{BASE_URL}/.well-known/openid-configuration`),
`AUTHENTIK_OAUTH2_REDIRECT_URL=https://your-app.example.com/user/oauth2/authentik/callback`.
These ride deployment CI secrets
secrets (`AUTHENTIK_OAUTH2_*`, `CASDOOR_OAUTH2_*`) and are upserted into
`/opt/sprintflow/backend/.env` by `deploy.yml` on every deploy — secrets are
never committed to the repo.

### Casdoor

1. **Applications → Add**: same redirect URI with `casdoor` as the slug:
   `https://<sprintflow-host>/api/auth/oauth/oidc/casdoor/callback`
2. Copy client ID/secret; set `CASDOOR_OAUTH2_BASE_URL=https://casdoor.tld`
   (origin root — discovery lives at `/.well-known/openid-configuration`).
3. Casdoor exposes group/role claims under `roles` — team sync reads that too.

## 3. Sessions

SSO login issues **exactly** what password login does: a JWT access token
plus a refresh-token cookie (sliding sessions, rotation via
`POST /api/access/refresh`, logout revokes the family). The JWT carries
`auth_method: "oauth:<provider>"`, `amr: ["oauth", "external"]`.

Accounts **link by email**: logging in via SSO with the email of an existing
password account attaches the provider to that account (nothing else
changes) — the user can then sign in with either method.

## 4. Superuser configuration

### 4a. Auto-promotion allow-list (default)

`SSO_SUPERUSER_EMAILS` lists emails that are **automatically promoted to
superuser at SSO login** — before the session token is minted, so the very
login that matches carries superuser claims (no re-login needed):

```bash
# default value (ship with the app):
SSO_SUPERUSER_EMAILS=admin@example.com
```

- matching is **case-insensitive** and idempotent (evaluated on every SSO
  login; an existing superuser is left untouched)
- works for both flows: a brand-new SSO-provisioned account AND an existing
  password account logging in via SSO the first time
- **set the variable to an empty string to disable the default list**
  (`SSO_SUPERUSER_EMAILS=`) — then superuser comes only from the explicit
  flows below
- override freely per deployment (the list is comma-separated emails)

### 4b. Explicit flows (always available)

SSO-provisioned accounts are otherwise **always created `is_verified=true,
is_superuser=false`** — SSO never grants privileges automatically (team sync
maps groups to *teams* only, never to privileges). To make an SSO user a
superuser without the allow-list:

### Option B — pre-provision before first login (recommended for known admins)

```bash
cd /opt/sprintflow/backend
uv run app users create-user --email admin@yourdomain.tld --name "Admin" --superuser
# prompts for a password — set one; the admin can keep using SSO and never touch it
```

The admin's first SSO login matches the account by email, links the
provider, and superuser status applies from that first login.

### Option C — promote after first login

Let the person log in with SSO once (account auto-provisioned, non-superuser), then:

```bash
uv run app users promote-to-superuser --email their@email.tld
```

> **Note:** the superuser flag rides the JWT minted at login — the user must
> log out/in (or refresh the session) to pick up the new claims.

### Option D — Admin UI / API

As an existing superuser: **Admin → Users** → edit the user, or:

```
PATCH /api/admin/users/{user_id}   {"is_superuser": true}
```

### What SSO deliberately does *not* do

- No automatic superuser from IdP groups/roles.
- No domain-based escalation (e.g. "anyone from `@yourdomain.tld` is admin").
  Superuser is always an explicit human decision via one of the flows above.

## 5. Team sync (groups → teams)

On every SSO login, provider groups/roles are matched against SprintFlow
teams **by name, case-insensitively**:

- matched teams → the user is added as a **member** (idempotent; re-login
  never duplicates)
- **never removes** memberships when groups disappear
- unmatched groups are skipped unless `SSO_AUTO_CREATE_TEAMS=true`, in which
  case a team is created and the first synced member becomes its owner

Authentik exposes the `groups` claim; Casdoor uses `roles` (list, dict, or
CSV-shaped claims are all handled).

## 6. Testing

```bash
# unit
cd backend && .venv/bin/python -m pytest tests/unit/test_sso_oidc.py -q --no-cov

# live E2E with the mock OIDC IdP (serves Authentik + Casdoor flavors)
.venv/bin/python backend/scripts/mock_oidc.tmp.py 8902 &
# backend with:
#   AUTHENTIK_OAUTH2_CLIENT_ID=sprintflow-e2e AUTHENTIK_OAUTH2_CLIENT_SECRET=e2e-secret
#   AUTHENTIK_OAUTH2_BASE_URL=http://127.0.0.1:8902/application/o/sprintflow
#   CASDOOR_OAUTH2_CLIENT_ID=casdoor-e2e    CASDOOR_OAUTH2_CLIENT_SECRET=e2e-secret
#   CASDOOR_OAUTH2_BASE_URL=http://127.0.0.1:8902
node frontend/sso-e2e.tmp.mjs
```

Covers: authorization-code flow per provider, provisioning, refresh-session
parity, team sync, cross-provider account linking, provider advertisement,
unknown-provider 404.

## 7. Routes (reference)

| Route | Purpose |
|---|---|
| `GET /api/auth/oauth/oidc/{provider}` | Begin authorization (SPA passes `?redirect_url=`) |
| `GET /api/auth/oauth/oidc/{provider}/callback` | Provider redirect target (also the URI to register in the IdP) |
| `GET /api/auth/oauth/providers` | Enabled-provider list |
| `GET /api/config/oauth` | Login-UI config (which buttons to render) |
| `GET /api/profile/oauth/accounts` | Current user's linked providers |
