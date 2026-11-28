import { readFileSync } from "node:fs";
import { join } from "node:path";
import { afterEach, describe, expect, it, vi } from "vitest";
import { INDEX_BRANCH } from "../supabase/functions/_shared/config.ts";
import { fts5HasTerm, fts5Terms } from "../supabase/functions/_shared/fts5.ts";
import { PAGE_PATH, READ_PATH } from "../supabase/functions/_shared/hub.ts";
import {
	B,
	byCodePoint,
	INDEX_FORMAT,
	K1,
	matchingLines,
	NO_MATCH,
	pagesWithLines,
	queryTerms,
	rank,
	searchHub,
	shardOf,
	UNAVAILABLE,
	type IndexDocs,
	type Shard,
} from "../supabase/functions/_shared/search.ts";

// Copied from the hub's scripts/testdata/search-fixture.json; npm run parity checks the copy is current.
type Fixture = {
	format: number;
	branch: string;
	k1: number;
	b: number;
	paths: Record<string, boolean>;
	terms: [string, string[]][];
	index: { docs: IndexDocs; shards: Record<string, Shard> };
	queries: [string, [number, string][]][];
};
const fixture = JSON.parse(readFileSync(join(__dirname, "search-fixture.json"), "utf8")) as Fixture;
const { docs, shards } = fixture.index;

function postings(term: string) {
	for (const shard of Object.values(shards)) if (Object.prototype.hasOwnProperty.call(shard, term)) return shard[term];
	return undefined;
}

describe("shared search fixture", () => {
	it("uses the hub's format, constants and branch name", () => {
		expect([INDEX_FORMAT, K1, B]).toEqual([fixture.format, fixture.k1, fixture.b]);
		expect(INDEX_BRANCH).toBe(fixture.branch);
	});

	it("judges page paths as hub.py does", () => {
		for (const [path, ok] of Object.entries(fixture.paths)) {
			expect(PAGE_PATH.test(path), path).toBe(ok);
			if (ok) expect(READ_PATH.test(path), path).toBe(true);
		}
	});

	it("splits, folds and stems every text as SQLite FTS5 does", () => {
		for (const [text, expected] of fixture.terms) expect(fts5Terms(text), JSON.stringify(text)).toEqual(expected);
	});

	it("puts each term in the shard named by its SHA-1", async () => {
		for (const [name, shard] of Object.entries(shards)) {
			for (const term of Object.keys(shard)) expect(await shardOf(term)).toBe(name);
		}
	});

	it("ranks every question in the same order with the same keys", () => {
		for (const [question, expected] of fixture.queries) {
			const hits = rank(docs, postings, queryTerms(question)).slice(0, 5);
			expect(hits.map((h) => [h.key, h.path]), question).toEqual(expected);
		}
	});
});

describe("cheap line matching", () => {
	it("finds each term fts5Terms finds, and nothing in an empty set", () => {
		for (const [text, expected] of fixture.terms) {
			for (const term of expected) expect(fts5HasTerm(text, new Set([term])), JSON.stringify([text, term])).toBe(true);
			expect(fts5HasTerm(text, new Set())).toBe(false);
		}
		expect(fts5HasTerm("watered", new Set(["watered"]))).toBe(false); // only stems match
		expect(fts5HasTerm("watered", new Set(["water"]))).toBe(true);
		expect(fts5HasTerm("plants need water", new Set(["zebra"]))).toBe(false);
	});

	it("keeps at most 3 lines, and stops when the shared budget runs out", () => {
		expect(matchingLines("water\nnone\nwater two\nwaters\nwatered", new Set(["water"]))).toEqual(["water", "water two", "waters"]);
		const budget = { lines: 3 };
		expect(matchingLines("none\nnone\nnone\nwater", new Set(["water"]), budget)).toEqual([]);
		expect(budget.lines).toBe(0);
		expect(matchingLines("water", new Set(["water"]), budget)).toEqual([]);
	});

	it("reads lines only for the top 5 hits that score at least half the best", () => {
		// rank returns hits best first.
		const hits = [10, 9, 6, 5, 4, 3, 2].map((key, i) => ({ key, path: `p${i}` }));
		expect(pagesWithLines(hits).map((h) => h.path)).toEqual(["p0", "p1", "p2", "p3"]);
		const ties = Array.from({ length: 7 }, (_, i) => ({ key: 8, path: `t${i}` }));
		expect(pagesWithLines(ties)).toHaveLength(5);
	});
});

describe("byCodePoint", () => {
	it("orders by code point, not UTF-16 unit, as Python does", () => {
		expect(byCodePoint("\u{1F600}", "￿")).toBeGreaterThan(0);
		expect("\u{1F600}" < "￿").toBe(true);
		expect(["b", "ab", "a"].sort(byCodePoint)).toEqual(["a", "ab", "b"]);
	});
});

