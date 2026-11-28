// Edge Function entry. Deployed with gateway JWT verification off: app.ts checks every token itself,
// because MCP clients need a 401 with WWW-Authenticate to find the sign-in server.
import { createMcpHandler } from "@modelcontextprotocol/server";
import { createRemoteJWKSet } from "jose";
import { appNames, defaultSecretKey } from "../_shared/app-names.ts";
import { handle } from "../_shared/app.ts";
import { JWKS_URL } from "../_shared/config.ts";
import { createServer } from "../_shared/tools.ts";

const env = (name: string) => Deno.env.get(name) ?? "";
const secrets = { hubReadToken: env("HUB_READ_TOKEN"), inboxToken: env("INBOX_TOKEN") };
// Cached in the worker between requests; jose refetches when a token names an unknown key.
const keys = createRemoteJWKSet(new URL(JWKS_URL), { timeoutDuration: 3000 });
// SUPABASE_SECRET_KEYS is one of the secrets Supabase gives every function.
const appName = appNames(defaultSecretKey(env("SUPABASE_SECRET_KEYS")));

const mcpHandler = createMcpHandler(({ authInfo }) => {
	const id = authInfo?.clientId ?? "";
	return createServer(secrets, { id, name: () => appName(id) });
});

Deno.serve((request) =>
	handle(request, {
		keys,
		mcp: (req, auth) => mcpHandler.fetch(req, { authInfo: { clientId: auth.clientId, expiresAt: auth.expiresAt, scopes: [], token: auth.token } }),
		// Per request, so a changed secret applies as soon as the function's environment shows it.
		ownerId: env("OWNER_USER_ID"),
	}),
);
