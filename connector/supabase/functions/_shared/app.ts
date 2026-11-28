// Routes one request: the protected-resource metadata, then the token check, then MCP.
import type { JWTVerifyGetKey } from "jose";
import { type AuthResult, checkToken, MISSING_TOKEN } from "./auth.ts";
import { ISSUER, MCP_URL, RESOURCE_METADATA_URL } from "./config.ts";

export type AppDeps = {
	keys: JWTVerifyGetKey;
	// Read per request, so a changed secret applies as soon as the function's environment shows it.
	ownerId: string;
	// Serves an authenticated MCP request; built from tools.ts in production, faked in tests.
	mcp: (request: Request, auth: Extract<AuthResult, { ok: true }>) => Promise<Response>;
};

const METADATA = JSON.stringify({
	authorization_servers: [ISSUER],
	bearer_methods_supported: ["header"],
	resource: MCP_URL,
});

function json(body: string, status: number, headers: Record<string, string> = {}) {
	return new Response(body, { headers: { "Content-Type": "application/json", ...headers }, status });
}

export async function handle(request: Request, deps: AppDeps): Promise<Response> {
	const path = new URL(request.url).pathname;
	if (path.endsWith("/.well-known/oauth-protected-resource")) {
		if (request.method !== "GET") return json('{"error":"method not allowed"}', 405);
		return json(METADATA, 200, { "Cache-Control": "max-age=300" });
	}
	if (!path.endsWith("/hub/mcp")) return json('{"error":"not found"}', 404);

	const auth = await checkToken(request.headers.get("authorization"), deps.keys, { issuer: ISSUER, ownerId: deps.ownerId });
	if (!auth.ok) {
		// Client ids are not secret; logging a refused one shows which app was turned away.
		console.log(JSON.stringify({ auth: auth.reason, client_id: auth.clientId }));
		if (auth.status === 401) {
			// RFC 6750: no error code when the request carried no token, invalid_token when it did.
			const error = auth.reason === MISSING_TOKEN ? "" : ', error="invalid_token"';
			return json('{"error":"invalid_token"}', 401, {
				"WWW-Authenticate": `Bearer resource_metadata="${RESOURCE_METADATA_URL}"${error}`,
			});
		}
		if (auth.status === 403) return json('{"error":"insufficient_scope"}', 403);
		return json('{"error":"temporarily unavailable"}', 503, { "Retry-After": "5" });
	}
	return deps.mcp(request, auth);
}
