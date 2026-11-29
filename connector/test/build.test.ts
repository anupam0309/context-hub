// The approve page builds from any folder. A path taken from URL.pathname breaks on a Windows drive
// letter (D:\D:\...) and on a folder with a space (%20), so this builds a copy in such a folder.
import { execFileSync } from "node:child_process";
import { cpSync, existsSync, mkdtempSync, readFileSync, rmSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

const connector = join(dirname(fileURLToPath(import.meta.url)), "..");

describe("approve page build", () => {
	it("builds from a folder whose path has a space", () => {
		// Inside node_modules so the copy still finds the installed packages.
		const copy = mkdtempSync(join(connector, "node_modules", ".build test "));
		try {
			for (const part of ["consent/build.mjs", "consent/src", "consent/static", "scripts", "supabase"]) {
				cpSync(join(connector, part), join(copy, part), { recursive: true });
			}
			const env = { ...process.env, CONTEXT_HUB_CONFIG: join(connector, "test/fixtures/settings.env") };
			for (const script of ["scripts/settings.mjs", "consent/build.mjs"]) {
				execFileSync(process.execPath, [join(copy, script)], { env, stdio: "pipe" });
			}
			expect(existsSync(join(copy, "consent/dist/consent.js"))).toBe(true);
		} finally {
			rmSync(copy, { recursive: true, force: true });
		}
	}, 60_000);
});

describe("approve page markup", () => {
	const html = readFileSync(join(connector, "consent/static/consent.html"), "utf8");
	const script = readFileSync(join(connector, "consent/src/consent.ts"), "utf8");

	it("shows the owner their user id under its own label, apart from the approval rows", () => {
		const owner = /<section id="owner" hidden>([\s\S]*?)<\/section>/.exec(html)?.[1] ?? "";
		expect(owner).toMatch(/<dt>Your user id<\/dt><dd id="user-id"/);
		expect(owner).not.toMatch(/Client ID|Sends you back|Approving/);
	});

	it("has every element the script looks up", () => {
		const used = [...script.matchAll(/(?:\$|setText)\("([a-z-]+)"/g)].map((match) => match[1]);
		expect(used.length).toBeGreaterThan(5);
		for (const id of used) expect(html, id).toContain(`id="${id}"`);
	});
});
