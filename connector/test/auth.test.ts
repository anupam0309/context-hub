import { createLocalJWKSet, createRemoteJWKSet, customFetch, exportJWK, generateKeyPair, type JWTVerifyGetKey, SignJWT } from "jose";
import { beforeAll, describe, expect, it, vi } from "vitest";
import { handle } from "../supabase/functions/_shared/app.ts";
import { checkToken } from "../supabase/functions/_shared/auth.ts";
import { ISSUER, MCP_URL, RESOURCE_METADATA_URL } from "../supabase/functions/_shared/config.ts";

const OWNER = "owner-uuid";
let keys: JWTVerifyGetKey;
let privateKey: CryptoKey;
let otherKey: CryptoKey;

beforeAll(async () => {
	const pair = await generateKeyPair("ES256");
	privateKey = pair.privateKey as CryptoKey;
	otherKey = (await generateKeyPair("ES256")).privateKey as CryptoKey;
	const jwk = { ...(await exportJWK(pair.publicKey)), alg: "ES256", kid: "k1" };
	keys = createLocalJWKSet({ keys: [jwk] });
});

function token(claims: Record<string, unknown>, opts: { key?: CryptoKey; issuer?: string; exp?: string | number } = {}) {
	return new SignJWT({ client_id: "cid-claude", ...claims })
		.setProtectedHeader({ alg: "ES256", kid: "k1" })
		.setSubject(String(claims.sub ?? OWNER))
		.setIssuer(opts.issuer ?? ISSUER)
		.setIssuedAt()
		.setExpirationTime(opts.exp ?? "5m")
		.sign(opts.key ?? privateKey);
}

const settings = () => ({ issuer: ISSUER, ownerId: OWNER });

describe("checkToken", () => {
	it("accepts the owner's token from any app the owner approved, with no list to update", async () => {
		const r = await checkToken(`Bearer ${await token({})}`, keys, settings());
		expect(r).toMatchObject({ clientId: "cid-claude", ok: true });
		const reconnected = await checkToken(`Bearer ${await token({ client_id: "cid-claude-again" })}`, keys, settings());
		expect(reconnected).toMatchObject({ clientId: "cid-claude-again", ok: true });
	});

	it("asks for sign-in (401) when the token is missing, broken, expired, from another issuer or signed by another key", async () => {
		const cases = [
			null,
			"Basic abc",
			"Bearer not.a.jwt",
			`Bearer ${await token({}, { exp: Math.floor(Date.now() / 1000) - 60 })}`,
			`Bearer ${await token({}, { issuer: "https://evil.example/auth/v1" })}`,
			`Bearer ${await token({}, { key: otherKey })}`,
		];
		for (const header of cases) {
			const r = await checkToken(header, keys, settings());
			expect(r.ok ? 0 : r.status, String(header).slice(0, 30)).toBe(401);
		}
	});

	it("asks for sign-in (401) for an unsigned token, another algorithm, or no expiry", async () => {
		const head = btoa(JSON.stringify({ alg: "none", typ: "JWT" })).replace(/=+$/, "");
		const body = btoa(JSON.stringify({ client_id: "cid-claude", exp: 9999999999, iss: ISSUER, sub: OWNER })).replace(/=+$/, "");
		const unsigned = await checkToken(`Bearer ${head}.${body}.`, keys, settings());
		expect(unsigned).toMatchObject({ ok: false, status: 401 });
		const hs256 = await new SignJWT({ client_id: "cid-claude" })
			.setProtectedHeader({ alg: "HS256", kid: "k1" })
			.setSubject(OWNER)
			.setIssuer(ISSUER)
			.setExpirationTime("5m")
			.sign(new TextEncoder().encode("a shared secret that anyone could guess"));
		expect(await checkToken(`Bearer ${hs256}`, keys, settings())).toMatchObject({ ok: false, status: 401 });
		const noExpiry = await new SignJWT({ client_id: "cid-claude" })
			.setProtectedHeader({ alg: "ES256", kid: "k1" })
			.setSubject(OWNER)
			.setIssuer(ISSUER)
			.sign(privateKey);
		expect(await checkToken(`Bearer ${noExpiry}`, keys, settings())).toMatchObject({ ok: false, status: 401 });
	});

	it("refuses (403) another user's token and the owner's browser session token", async () => {
		const wrongUser = await checkToken(`Bearer ${await token({ sub: "someone-else" })}`, keys, settings());
		expect(wrongUser).toMatchObject({ clientId: "cid-claude", ok: false, reason: "not the owner", status: 403 });
		const session = await checkToken(`Bearer ${await token({ client_id: undefined })}`, keys, settings());
		expect(session).toMatchObject({ ok: false, reason: "not an app token", status: 403 });
	});

	it("refuses everyone when the owner id is not set", async () => {
		const r = await checkToken(`Bearer ${await token({})}`, keys, { ...settings(), ownerId: "" });
		expect(r).toMatchObject({ ok: false, status: 403 });
	});

	it("says try again later (503) when the signing keys cannot be fetched", async () => {
		const down: JWTVerifyGetKey = async () => {
			throw new TypeError("fetch failed");
		};
		expect(await checkToken(`Bearer ${await token({})}`, down, settings())).toMatchObject({ ok: false, status: 503 });
		// The real key fetcher, when the key server answers with an error page or bad JSON.
		for (const answer of [new Response("busy", { status: 500 }), new Response("not json", { status: 200 })]) {
			const remote = createRemoteJWKSet(new URL("https://keys.example/jwks.json"), { [customFetch]: async () => answer.clone() });
			expect(await checkToken(`Bearer ${await token({})}`, remote, settings())).toMatchObject({ ok: false, status: 503 });
		}
	});
});

