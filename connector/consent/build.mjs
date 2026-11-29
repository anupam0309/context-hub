// Builds the approve page into consent/dist: the bundled script, the static files, and the security
// policy for the host in your config (APPROVE_HOST):
//   github-pages      the content policy goes in a <meta> tag. GitHub Pages cannot send headers, so
//                     framing is blocked by the page itself (consent.ts keeps it hidden in a frame).
//   cloudflare-pages  a _headers file sends the policy plus X-Frame-Options and no-store, which is stricter.
import { cpSync, mkdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { build } from "esbuild";
import { readSettings } from "../scripts/settings.mjs";

const s = readSettings();
// fileURLToPath, not URL.pathname: that keeps a slash before a Windows drive letter and %20 for spaces.
const here = (path) => fileURLToPath(new URL(path, import.meta.url));
const dist = here("./dist/");
rmSync(dist, { force: true, recursive: true });
mkdirSync(dist, { recursive: true });
cpSync(here("./static/"), dist, { recursive: true });
await build({
	bundle: true,
	entryPoints: [here("./src/consent.ts")],
	format: "esm",
	legalComments: "none",
	logLevel: "warning",
	minify: true,
	outfile: `${dist}consent.js`,
	platform: "browser",
	target: "es2020",
});

const policy = `default-src 'none'; script-src 'self'; style-src 'self'; connect-src ${s.SUPABASE_URL}; base-uri 'none'; form-action 'none'`;
const html = readFileSync(`${dist}consent.html`, "utf8");
if (s.APPROVE_HOST === "cloudflare-pages") {
	writeFileSync(`${dist}consent.html`, html.replace("<!--CSP-->\n", ""));
	writeFileSync(
		`${dist}_headers`,
		`/*\n  Content-Security-Policy: ${policy}; frame-ancestors 'none'\n  X-Frame-Options: DENY\n  Referrer-Policy: no-referrer\n  X-Content-Type-Options: nosniff\n  Cache-Control: no-store\n`,
	);
} else {
	// frame-ancestors is ignored in a meta tag, so it is left out here; consent.ts handles framing.
	const meta = `<meta http-equiv="Content-Security-Policy" content="${policy}">\n<meta name="referrer" content="no-referrer">\n`;
	writeFileSync(`${dist}consent.html`, html.replace("<!--CSP-->\n", meta));
	// GitHub Pages serves /consent as /consent.html only with Jekyll; an index in a folder works everywhere.
	mkdirSync(`${dist}consent`, { recursive: true });
	writeFileSync(`${dist}consent/index.html`, readFileSync(`${dist}consent.html`, "utf8").replaceAll('href="consent.css"', 'href="../consent.css"').replaceAll('src="consent.js"', 'src="../consent.js"'));
	writeFileSync(`${dist}.nojekyll`, "");
}
console.log(`approve page built for ${s.APPROVE_HOST} in consent/dist`);
