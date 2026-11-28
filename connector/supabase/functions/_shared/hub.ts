// Pure helpers and a small GitHub client for the hub connector.
import { COMMITTER, TIME_ZONE } from "./config.ts";

// The pages search lists. hub.py's PAGE_PATH is the same rule, and the shared search fixture checks both.
export const PAGE_PATH = /^(projects|decisions|tools|learned|inbox)\/[a-z0-9][a-z0-9-]*\.md$/;
// What hub_read opens: those pages, plus the rules and the index.
export const READ_PATH = new RegExp(`${PAGE_PATH.source}|^(AGENTS|INDEX)\\.md$`);
export const DAILY_NOTE_CAP = 20;
export const MAX_NOTE_CHARS = 10000;
export const MAX_TITLE_CHARS = 120;

// Redirect targets of the chat apps. The approve page enables Approve only for these, so a
// stranger's client cannot have the owner's sign-in sent to its own site.
const EXACT_REDIRECTS = new Set([
	"https://claude.ai/api/mcp/auth_callback",
	"https://claude.com/api/mcp/auth_callback",
	"https://chatgpt.com/connector_platform_oauth_redirect",
]);
// Gemini app custom connectors register a per-user path on Google's redirect hosts,
// sending the sandbox and test hosts alongside the main one, each under /r/ and /a/.
const GEMINI_HOSTS = ["oauth-redirect", "oauth-redirect-sandbox", "oauth-redirect-test"];
const PREFIX_REDIRECTS = [
	"https://chatgpt.com/connector/oauth/",
	...GEMINI_HOSTS.flatMap((h) => [`https://${h}.googleusercontent.com/r/`, `https://${h}.googleusercontent.com/a/`]),
];

export function isAllowedRedirect(uri: string): boolean {
	let url: URL;
	try {
		url = new URL(uri);
	} catch {
		return false;
	}
	if (url.username || url.password || url.hash) return false;
	// Claude Code and other native clients use a loopback redirect on any port (RFC 8252).
	if (url.protocol === "http:" && (url.hostname === "localhost" || url.hostname === "127.0.0.1")) {
		return url.pathname === "/callback" && !url.search;
	}
	const bare = `${url.origin}${url.pathname}`;
	if (url.search) return false;
	if (EXACT_REDIRECTS.has(bare)) return true;
	// The URL parser has already resolved any "..", so a prefix check is enough.
	return PREFIX_REDIRECTS.some((p) => bare.startsWith(p) && bare.length > p.length);
}

// A chat app's callback: allowed, and not a loopback one. Every Claude or ChatGPT user shares the same
// callbacks, so this cannot tell the owner's client from a stranger's. Closed registration and approving
// only a connection the owner just started do that (README, Security).
export function isAppRedirect(uri: string): boolean {
	if (!isAllowedRedirect(uri)) return false;
	return new URL(uri).protocol === "https:";
}

// The same check for the URL Supabase returns, which carries the code and state in its query.
export function isAppCallback(redirectUrl: string): boolean {
	try {
		const u = new URL(redirectUrl);
		return isAppRedirect(`${u.origin}${u.pathname}`);
	} catch {
		return false;
	}
}

export function today(now: Date = new Date(), timeZone: string = TIME_ZONE): string {
	return new Intl.DateTimeFormat("en-CA", { timeZone }).format(now);
}

export function slugify(title: string): string {
	const slug = title
		.normalize("NFKD")
		.toLowerCase()
		.replace(/[^a-z0-9]+/g, "-")
		.replace(/^-+|-+$/g, "")
		.slice(0, 50)
		.replace(/-+$/g, "");
	return slug || "note";
}

// Common secret shapes. A match blocks the save; the hub never holds secrets.
const SECRET_PATTERNS: RegExp[] = [
	/\bgh[pousr]_[A-Za-z0-9]{20,}/,
	/\bgithub_pat_[A-Za-z0-9_]{20,}/,
	/\bsk-[A-Za-z0-9_-]{20,}/,
	/\bAKIA[0-9A-Z]{16}\b/,
	/\bxox[abprs]-[A-Za-z0-9-]{10,}/,
	/\bAIza[0-9A-Za-z_-]{30,}/,
	/-----BEGIN [A-Z ]*PRIVATE KEY-----/,
	/\b(pass(word)?|passwd|secret|token|api[_-]?key)\s*[:=]\s*\S{6,}/i,
];

export function looksSecret(text: string): boolean {
	return SECRET_PATTERNS.some((p) => p.test(text));
}

// Pick the first free file name for today, and refuse past the daily cap.
export function pickNoteName(existing: string[], date: string, slug: string): { name?: string; error?: string } {
	const todays = existing.filter((n) => n.startsWith(`${date}-`));
	if (todays.length >= DAILY_NOTE_CAP) {
		return { error: `Daily limit of ${DAILY_NOTE_CAP} notes reached. Try again tomorrow.` };
	}
	const taken = new Set(existing);
	for (let i = 1; i <= DAILY_NOTE_CAP + 1; i++) {
		const name = i === 1 ? `${date}-${slug}.md` : `${date}-${slug}-${i}.md`;
		if (!taken.has(name)) return { name };
	}
	return { error: "No free file name. Use a different title." };
}

