// Who may call the hub: tokens from Supabase Auth's OAuth server, for the owner, issued to an app.
// Which apps exist is settled earlier: registration opens only while connecting one, and the approve
// page enables Approve only for chat-app callbacks (README, Security).
import { errors, jwtVerify, type JWTVerifyGetKey } from "jose";

export type AuthResult =
	| { ok: true; clientId: string; token: string; expiresAt?: number }
	| { ok: false; status: 401 | 403 | 503; reason: string; clientId?: string };

export type AuthSettings = { issuer: string; ownerId: string };

// The reason when no token was sent: app.ts then omits error="invalid_token" (RFC 6750).
export const MISSING_TOKEN = "missing token";

// The key set could not be fetched or read: a network error, a timeout, or a non-200 or non-JSON answer
// (jose reports those as a plain JOSEError, code ERR_JOSE_GENERIC). Token problems have their own codes.
function keysUnavailable(error: unknown): boolean {
	if (!(error instanceof errors.JOSEError)) return true;
	return error instanceof errors.JWKSTimeout || error instanceof errors.JWKSInvalid || error.code === "ERR_JOSE_GENERIC";
}

// 401: no usable token, so the app should sign in. 403: a valid token for the wrong user or app.
// 503: the signing keys could not be fetched, so the app should retry rather than sign in again.
export async function checkToken(authorization: string | null, keys: JWTVerifyGetKey, s: AuthSettings): Promise<AuthResult> {
	const match = /^Bearer\s+(\S+)$/i.exec(authorization ?? "");
	if (!match) return { ok: false, reason: MISSING_TOKEN, status: 401 };
	const token = match[1];
	let payload: Record<string, unknown>;
	try {
		({ payload } = await jwtVerify(token, keys, { algorithms: ["ES256"], issuer: s.issuer, requiredClaims: ["exp", "sub"] }));
	} catch (error) {
		if (keysUnavailable(error)) return { ok: false, reason: "signing keys unavailable", status: 503 };
		return { ok: false, reason: (error as errors.JOSEError).code, status: 401 };
	}
	const clientId = typeof payload.client_id === "string" ? payload.client_id : "";
	if (!s.ownerId || payload.sub !== s.ownerId) return { clientId, ok: false, reason: "not the owner", status: 403 };
	// The approve page's own sign-in also yields owner tokens, but without client_id: not for MCP.
	if (!clientId) return { ok: false, reason: "not an app token", status: 403 };
	return { clientId, expiresAt: typeof payload.exp === "number" ? payload.exp : undefined, ok: true, token };
}