// A fake GitHub GraphQL endpoint holding the fixture's index on the index branch.
function fakeGitHub(options: { index?: unknown; truncate?: string; mainHead?: string; pagesStatus?: number } = {}) {
	const files: Record<string, string> = { "docs.json": JSON.stringify(docs) };
	for (const [name, shard] of Object.entries(shards)) files[`shards/${name}.json`] = JSON.stringify(shard);
	const calls: { query: string; variables: Record<string, string> }[] = [];
	const fetchMock = vi.fn(async (_url: string, init: RequestInit) => {
		const body = JSON.parse(String(init.body)) as { query: string; variables: Record<string, string> };
		calls.push(body);
		if (body.query.includes("object(oid:")) {
			if (options.pagesStatus) return new Response("", { status: options.pagesStatus });
			const object: Record<string, unknown> = {};
			for (const [key, path] of Object.entries(body.variables)) {
				if (key.startsWith("p")) object[key] = { object: { text: `---\ntitle: ${path}\n---\nThe first line.\nA line about water.\nNothing here.` } };
			}
			return Response.json({ data: { repository: { object } } });
		}
		const commit: Record<string, unknown> = {};
		for (const [key, path] of Object.entries(body.variables)) {
			if (key !== "docs" && !key.startsWith("s")) continue;
			const text = files[path];
			commit[key] = text === undefined ? null : { object: { isTruncated: options.truncate === path, text } };
		}
		const index = "index" in options ? options.index : commit;
		return Response.json({ data: { repository: { index, main: { target: { oid: options.mainHead ?? docs.commit } } } } });
	});
	vi.stubGlobal("fetch", fetchMock);
	return calls;
}

const settings = { indexBranch: "search-index", mainBranch: "main", owner: "o", repo: "hub", token: "t" };

describe("searchHub", () => {
	afterEach(() => vi.unstubAllGlobals());

	it("reads docs.json and only the needed shards in one call, then lines for the top pages", async () => {
		const calls = fakeGitHub();
		const { log, reply } = await searchHub(settings, "when do the plants need water");
		expect(reply.split("\n")[0]).toBe(`${fixture.queries[0][1][0][1]} (score ${(fixture.queries[0][1][0][0] / 1e6).toFixed(2)})`);
		expect(reply).toContain("  A line about water.");
		expect(reply).not.toContain("Nothing here.");
		expect(reply).not.toContain("Index built");
		expect(calls).toHaveLength(2);
		const shardsRead = Object.keys(calls[0].variables).filter((k) => k.startsWith("s"));
		expect(shardsRead.length).toBe(log.shards);
		expect(shardsRead.length).toBeLessThanOrEqual(queryTerms("when do the plants need water").length);
		expect(calls[1].variables.commit).toBe(docs.commit);
		expect(JSON.stringify(log)).not.toMatch(/plants|water/);
	});

	it("says the index is unavailable when the branch, a file or the format is wrong", async () => {
		fakeGitHub({ index: null });
		expect((await searchHub(settings, "water")).reply).toBe(UNAVAILABLE);
		fakeGitHub({ truncate: "docs.json" });
		expect((await searchHub(settings, "water")).log.broken).toBe("docs.json is cut off");
		fakeGitHub({ index: { docs: { object: { isTruncated: false, text: JSON.stringify({ ...docs, format: 2 }) } } } });
		expect((await searchHub(settings, "water")).log.broken).toBe("unknown format 2");
		fakeGitHub({ index: { docs: { object: { isTruncated: false, text: "{" } } } });
		expect((await searchHub(settings, "water")).log.broken).toBe("docs.json is not JSON");
	});

	it("names the build when main has moved on", async () => {
		fakeGitHub({ mainHead: "f".repeat(40) });
		const { reply } = await searchHub(settings, "mqtt broker");
		expect(reply).toContain(`Index built ${docs.built} from 0000000. Pages saved since then are not searched.`);
	});

	it("still lists pages when the page read fails", async () => {
		fakeGitHub({ pagesStatus: 502 });
		const { log, reply } = await searchHub(settings, "mqtt broker");
		expect(reply).toContain("decisions/2026-01-10-use-mqtt-for-sensor-messages.md (score");
		expect(reply).not.toContain("  ");
		expect(log.lines).toBe(502);
	});

	it("logs a GraphQL error's type, never its message", async () => {
		const logged: string[] = [];
		vi.spyOn(console, "log").mockImplementation((line: string) => void logged.push(line));
		vi.stubGlobal(
			"fetch",
			vi.fn(async () => Response.json({ data: null, errors: [{ message: "bad path projects/secret.md", type: "NOT_FOUND" }] })),
		);
		await expect(searchHub(settings, "water")).rejects.toThrow("GitHub could not answer the search");
		expect(logged.join("\n")).toContain('"graphql":"NOT_FOUND"');
		expect(logged.join("\n")).not.toContain("secret");
		// A schema error, as GitHub sends it: no type, only extensions.code.
		const schemaError = { extensions: { code: "undefinedField" }, message: "Field 'file' doesn't exist on type 'Commit'" };
		vi.stubGlobal("fetch", vi.fn(async () => Response.json({ errors: [schemaError] })));
		await expect(searchHub(settings, "water")).rejects.toThrow("GitHub could not answer the search");
		expect(logged.join("\n")).toContain('"graphql":"undefinedField"');
		vi.restoreAllMocks();
	});

	it("treats a word that names an object property like any missing word", async () => {
		// Shards are plain JSON objects, and every object has a "constructor".
		fakeGitHub();
		const { reply } = await searchHub(settings, "constructor mqtt broker");
		expect(reply.split("\n")[0]).toContain("decisions/2026-01-10-use-mqtt-for-sensor-messages.md");
	});

	it("shows lines only for words the index holds", async () => {
		fakeGitHub();
		const { reply } = await searchHub(settings, "the water");
		expect(reply).toContain("  A line about water.");
		expect(reply).not.toContain("The first line.");
	});

	it("answers no match without reading GitHub when no word survives", async () => {
		const calls = fakeGitHub();
		expect((await searchHub(settings, "!!")).reply).toBe(NO_MATCH);
		expect(calls).toHaveLength(0);
		expect((await searchHub(settings, "zebra")).reply).toBe(NO_MATCH);
	});
});
