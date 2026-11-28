// hub_save through the real MCP handler, with GitHub faked at the fetch boundary.
import { createMcpHandler } from "@modelcontextprotocol/server";
import { afterEach, describe, expect, it, vi } from "vitest";
import { appNames } from "../supabase/functions/_shared/app-names.ts";
import { HUB_OWNER, INBOX_REPO, MCP_URL } from "../supabase/functions/_shared/config.ts";
import { type App, createServer } from "../supabase/functions/_shared/tools.ts";

const CLIENT = "0b7f6a0e-6807-8cea-9bea-5763990082dc";
const secrets = { hubReadToken: "read-token", inboxToken: "inbox-token" };

// GitHub: an empty inbox folder, then a created file. Returns the saved note's text.
function fakeGitHub() {
	const saved: string[] = [];
	vi.stubGlobal(
		"fetch",
		vi.fn(async (url: string | URL | Request, init?: RequestInit) => {
			const u = String(url);
			if (init?.method === "PUT" && u.includes(`/repos/${HUB_OWNER}/${INBOX_REPO}/contents/inbox/`)) {
				const { content } = JSON.parse(String(init.body)) as { content: string };
				saved.push(new TextDecoder().decode(Uint8Array.from(atob(content), (c) => c.charCodeAt(0))));
				return Response.json({}, { status: 201 });
			}
			if (u.includes(`/repos/${HUB_OWNER}/${INBOX_REPO}/contents/inbox`)) return Response.json([]);
			throw new TypeError(`unexpected fetch ${u}`);
		}),
	);
	return saved;
}

async function save(app: App) {
	const handler = createMcpHandler(() => createServer(secrets, app));
	const body = { id: 1, jsonrpc: "2.0", method: "tools/call", params: { arguments: { text: "A test note.", title: "Test note" }, name: "hub_save" } };
	const res = await handler.fetch(
		new Request(MCP_URL, {
			body: JSON.stringify(body),
			headers: { Accept: "application/json, text/event-stream", "Content-Type": "application/json", "MCP-Protocol-Version": "2025-06-18" },
			method: "POST",
		}),
		{ authInfo: { clientId: app.id, scopes: [], token: "t" } },
	);
	const raw = await res.text();
	const json = raw.trimStart().startsWith("{") ? raw : (raw.split("\n").find((l) => l.startsWith("data: ")) ?? "").slice(6);
	return JSON.parse(json) as { result?: { isError?: boolean; content: { text: string }[] } };
}

afterEach(() => {
	vi.unstubAllGlobals();
	vi.restoreAllMocks();
});

describe("hub_save", () => {
	it("saves the note with the app's name and logs the tool with the app's short id", async () => {
		const logged = vi.spyOn(console, "log").mockImplementation(() => undefined);
		const saved = fakeGitHub();
		const reply = await save({ id: CLIENT, name: async () => "Gemini" });
		expect(reply.result?.isError).toBeFalsy();
		expect(reply.result?.content[0].text).toMatch(/^Saved as inbox\/\d{4}-\d{2}-\d{2}-test-note\.md/);
		expect(saved).toHaveLength(1);
		expect(saved[0]).toMatch(/^A test note\.\n\nSaved from: Gemini on \d{4}-\d{2}-\d{2}\n$/);
		const logs = JSON.stringify(logged.mock.calls);
		expect(logs).toContain(JSON.stringify({ app: "0b7f6a0e", tool: "hub_save" }).replace(/"/g, '\\"'));
		// Logs never hold the note's title or text.
		expect(logs).not.toContain("A test note");
		expect(logs).not.toContain("Test note");
	});

	it("still saves when the name lookup fails, as 'a chat app'", async () => {
		vi.spyOn(console, "log").mockImplementation(() => undefined);
		const saved = fakeGitHub();
		const down = (async () => {
			throw new TypeError("fetch failed");
		}) as unknown as typeof fetch;
		const name = appNames("sb_secret_test", down);
		const reply = await save({ id: CLIENT, name: () => name(CLIENT) });
		expect(reply.result?.isError).toBeFalsy();
		expect(saved[0]).toContain("Saved from: a chat app on ");
	});

	it("tells the app to save only when the user asks or agrees", async () => {
		const handler = createMcpHandler(() => createServer(secrets, { id: CLIENT, name: async () => "Gemini" }));
		const res = await handler.fetch(
			new Request(MCP_URL, {
				body: JSON.stringify({ id: 1, jsonrpc: "2.0", method: "tools/list", params: {} }),
				headers: { Accept: "application/json, text/event-stream", "Content-Type": "application/json", "MCP-Protocol-Version": "2025-06-18" },
				method: "POST",
			}),
			{ authInfo: { clientId: CLIENT, scopes: [], token: "t" } },
		);
		const raw = await res.text();
		const json = raw.trimStart().startsWith("{") ? raw : (raw.split("\n").find((l) => l.startsWith("data: ")) ?? "").slice(6);
		const { result } = JSON.parse(json) as { result: { tools: { name: string; description: string }[] } };
		const tool = result.tools.find((t) => t.name === "hub_save");
		expect(tool?.description).toContain("Call only when the user asks to save, or agrees to your offer.");
	});
});
