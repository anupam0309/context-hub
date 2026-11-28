// hub_search over the index the hub's CI builds (hub#3). Format 1 matches the hub's scripts/hub.py:
// same format number, shard rule, K1 and B. test/search-fixture.json, copied from the hub, checks both agree.
import { fts5HasTerm, fts5Terms } from "./fts5.ts";
import { gh, GitHubError, PAGE_PATH } from "./hub.ts";

export const INDEX_FORMAT = 1;
export const K1 = 1.2;
export const B = 0.75;
export const MAX_HITS = 10;
export const MAX_PAGES_WITH_LINES = 5;
export const MAX_LINES = 3;
export const MAX_LINES_SCANNED = 300; // per request, across all pages read for lines

export type IndexDocs = { format: number; commit: string; built: string; sqlite: string; avgdl: number; docs: [string, number][] };
export type Shard = Record<string, [number, number][]>;
export type Hit = { key: number; path: string };

// Code-point order, as Python sorts strings. Plain < compares UTF-16 units.
export function byCodePoint(a: string, b: string): number {
	const x = Array.from(a);
	const y = Array.from(b);
	for (let i = 0; i < Math.min(x.length, y.length); i++) {
		const d = x[i].codePointAt(0)! - y[i].codePointAt(0)!;
		if (d) return d;
	}
	return x.length - y.length;
}

// The unique query terms, in code-point order.
export function queryTerms(query: string): string[] {
	return [...new Set(fts5Terms(query))].sort(byCodePoint);
}

// First two hex digits of the term's SHA-1.
export async function shardOf(term: string): Promise<string> {
	const digest = await crypto.subtle.digest("SHA-1", new TextEncoder().encode(term));
	return new Uint8Array(digest)[0].toString(16).padStart(2, "0");
}

// BM25 over sorted unique terms. key is the score times 1e6 rounded half up, so Python and TypeScript sort
// on the same integer; ties go to the path in code-point order.
export function rank(index: IndexDocs, postings: (term: string) => [number, number][] | undefined, terms: string[]): Hit[] {
	const total = index.docs.length;
	const scores = new Map<number, number>();
	for (const term of [...new Set(terms)].sort(byCodePoint)) {
		const plist = postings(term);
		if (!plist?.length) continue;
		const n = plist.length;
		const idf = Math.log(1 + (total - n + 0.5) / (n + 0.5));
		for (const [doc, tf] of plist) {
			const dl = index.docs[doc][1];
			scores.set(doc, (scores.get(doc) ?? 0) + (idf * tf * (K1 + 1)) / (tf + K1 * (1 - B + (B * dl) / index.avgdl)));
		}
	}
	const hits = [...scores].map(([doc, score]) => ({ key: Math.floor(score * 1e6 + 0.5), path: index.docs[doc][0] }));
	return hits.sort((a, b) => b.key - a.key || byCodePoint(a.path, b.path));
}

// The first lines of a page that hold a query term, for the reply. Stops at MAX_LINES, and when the request's
// shared budget of scanned lines runs out, so a word found only deep in long pages cannot cost much CPU.
export function matchingLines(text: string, terms: Set<string>, budget = { lines: MAX_LINES_SCANNED }): string[] {
	const lines: string[] = [];
	for (const line of text.split("\n")) {
		if (lines.length >= MAX_LINES || budget.lines <= 0) break;
		budget.lines--;
		if (line.trim() && fts5HasTerm(line, terms)) lines.push(line.slice(0, 200));
	}
	return lines;
}

// Pages worth reading for lines: the top few, and only those scoring at least half the best.
export function pagesWithLines(hits: Hit[]): Hit[] {
	return hits.slice(0, MAX_PAGES_WITH_LINES).filter((hit) => hit.key * 2 >= hits[0].key);
}

export class BrokenIndex extends Error {}

type BlobFile = { object?: { text?: string | null; isTruncated?: boolean } | null } | null;

