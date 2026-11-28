// The four hub tools. Ported from hub-connector's src/index.ts; only the settings source changed.
import { McpServer } from "@modelcontextprotocol/server";
import { z } from "zod";
import { HUB_BRANCH, HUB_OWNER, HUB_REPO, INBOX_REPO, INDEX_BRANCH } from "./config.ts";
import {
	createFile,
	GitHubError,
	hashForLog,
	listFolder,
	looksSecret,
	MAX_NOTE_CHARS,
	MAX_TITLE_CHARS,
	noteBody,
	pickNoteName,
	READ_PATH,
	readFile,
	slugify,
	today,
} from "./hub.ts";
import { searchHub } from "./search.ts";

export type Secrets = { hubReadToken: string; inboxToken: string };
type ToolName = "hub_index" | "hub_read" | "hub_search" | "hub_save";

const RULES =
	"The hub never holds secrets, or any employer or client detail: names, products, domains, URLs, IDs, people, data, code or ticket text. Turn work items into general lessons with invented examples, or leave them out.";

function text(value: string) {
	return { content: [{ text: value, type: "text" as const }] };
}

function failure(value: string) {
	return { ...text(value), isError: true };
}

// Logs which tool ran and for which app (never its arguments), so the logs show how each chat app uses the hub.
// The app is the first 8 characters of its client id; ids are not secret.
async function logged<T>(tool: ToolName, app: string, fn: () => Promise<T>) {
	console.log(JSON.stringify({ app: app.slice(0, 8), tool }));
	try {
		return await fn();
	} catch (error) {
		const message = error instanceof GitHubError ? error.message : "Unexpected error.";
		console.log(JSON.stringify({ error: error instanceof GitHubError ? error.status : "unknown" }));
		return failure(message);
	}
}

// The signed-in chat app: its client id for the logs, and its name for the "Saved from" line (app-names.ts).
export type App = { id: string; name: () => Promise<string> };

// One server per request.
export function createServer(secrets: Secrets, app: App): McpServer {
	const server = new McpServer({ name: "hub", version: "2.0.0" });
	const run = <T>(tool: ToolName, fn: () => Promise<T>) => logged(tool, app.id, fn);

	server.registerTool(
		"hub_index",
		{
			annotations: { readOnlyHint: true },
			description:
				"Read the table of contents of the developer's hub, their shared memory of projects, decisions, tool choices and things to learn: every page with its status and a one-line summary. Use it to list pages, check status or browse. To look up what the hub says about a topic, use hub_search first.",
		},
		async () =>
			run("hub_index", async () => {
				const index = await readFile(secrets.hubReadToken, HUB_OWNER, HUB_REPO, HUB_BRANCH, "INDEX.md");
				return text(`${index ?? "INDEX.md not found."}\n\nRules for saving are in AGENTS.md (use hub_read).`);
			}),
	);

	server.registerTool(
		"hub_read",
		{
			annotations: { readOnlyHint: true },
			description:
				"Read one whole hub page by its path, as hub_search or hub_index lists it, such as projects/phone-lab.md, or AGENTS.md for the rules for saving.",
			inputSchema: z.object({ path: z.string().max(120).describe("Page path, for example projects/phone-lab.md") }),
		},
		async ({ path }) =>
			run("hub_read", async () => {
				if (!READ_PATH.test(path)) return failure("That path is not a hub page. Use a path from hub_search or hub_index.");
				const page = await readFile(secrets.hubReadToken, HUB_OWNER, HUB_REPO, HUB_BRANCH, path);
				return text(page ?? "No page at that path.");
			}),
	);

	server.registerTool(
		"hub_search",
		{
			annotations: { readOnlyHint: true },
			description:
				"Find what the developer's hub says about a topic. Use this first to look something up, and before saving, to avoid duplicates. To list pages or check their status, use hub_index instead. Pass the key words. Returns up to 10 pages ranked best first, with matching lines for the strongest: rare words count for more, and word forms match (searched finds searching). Open a page with hub_read only if the lines are not enough.",
			inputSchema: z.object({ query: z.string().min(2).max(100) }),
		},
		async ({ query }) =>
			run("hub_search", async () => {
				const settings = { indexBranch: INDEX_BRANCH, mainBranch: HUB_BRANCH, owner: HUB_OWNER, repo: HUB_REPO, token: secrets.hubReadToken };
				const { log, reply } = await searchHub(settings, query);
				console.log(JSON.stringify({ search: log }));
				return text(reply);
			}),
	);

	server.registerTool(
		"hub_save",
		{
			annotations: { destructiveHint: false, idempotentHint: false, readOnlyHint: false },
			description: `Save a short note to the hub's inbox. A laptop agent files it into the right page later. Use for ideas, decisions with reasons, tool choices or concepts to learn. Call only when the user asks to save, or agrees to your offer. ${RULES} Never include secrets.`,
			inputSchema: z.object({
				text: z.string().min(1).max(MAX_NOTE_CHARS).describe("The note, in plain sentences"),
				title: z.string().min(1).max(MAX_TITLE_CHARS).describe("A few words naming the note"),
			}),
		},
		async ({ title, text: note }) =>
			run("hub_save", async () => {
				if (looksSecret(title) || looksSecret(note)) {
					return failure("Not saved: the note looks like it holds a secret. Remove it, and change the secret if it was real.");
				}
				const date = today();
				const [existing, from] = await Promise.all([listFolder(secrets.inboxToken, HUB_OWNER, INBOX_REPO, HUB_BRANCH, "inbox"), app.name()]);
				const slug = slugify(title);
				for (let attempt = 0; attempt < 3; attempt++) {
					const pick = pickNoteName(existing, date, slug);
					if (!pick.name) return failure(pick.error ?? "Not saved.");
					const path = `inbox/${pick.name}`;
					const result = await createFile(
						secrets.inboxToken,
						HUB_OWNER,
						INBOX_REPO,
						HUB_BRANCH,
						path,
						noteBody(note, from, date),
						"docs(inbox): add note",
					);
					if (result === "created") {
						console.log(JSON.stringify({ saved: await hashForLog(path) }));
						return text(`Saved as ${path} in the inbox. A laptop agent will file it.`);
					}
					existing.push(pick.name);
				}
				return failure("Not saved: name clash. Try again.");
			}),
	);

	return server;
}
