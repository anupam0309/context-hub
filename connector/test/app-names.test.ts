import { afterEach, describe, expect, it, vi } from "vitest";
import { appNames, defaultSecretKey, FALLBACK_APP } from "../supabase/functions/_shared/app-names.ts";
import { ISSUER } from "../supabase/functions/_shared/config.ts";

const ID = "9f1f6f4c-4004-5923-0875-726373341643";
const KEY = "sb_secret_test";

function answering(...responses: Response[]) {
	const calls: { url: string; headers: Headers; signal?: AbortSignal | null }[] = [];
	const fetchFn = vi.fn(async (url: string | URL | Request, init?: RequestInit) => {
		calls.push({ headers: new Headers(init?.headers), signal: init?.signal, url: String(url) });
		const next = responses.shift();
		if (!next) throw new TypeError("fetch failed");
		return next;
	}) as unknown as typeof fetch;
	return { calls, fetchFn };
}

afterEach(() => vi.restoreAllMocks());

describe("defaultSecretKey", () => {
	it("reads the default key from Supabase's JSON object, and gives nothing for anything else", () => {
		expect(defaultSecretKey(JSON.stringify({ default: KEY, other: "x" }))).toBe(KEY);
		for (const raw of [undefined, "", "not json", "null", '{"other":"x"}', '{"default":3}']) expect(defaultSecretKey(raw)).toBe("");
	});
});

describe("appNames", () => {
	it("asks the Auth admin API with the secret key, and remembers the name", async () => {
		const { calls, fetchFn } = answering(Response.json({ client_id: ID, client_name: " Claude " }));
		const name = appNames(KEY, fetchFn);
		expect(await name(ID)).toBe("Claude");
		expect(await name(ID)).toBe("Claude");
		expect(calls).toHaveLength(1);
		expect(calls[0].url).toBe(`${ISSUER}/admin/oauth/clients/${ID}`);
		expect(calls[0].headers.get("apikey")).toBe(KEY);
		expect(calls[0].headers.get("authorization")).toBe(`Bearer ${KEY}`);
		// The time limit is what keeps a slow lookup from holding up hub_save.
		expect(calls[0].signal).toBeInstanceOf(AbortSignal);
	});

	it("shows Gemini for the name Gemini registers, and keeps other names as they are", async () => {
		const { fetchFn } = answering(Response.json({ client_name: "Google" }), Response.json({ client_name: "constructor" }));
		const name = appNames(KEY, fetchFn);
		expect(await name(ID)).toBe("Gemini");
		expect(await name("0b5f3f3e-0758-9952-4057-edecbbfcefdc")).toBe("constructor");
	});

	it("falls back without asking when there is no key or the id is not a UUID, and says why in the log", async () => {
		const logged = vi.spyOn(console, "log").mockImplementation(() => undefined);
		const { calls, fetchFn } = answering();
		expect(await appNames("", fetchFn)(ID)).toBe(FALLBACK_APP);
		for (const id of ["", "../users", `${ID}/x`, "cid-claude"]) expect(await appNames(KEY, fetchFn)(id)).toBe(FALLBACK_APP);
		expect(calls).toHaveLength(0);
		const reasons = JSON.stringify(logged.mock.calls);
		expect(reasons).toContain("no key");
		expect(reasons).toContain("bad client id");
	});

	it("falls back on an error answer, a nameless client or no network, and tries again next time", async () => {
		vi.spyOn(console, "log").mockImplementation(() => undefined);
		const { calls, fetchFn } = answering(new Response("no", { status: 404 }), Response.json({ client_name: "" }));
		const name = appNames(KEY, fetchFn);
		expect(await name(ID)).toBe(FALLBACK_APP);
		expect(await name(ID)).toBe(FALLBACK_APP);
		expect(await name(ID)).toBe(FALLBACK_APP);
		expect(calls).toHaveLength(3);
	});

	it("never logs the key", async () => {
		const logged = vi.spyOn(console, "log").mockImplementation(() => undefined);
		const { fetchFn } = answering(new Response("no", { status: 401 }));
		const name = appNames(KEY, fetchFn);
		await name(ID);
		await name(ID);
		expect(logged).toHaveBeenCalled();
		expect(JSON.stringify(logged.mock.calls)).not.toContain(KEY);
	});
});