function blobText(file: BlobFile | undefined, name: string): string {
	const blob = file?.object;
	if (!blob) throw new BrokenIndex(`missing ${name}`);
	if (typeof blob.text !== "string") throw new BrokenIndex(`${name} has no text`);
	if (blob.isTruncated) throw new BrokenIndex(`${name} is cut off`);
	return blob.text;
}

function parse<T>(text: string, name: string): T {
	try {
		return JSON.parse(text) as T;
	} catch {
		throw new BrokenIndex(`${name} is not JSON`);
	}
}

// The repository data, and the first GraphQL error's type (never its message, which can quote a path).
async function graphql(
	token: string,
	query: string,
	variables: Record<string, string>,
): Promise<{ repository: Record<string, unknown> | undefined; errorType: string | undefined }> {
	const res = await gh(token, "/graphql", { body: JSON.stringify({ query, variables }), method: "POST" });
	if (!res.ok) throw new GitHubError(res.status, `GitHub returned ${res.status} searching the hub.`);
	const body = (await res.json()) as {
		data?: { repository?: Record<string, unknown> | null } | null;
		errors?: { type?: string; extensions?: { code?: string } }[];
	};
	// Runtime errors carry a type (NOT_FOUND); schema errors carry extensions.code. Both are fixed words.
	const first = body.errors?.[0];
	const errorType = body.errors?.length ? String(first?.type ?? first?.extensions?.code ?? "unknown") : undefined;
	return { errorType, repository: body.data?.repository ?? undefined };
}

// A shard is parsed JSON, so read only its own keys: every object also has "constructor".
function postingsIn(shard: Shard | undefined, term: string): [number, number][] | undefined {
	return shard && Object.prototype.hasOwnProperty.call(shard, term) ? shard[term] : undefined;
}

export class GraphQLFailure extends GitHubError {
	constructor(public errorType: string) {
		super(502, "GitHub could not answer the search. Try again, or use hub_index.");
	}
}

export type Loaded = { index: IndexDocs; shards: Map<string, Shard>; mainHead: string | null };

// One call: docs.json, the named shards and main's head, all from the index branch's one commit.
export async function loadIndex(token: string, owner: string, repo: string, branch: string, main: string, names: string[]): Promise<Loaded> {
	const blob = "object { ... on Blob { text isTruncated } }";
	const files = names.map((_, i) => `s${i}: file(path: $s${i}) { ${blob} }`).join(" ");
	const vars = names.map((_, i) => `, $s${i}: String!`).join("");
	const query = `query($owner: String!, $repo: String!, $branch: String!, $main: String!, $docs: String!${vars}) {
		repository(owner: $owner, name: $repo) {
			index: object(expression: $branch) { ... on Commit { docs: file(path: $docs) { ${blob} } ${files} } }
			main: ref(qualifiedName: $main) { target { oid } }
		}
	}`;
	const variables: Record<string, string> = { owner, repo, branch, main: `refs/heads/${main}`, docs: "docs.json" };
	names.forEach((name, i) => {
		variables[`s${i}`] = `shards/${name}.json`;
	});
	const { errorType, repository: data } = await graphql(token, query, variables);
	if (!data) throw new GraphQLFailure(errorType ?? "no data");
	const commit = data.index as Record<string, BlobFile> | null;
	if (!commit) throw new BrokenIndex("missing branch");
	const index = parse<IndexDocs>(blobText(commit.docs, "docs.json"), "docs.json");
	if (index.format !== INDEX_FORMAT) throw new BrokenIndex(`unknown format ${String(index.format)}`);
	if (!Array.isArray(index.docs) || !(index.avgdl > 0) || !/^[0-9a-f]{40}$/.test(String(index.commit))) {
		throw new BrokenIndex("docs.json is malformed");
	}
	const shards = new Map<string, Shard>();
	names.forEach((name, i) => shards.set(name, parse<Shard>(blobText(commit[`s${i}`], `shard ${name}`), `shard ${name}`)));
	const head = (data.main as { target?: { oid?: string } } | null)?.target?.oid ?? null;
	return { index, mainHead: head, shards };
}

