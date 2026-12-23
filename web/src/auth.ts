// Sign-in with Keycloak. This is the only file that knows about it.
//
// The password is typed on Keycloak's own page, never in this app. Keycloak then sends the
// browser back with a code, and keycloak-js exchanges the code for an access token
// (OpenID Connect, "authorization code with PKCE"). Like MSAL.js with Entra ID.
//
// The tokens live in memory only: not in localStorage, where any script on the page could
// read them later. After a reload, a hidden frame asks Keycloak whether this browser is still
// signed in, so nobody has to type the password again.
import Keycloak from "keycloak-js";

const RETURN_TO = "return-to"; // the page that was open before the sign-in page
const home = () => `${window.location.origin}/`;

// The same address as the app: nginx (or Vite) forwards /auth to Keycloak.
const keycloak = new Keycloak({
  url: `${window.location.origin}/auth`,
  realm: "claims",
  clientId: "claims-web",
});

let started: Promise<boolean> | undefined;

// True when somebody is signed in. Safe to call twice (React does that in development).
export function restoreSession(onSignedOut: () => void): Promise<boolean> {
  keycloak.onAuthLogout = onSignedOut; // signed out in another tab, or the session ended
  started ??= start();
  return started;
}

async function start(): Promise<boolean> {
  const signedIn = await keycloak.init({
    onLoad: "check-sso",
    silentCheckSsoRedirectUri: `${home()}silent-check-sso.html`,
    pkceMethod: "S256",
    responseMode: "query", // the default puts the answer after "#", which this app uses itself
  });
  if (signedIn) {
    const page = sessionStorage.getItem(RETURN_TO);
    sessionStorage.removeItem(RETURN_TO);
    if (page) window.location.hash = page;
    // An access token lives for 5 minutes. Renewing it while the app is open keeps the
    // session alive, so a long claim form is not lost because nothing was sent meanwhile.
    setInterval(() => void keycloak.updateToken(120).catch(() => undefined), 60_000);
  }
  return signedIn;
}

export function signIn(): Promise<void> {
  sessionStorage.setItem(RETURN_TO, window.location.hash);
  return keycloak.login({ redirectUri: home() });
}

export function signOut(): Promise<void> {
  sessionStorage.removeItem(RETURN_TO); // the next person starts on their own list
  return keycloak.logout({ redirectUri: home() });
}

// A token that is good for at least 30 more seconds; asks Keycloak for a new one if needed.
export async function accessToken(): Promise<string> {
  try {
    await keycloak.updateToken(30);
  } catch {
    // If the session has ended, keycloak-js has called onAuthLogout. Otherwise Keycloak
    // did not answer, and the caller shows this message.
    throw new Error("The sign-in service does not answer. Try again in a moment.");
  }
  return keycloak.token ?? "";
}
