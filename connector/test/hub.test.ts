import { describe, expect, it } from "vitest";
import {
	fromBase64,
	isAllowedRedirect,
	isAppCallback,
	isAppRedirect,
	looksSecret,
	noteBody,
	pickNoteName,
	READ_PATH,
	slugify,
	toBase64,
	today,
} from "../supabase/functions/_shared/hub.ts";

describe("base64", () => {
	it("round-trips Unicode text", () => {
		const text = "Phone lab: ₹2,000 a month, नमस्ते";
		expect(fromBase64(toBase64(text))).toBe(text);
	});
});

describe("isAllowedRedirect", () => {
	it("accepts the known AI app callbacks", () => {
		expect(isAllowedRedirect("https://claude.ai/api/mcp/auth_callback")).toBe(true);
		expect(isAllowedRedirect("https://claude.com/api/mcp/auth_callback")).toBe(true);
		expect(isAllowedRedirect("https://chatgpt.com/connector_platform_oauth_redirect")).toBe(true);
		expect(isAllowedRedirect("https://chatgpt.com/connector/oauth/abc123")).toBe(true);
		expect(isAllowedRedirect("https://oauth-redirect.googleusercontent.com/r/abc123")).toBe(true);
		expect(isAllowedRedirect("https://oauth-redirect-sandbox.googleusercontent.com/r/abc123")).toBe(true);
		expect(isAllowedRedirect("https://oauth-redirect-test.googleusercontent.com/r/abc123")).toBe(true);
		expect(isAllowedRedirect("https://oauth-redirect.googleusercontent.com/a/abc123")).toBe(true);
		expect(isAllowedRedirect("http://localhost:53122/callback")).toBe(true);
		expect(isAllowedRedirect("http://127.0.0.1/callback")).toBe(true);
	});

	it("refuses everything else", () => {
		for (const uri of [
			"https://evil.example/api/mcp/auth_callback",
			"https://claude.ai.evil.example/api/mcp/auth_callback",
			"https://claude.ai/api/mcp/auth_callback?next=https://evil.example",
			"https://user" + "@claude.ai/api/mcp/auth_callback",
			"http://claude.ai/api/mcp/auth_callback",
			"https://chatgpt.com/connector/oauth/",
			"https://chatgpt.com/connector/oauth/../../steal", // the URL parser resolves this to /steal
			"https://oauth-redirect.googleusercontent.com/r/",
			"https://oauth-redirect.googleusercontent.com/other/abc123",
			"https://evil.googleusercontent.com/r/abc123",
			"http://localhost:8080/other",
			"http://localhost.evil.example/callback",
			"not a url",
		]) {
			expect(isAllowedRedirect(uri), uri).toBe(false);
		}
	});

	it("lets the approve page accept only the chat apps' https callbacks, never loopback", () => {
		expect(isAppRedirect("https://claude.ai/api/mcp/auth_callback")).toBe(true);
		expect(isAppRedirect("https://oauth-redirect.googleusercontent.com/r/abc123")).toBe(true);
		expect(isAppRedirect("http://localhost:53122/callback")).toBe(false);
		expect(isAppRedirect("http://127.0.0.1/callback")).toBe(false);
		expect(isAppRedirect("https://evil.example/api/mcp/auth_callback")).toBe(false);
		expect(isAppRedirect("not a url")).toBe(false);
	});

	it("checks a returned callback without its code and state", () => {
		expect(isAppCallback("https://claude.ai/api/mcp/auth_callback?code=abc&state=xyz")).toBe(true);
		expect(isAppCallback("https://evil.example/cb?code=abc")).toBe(false);
		expect(isAppCallback("http://localhost:5555/callback?code=abc")).toBe(false);
		expect(isAppCallback("")).toBe(false);
	});
});

describe("READ_PATH", () => {
	it("allows hub pages only", () => {
		expect(READ_PATH.test("projects/phone-lab.md")).toBe(true);
		expect(READ_PATH.test("AGENTS.md")).toBe(true);
		expect(READ_PATH.test("decisions/2026-11-05-split-repos-by-job.md")).toBe(true);
		expect(READ_PATH.test("scripts/hub.py")).toBe(false);
		expect(READ_PATH.test("raw/export.md")).toBe(false);
		expect(READ_PATH.test("projects/../.githooks/pre-push")).toBe(false);
		expect(READ_PATH.test(".github/workflows/check.yml")).toBe(false);
	});
});

describe("slugify and today", () => {
	it("makes a safe slug with a fallback", () => {
		expect(slugify("Test voice commands on the spare phone!")).toBe("test-voice-commands-on-the-spare-phone");
		expect(slugify("नमस्ते")).toBe("note");
		expect(slugify("a".repeat(80)).length).toBe(50);
	});

	it("uses the India date", () => {
		expect(today(new Date("2026-11-07T20:00:00Z"), "Asia/Tokyo")).toBe("2026-11-08");
		expect(today(new Date("2026-11-07T20:00:00Z"), "UTC")).toBe("2026-11-07");
	});
});

describe("looksSecret", () => {
	// Samples are split so secret scanners do not flag this file.
	it("catches common secret shapes", () => {
		expect(looksSecret("my token " + "ghp_" + "a".repeat(30))).toBe(true);
		expect(looksSecret("key " + "sk-" + "ant-" + "b".repeat(30))).toBe(true);
		expect(looksSecret("AKIA" + "ABCDEFGHIJKLMNOP")).toBe(true);
		expect(looksSecret("password" + ": hunter22")).toBe(true);
	});

	it("lets ordinary notes through", () => {
		expect(looksSecret("We chose ntfy over email for alerts, because push is instant.")).toBe(false);
		expect(looksSecret("Rotate the token every year.")).toBe(false);
	});
});

describe("pickNoteName", () => {
	it("adds a suffix on a clash and caps the day", () => {
		expect(pickNoteName([], "2026-11-08", "idea").name).toBe("2026-11-08-idea.md");
		expect(pickNoteName(["2026-11-08-idea.md"], "2026-11-08", "idea").name).toBe("2026-11-08-idea-2.md");
		const full = Array.from({ length: 20 }, (_, i) => `2026-11-08-n${i}.md`);
		expect(pickNoteName(full, "2026-11-08", "idea").error).toMatch(/Daily limit/);
		expect(pickNoteName(full, "2026-11-09", "idea").name).toBe("2026-11-09-idea.md");
	});
});

describe("noteBody", () => {
	it("records the source", () => {
		expect(noteBody(" hello ", "Claude", "2026-11-08")).toBe("hello\n\nSaved from: Claude on 2026-11-08\n");
		expect(noteBody("x", undefined, "2026-11-08")).toContain("Saved from: a chat app");
		// A registered name with nothing left after cleaning falls back instead of leaving a blank.
		expect(noteBody("x", "クロード", "2026-11-08")).toContain("Saved from: a chat app on");
		expect(noteBody("x", "  ", "2026-11-08")).toContain("Saved from: a chat app on");
	});
});