describe("handle", () => {
	const deps = () => ({ keys, mcp: vi.fn(async (_req: Request, _auth: unknown) => new Response("mcp")), ownerId: OWNER });

	it("serves the protected-resource metadata without a token", async () => {
		const res = await handle(new Request(RESOURCE_METADATA_URL), deps());
		expect(res.status).toBe(200);
		expect(await res.json()).toEqual({ authorization_servers: [ISSUER], bearer_methods_supported: ["header"], resource: MCP_URL });
	});

	it("points a request without a token to the metadata, and marks a bad token invalid", async () => {
		const d = deps();
		const res = await handle(new Request(MCP_URL, { method: "POST" }), d);
		expect(res.status).toBe(401);
		expect(res.headers.get("WWW-Authenticate")).toBe(`Bearer resource_metadata="${RESOURCE_METADATA_URL}"`);
		const bad = await handle(new Request(MCP_URL, { headers: { Authorization: "Bearer not.a.jwt" }, method: "POST" }), d);
		expect(bad.headers.get("WWW-Authenticate")).toBe(`Bearer resource_metadata="${RESOURCE_METADATA_URL}", error="invalid_token"`);
		expect(d.mcp).not.toHaveBeenCalled();
	});

	it("asks the app to retry (503 and Retry-After) when the keys are down", async () => {
		const down: JWTVerifyGetKey = async () => {
			throw new TypeError("fetch failed");
		};
		const req = new Request(MCP_URL, { headers: { Authorization: `Bearer ${await token({})}` }, method: "POST" });
		const res = await handle(req, { ...deps(), keys: down });
		expect(res.status).toBe(503);
		expect(res.headers.get("Retry-After")).toBe("5");
	});

	it("passes an allowed request to MCP with the app's client id, and logs no token", async () => {
		const d = deps();
		const logged = vi.spyOn(console, "log").mockImplementation(() => undefined);
		const t = await token({});
		const res = await handle(new Request(MCP_URL, { headers: { Authorization: `Bearer ${t}` }, method: "POST" }), d);
		expect(await res.text()).toBe("mcp");
		expect(d.mcp.mock.calls[0][1]).toMatchObject({ clientId: "cid-claude", ok: true });
		expect(JSON.stringify(logged.mock.calls)).not.toContain(t);
		logged.mockRestore();
	});

	it("logs a refused app's client id, and answers 403", async () => {
		const logged = vi.spyOn(console, "log").mockImplementation(() => undefined);
		const t = await token({ client_id: "cid-stranger", sub: "someone-else" });
		const res = await handle(new Request(MCP_URL, { headers: { Authorization: `Bearer ${t}` }, method: "POST" }), deps());
		expect(res.status).toBe(403);
		expect(JSON.stringify(logged.mock.calls)).toContain("cid-stranger");
		logged.mockRestore();
	});

	it("answers 404 for other paths", async () => {
		const res = await handle(new Request(`${MCP_URL}/../other`), deps());
		expect(res.status).toBe(404);
	});
});
