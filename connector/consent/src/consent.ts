// The approve page Supabase Auth sends the browser to when a chat app connects to the hub.
// Bundled into consent/dist/consent.js with esbuild, so nothing loads from another site.
import { createClient } from "@supabase/supabase-js";
import { SUPABASE_PUBLISHABLE_KEY, SUPABASE_URL } from "../../supabase/functions/_shared/config.ts";
import { isAppCallback, isAppRedirect } from "../../supabase/functions/_shared/hub.ts";

const supabase = createClient(SUPABASE_URL, SUPABASE_PUBLISHABLE_KEY, {
	auth: { detectSessionInUrl: true, flowType: "pkce", persistSession: true },
});

const authorizationId = new URLSearchParams(location.search).get("authorization_id");
const $ = (id: string) => document.getElementById(id) as HTMLElement;

function say(message: string) {
	$("status").textContent = message;
}

function setText(id: string, value: string) {
	$(id).textContent = value;
}

// Local scope only: the default (global) could end the chat apps' sessions too.
async function finish(redirectUrl: string | undefined, error: { message: string } | null) {
	await supabase.auth.signOut({ scope: "local" });
	if (error || !redirectUrl) return say(`Could not finish: ${error?.message ?? "no redirect"}`);
	location.href = redirectUrl;
}

// Clickjacking guard. Cloudflare Pages also blocks framing with a header; GitHub Pages cannot send
// headers, so the page stays hidden and Approve stays off whenever it is shown inside a frame.
function framed(): boolean {
	try {
		return window.top !== window.self;
	} catch {
		return true;
	}
}

// Opened directly (no request from a chat app): sign in once and show your user id, which setup needs
// for the OWNER_USER_ID secret. Signs out again after showing it.
async function ownerPage() {
	const { data } = await supabase.auth.getSession();
	if (data.session) {
		say("Your user id. Copy it for the setup step, then close this page.");
		setText("client", "You");
		setText("client-id", data.session.user.id);
		$("details").hidden = false;
		$("approve").hidden = true;
		$("deny").hidden = true;
		await supabase.auth.signOut({ scope: "local" });
		return;
	}
	say("No request from a chat app. Sign in to see your user id.");
	const signIn = $("signin") as HTMLButtonElement;
	signIn.hidden = false;
	signIn.onclick = () => void supabase.auth.signInWithOAuth({ options: { redirectTo: `${location.origin}${location.pathname}` }, provider: "github" });
}

async function main() {
	if (framed()) return;
	$("page").hidden = false;
	if (!authorizationId) return ownerPage();
	const { data: sessionData } = await supabase.auth.getSession();
	if (!sessionData.session) {
		say("Sign in to approve this app.");
		const signIn = $("signin") as HTMLButtonElement;
		signIn.hidden = false;
		signIn.onclick = () => {
			const back = `${location.origin}${location.pathname}?authorization_id=${encodeURIComponent(authorizationId)}`;
			void supabase.auth.signInWithOAuth({ options: { redirectTo: back }, provider: "github" });
		};
		return;
	}

	const { data, error } = await supabase.auth.oauth.getAuthorizationDetails(authorizationId);
	if (error || !data) return say(`This request cannot be read: ${error?.message ?? "unknown"}`);
	// Already approved before: Supabase gives the redirect straight away. Check it like a new one, since a
	// client may have registered several callbacks.
	if (!("authorization_id" in data)) {
		if (!isAppCallback(data.redirect_url)) {
			await supabase.auth.signOut({ scope: "local" });
			return say("This app's callback is not Claude, ChatGPT or Gemini.");
		}
		return finish(data.redirect_url, null);
	}

	setText("client", data.client.name || "(no name)");
	setText("client-id", data.client.id);
	setText("redirect", data.redirect_uri);
	setText("scope", data.scope?.trim() || "(none)");
	$("details").hidden = false;

	const approve = $("approve") as HTMLButtonElement;
	const deny = $("deny") as HTMLButtonElement;
	if (isAppRedirect(data.redirect_uri)) {
		say("Approve only if you just clicked Connect in this app.");
		approve.disabled = false;
	} else {
		await supabase.auth.signOut({ scope: "local" });
		say("This app's callback is not Claude, ChatGPT or Gemini, so it cannot be approved.");
	}
	approve.onclick = async () => {
		approve.disabled = deny.disabled = true;
		// skipBrowserRedirect: sign out first, then go back to the app once (finish).
		const r = await supabase.auth.oauth.approveAuthorization(authorizationId, { skipBrowserRedirect: true });
		await finish(r.data?.redirect_url, r.error);
	};
	deny.onclick = async () => {
		approve.disabled = deny.disabled = true;
		const r = await supabase.auth.oauth.denyAuthorization(authorizationId, { skipBrowserRedirect: true });
		await finish(r.data?.redirect_url, r.error);
	};
}

main().catch((error: unknown) => say(`Something went wrong: ${error instanceof Error ? error.message : String(error)}`));
