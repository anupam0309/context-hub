// The chat app's name for hub_save's "Saved from" line: the name the app registered with Supabase Auth,
// read from the Auth admin API with the function's default secret key. Only hub_save asks, names are
// cached per worker, and any failure gives the fallback, so a save never fails over a name.
import { ISSUER } from "./config.ts";
import { FALLBACK_APP } from "./hub.ts";

export { FALLBACK_APP };
// Registered names that do not say which app it is: Gemini registers as "Google".
const LABELS = new Map([["Google", "Gemini"]]);
// Supabase client ids are UUIDs. Checking keeps anything else out of the admin URL.
const CLIENT_ID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

// SUPABASE_SECRET_KEYS is a JSON object of named secret keys; "default" always exists.
export function defaultSecretKey(raw: string | undefined): string {
	try {
		const key = (JSON.parse(raw ?? "") as Record<string, unknown>)?.default;
		return typeof key === "string" ? key : "";
	} catch {
		return "";
	}
}

export function appNames(secretKey: string, fetchFn: typeof fetch = fetch): (clientId: string) => Promise<string> {
	const names = new Map<string, string>();
	return async (clientId) => {
		const known = names.get(clientId);
		if (known) return known;
		if (!secretKey || !CLIENT_ID.test(clientId)) {
			console.log(JSON.stringify({ app_name: secretKey ? "bad client id" : "no key" }));
			return FALLBACK_APP;
		}
		try {
			const res = await fetchFn(`${ISSUER}/admin/oauth/clients/${clientId}`, {
				headers: { apikey: secretKey, Authorization: `Bearer ${secretKey}` },
				signal: AbortSignal.timeout(3000),
			});
			if (!res.ok) {
				console.log(JSON.stringify({ app_name: res.status }));
				return FALLBACK_APP;
			}
			const body = (await res.json().catch(() => null)) as { client_name?: unknown } | null;
			const registered = typeof body?.client_name === "string" ? body.client_name.trim() : "";
			if (!registered) {
				console.log(JSON.stringify({ app_name: body ? "no name" : "bad answer" }));
				return FALLBACK_APP;
			}
			const name = LABELS.get(registered) ?? registered;
			names.set(clientId, name);
			return name;
		} catch {
			console.log(JSON.stringify({ app_name: "unreachable" }));
			return FALLBACK_APP;
		}
	};
}
