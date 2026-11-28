// Settings that are not secret, from your context-hub config (scripts/settings.mjs writes settings.ts).
// Secrets come from the function's environment: see docs/setup-steps.md.
import { SETTINGS } from "./settings.ts";

export const PROJECT_REF = SETTINGS.SUPABASE_PROJECT_REF;
export const SUPABASE_URL = SETTINGS.SUPABASE_URL;
// Public by design (Supabase's browser key); only the approve page uses it.
export const SUPABASE_PUBLISHABLE_KEY = SETTINGS.SUPABASE_PUBLISHABLE_KEY;
// Supabase Auth's OAuth 2.1 server: the issuer in every token, and the authorization server MCP clients use.
export const ISSUER = `${SUPABASE_URL}/auth/v1`;
export const JWKS_URL = `${ISSUER}/.well-known/jwks.json`;
// The MCP endpoint is also the resource identifier (RFC 9728).
export const MCP_URL = `${SUPABASE_URL}/functions/v1/hub/mcp`;
export const RESOURCE_METADATA_URL = `${SUPABASE_URL}/functions/v1/hub/.well-known/oauth-protected-resource`;

export const HUB_OWNER = SETTINGS.GITHUB_OWNER;
export const HUB_REPO = SETTINGS.HUB_REPO;
export const INBOX_REPO = SETTINGS.INBOX_REPO;
export const HUB_BRANCH = SETTINGS.HUB_BRANCH;
// The hub's generated search index branch; the shared fixture checks the hub agrees.
export const INDEX_BRANCH = "search-index";
// Note dates use this time zone (an IANA name).
export const TIME_ZONE = SETTINGS.TIME_ZONE;
// Who commits saved notes. With no email, GitHub records the inbox token's owner.
export const COMMITTER = SETTINGS.COMMITTER_EMAIL ? { email: SETTINGS.COMMITTER_EMAIL, name: SETTINGS.COMMITTER_NAME || "hub-mcp" } : null;
