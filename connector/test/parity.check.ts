// npm run parity: proves the connector's tokenizer matches SQLite FTS5 on a hub, without saving any of it.
// Needs a hub clone: HUB_DIR, else the hub template next to this folder (../hub-template).
// Checks every page, every Unicode code point (about 6 s), and the
// system word list where one exists, for the stemmer.
import { spawnSync } from "node:child_process";
import { existsSync, readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { fts5Terms } from "../supabase/functions/_shared/fts5.ts";

function hubDir(): string {
	return process.env.HUB_DIR ?? join(import.meta.dirname, "..", "..", "hub-template");
}

function sqliteTerms(hub: string, texts: string[]): string[][] {
	const run = spawnSync(process.env.PYTHON ?? "python3", ["-I", join(hub, "scripts", "hub.py"), "terms"], {
		input: JSON.stringify(texts),
		maxBuffer: 1 << 30,
	});
	if (run.status !== 0) throw new Error(`hub.py terms failed: ${run.stderr.toString().slice(0, 500)}`);
	return JSON.parse(run.stdout.toString());
}

function firstDifference(texts: string[], expected: string[][]): string | null {
	for (let i = 0; i < texts.length; i++) {
		const got = fts5Terms(texts[i]);
		if (JSON.stringify(got) !== JSON.stringify(expected[i])) {
			const at = got.findIndex((term, k) => term !== expected[i][k]);
			// Name the text by position only: real page text never goes into test output.
			return `text ${i}: term ${at} differs (${got.length} vs ${expected[i].length} terms)`;
		}
	}
	return null;
}

const hub = hubDir();

describe("parity with SQLite FTS5", () => {
	it("finds the hub", () => {
		expect(existsSync(join(hub, "scripts", "hub.py")), `no hub at ${hub}; set HUB_DIR`).toBe(true);
	});

	it("has the same fixture as the hub", () => {
		const theirs = readFileSync(join(hub, "scripts", "testdata", "search-fixture.json"), "utf8");
		const ours = readFileSync(join(__dirname, "search-fixture.json"), "utf8");
		expect(ours === theirs, "copy the hub's scripts/testdata/search-fixture.json to test/").toBe(true);
	});

	it("tokenizes every real page the same way", () => {
		const texts: string[] = [];
		for (const folder of ["projects", "decisions", "tools", "learned", "inbox"]) {
			const dir = join(hub, folder);
			if (!existsSync(dir)) continue;
			for (const name of readdirSync(dir).sort()) {
				if (name.endsWith(".md")) texts.push(readFileSync(join(dir, name), "utf8"));
			}
		}
		expect(texts.length).toBeGreaterThan(0);
		expect(firstDifference(texts, sqliteTerms(hub, texts))).toBeNull();
	});

	it("tokenizes every code point the same way", () => {
		const texts: string[] = [];
		for (let c = 1; c <= 0x10ffff; c++) {
			const ch = c >= 0xd800 && c <= 0xdfff ? String.fromCharCode(c) : String.fromCodePoint(c);
			texts.push(`${ch}b`, `a${ch}b`);
		}
		expect(firstDifference(texts, sqliteTerms(hub, texts))).toBeNull();
	}, 120_000);

	const words = "/usr/share/dict/words";
	it.runIf(existsSync(words))("stems every word in the system word list the same way", () => {
		const texts = readFileSync(words, "utf8").split("\n").filter(Boolean);
		expect(firstDifference(texts, sqliteTerms(hub, texts))).toBeNull();
	}, 120_000);
});