export const FALLBACK_APP = "a chat app";

// The app name comes from the app's own registration, so clean it, and fall back if nothing is left.
export function noteBody(text: string, client: string | undefined, date: string): string {
	const source = (client ?? "").replace(/[^\w .-]/g, "").slice(0, 40).trim() || FALLBACK_APP;
	return `${text.trim()}\n\nSaved from: ${source} on ${date}\n`;
}

export function toBase64(text: string): string {
	const bytes = new TextEncoder().encode(text);
	let bin = "";
	for (let i = 0; i < bytes.length; i += 0x8000) {
		bin += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
	}
	return btoa(bin);
}

export async function hashForLog(text: string): Promise<string> {
	const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text));
	return [...new Uint8Array(digest).slice(0, 6)].map((b) => b.toString(16).padStart(2, "0")).join("");
}

// GitHub client. Plain fetch keeps the bundle small.
export class GitHubError extends Error {
	constructor(
		public status: number,
		message: string,
	) {
		super(message);
	}
}

export async function gh(token: string, path: string, init: RequestInit = {}): Promise<Response> {
	const res = await fetch(`https://api.github.com${path}`, {
		...init,
		headers: {
			Accept: "application/vnd.github+json",
			Authorization: `Bearer ${token}`,
			"User-Agent": "hub-connector",
			"X-GitHub-Api-Version": "2022-11-28",
			...(init.headers ?? {}),
		},
	});
	if (res.status === 401) {
		throw new GitHubError(401, "GitHub refused the connector's token. It may have expired: create a new one and update the Supabase secret.");
	}
	return res;
}

export function fromBase64(b64: string): string {
	const bin = atob(b64.replace(/\s/g, ""));
	const bytes = new Uint8Array(bin.length);
	for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
	return new TextDecoder().decode(bytes);
}

export async function readFile(token: string, owner: string, repo: string, branch: string, path: string): Promise<string | null> {
	// The contents API follows a symlink to its target, so check the entry type in the folder listing first.
	const slash = path.lastIndexOf("/");
	const folder = slash === -1 ? "" : path.slice(0, slash);
	const name = path.slice(slash + 1);
	const list = await gh(token, `/repos/${owner}/${repo}/contents/${folder}?ref=${encodeURIComponent(branch)}`);
	if (list.status === 404) return null;
	if (!list.ok) throw new GitHubError(list.status, `GitHub returned ${list.status} reading the hub.`);
	const entries = (await list.json()) as { name: string; type: string }[];
	if (!Array.isArray(entries) || !entries.some((e) => e.name === name && e.type === "file")) return null;

	const res = await gh(token, `/repos/${owner}/${repo}/contents/${path}?ref=${encodeURIComponent(branch)}`);
	if (res.status === 404) return null;
	if (!res.ok) throw new GitHubError(res.status, `GitHub returned ${res.status} reading the hub.`);
	const body = (await res.json()) as { type?: string; encoding?: string; content?: string };
	if (body.type !== "file" || body.encoding !== "base64" || typeof body.content !== "string") return null;
	return fromBase64(body.content);
}

export async function listFolder(token: string, owner: string, repo: string, branch: string, folder: string): Promise<string[]> {
	const res = await gh(token, `/repos/${owner}/${repo}/contents/${folder}?ref=${encodeURIComponent(branch)}`);
	if (res.status === 404) return [];
	if (!res.ok) throw new GitHubError(res.status, `GitHub returned ${res.status} listing the inbox.`);
	const items = (await res.json()) as { name: string; type: string }[];
	return items.filter((i) => i.type === "file").map((i) => i.name);
}


export async function createFile(
	token: string,
	owner: string,
	repo: string,
	branch: string,
	path: string,
	content: string,
	message: string,
): Promise<"created" | "exists"> {
	const res = await gh(token, `/repos/${owner}/${repo}/contents/${path}`, {
		body: JSON.stringify({ ...(COMMITTER ? { author: COMMITTER, committer: COMMITTER } : {}), branch, content: toBase64(content), message }),
		method: "PUT",
	});
	// Without a sha, GitHub refuses to replace an existing file, so a race never overwrites.
	if (res.status === 422 || res.status === 409) {
		const detail = await res.text();
		// GitHub's reply for an existing file: "sha" wasn't supplied.
		if (/sha.{0,4} (wasn't|was not) supplied/i.test(detail)) return "exists";
		throw new GitHubError(res.status, `GitHub returned ${res.status} saving the note.`);
	}
	if (!res.ok) throw new GitHubError(res.status, `GitHub returned ${res.status} saving the note.`);
	return "created";
}