// Second call: the top pages, read at the commit the index was built from.
export async function loadPages(token: string, owner: string, repo: string, commit: string, paths: string[]): Promise<Map<string, string>> {
	const out = new Map<string, string>();
	if (!paths.length) return out;
	const files = paths.map((_, i) => `p${i}: file(path: $p${i}) { object { ... on Blob { text } } }`).join(" ");
	const vars = paths.map((_, i) => `, $p${i}: String!`).join("");
	const query = `query($owner: String!, $repo: String!, $commit: GitObjectID!${vars}) {
		repository(owner: $owner, name: $repo) { object(oid: $commit) { ... on Commit { ${files} } } }
	}`;
	const variables: Record<string, string> = { commit, owner, repo };
	paths.forEach((path, i) => {
		variables[`p${i}`] = path;
	});
	const { errorType, repository: data } = await graphql(token, query, variables);
	const commitData = data?.object as Record<string, { object?: { text?: string | null } | null } | null> | null | undefined;
	if (!commitData) throw new GraphQLFailure(errorType ?? "no commit");
	paths.forEach((path, i) => {
		const text = commitData?.[`p${i}`]?.object?.text;
		if (typeof text === "string") out.set(path, text);
	});
	return out;
}

export function staleNote(index: IndexDocs, mainHead: string | null): string {
	if (!mainHead || mainHead === index.commit) return "";
	return `\n\nIndex built ${index.built} from ${index.commit.slice(0, 7)}. Pages saved since then are not searched.`;
}

export type SearchSettings = { token: string; owner: string; repo: string; indexBranch: string; mainBranch: string };
export type SearchResult = { reply: string; log: Record<string, string | number> };

export const UNAVAILABLE = "Search index unavailable. Use hub_index, then hub_read.";
export const NO_MATCH =
	"No match. Search matches whole words in any form (phone finds phones), not parts of words: try the full word, then read hub_index before saving a new page.";

// The whole of hub_search. log never holds the query or page text.
export async function searchHub(s: SearchSettings, query: string): Promise<SearchResult> {
	const terms = queryTerms(query);
	if (!terms.length) return { log: { terms: 0 }, reply: NO_MATCH };
	const shardFor = new Map(await Promise.all(terms.map(async (term) => [term, await shardOf(term)] as const)));
	let loaded: Loaded;
	try {
		loaded = await loadIndex(s.token, s.owner, s.repo, s.indexBranch, s.mainBranch, [...new Set(shardFor.values())].sort());
	} catch (error) {
		if (error instanceof BrokenIndex) return { log: { broken: error.message, terms: terms.length }, reply: UNAVAILABLE };
		if (error instanceof GraphQLFailure) console.log(JSON.stringify({ search: { graphql: error.errorType } }));
		throw error;
	}
	const { index, mainHead, shards } = loaded;
	const lookup = (term: string) => postingsIn(shards.get(shardFor.get(term)!), term);
	const hits = rank(index, lookup, terms)
		.filter((hit) => PAGE_PATH.test(hit.path))
		.slice(0, MAX_HITS);
	const log: Record<string, string | number> = { hits: hits.length, shards: shards.size, sqlite: String(index.sqlite), terms: terms.length };
	const stale = staleNote(index, mainHead);
	if (!hits.length) return { log, reply: `${NO_MATCH}${stale}` };
	let pages = new Map<string, string>();
	try {
		pages = await loadPages(s.token, s.owner, s.repo, index.commit, pagesWithLines(hits).map((hit) => hit.path));
	} catch (error) {
		log.lines = error instanceof GraphQLFailure ? error.errorType : error instanceof GitHubError ? error.status : "failed";
	}
	// Only words the index holds, so stop words such as "the" do not pick the lines.
	const wanted = new Set(terms.filter((term) => lookup(term)?.length));
	const budget = { lines: MAX_LINES_SCANNED };
	const reply = hits
		.map((hit) => {
			const text = pages.get(hit.path);
			const lines = text === undefined ? [] : matchingLines(text, wanted, budget);
			return `${hit.path} (score ${(hit.key / 1e6).toFixed(2)})${lines.map((line) => `\n  ${line}`).join("")}`;
		})
		.join("\n\n");
	return { log, reply: reply + stale };
}
