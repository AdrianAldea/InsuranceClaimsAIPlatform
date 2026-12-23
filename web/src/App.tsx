// The whole app: sign in, then a list of claims and one claim page.
// Navigation uses the URL hash (#/claims/<id>), so the browser's back button works
// without a router library.
import { useEffect, useState } from "react";
import { ClaimList } from "./components/ClaimList";
import { ClaimPage } from "./components/ClaimPage";
import { NewClaimForm } from "./components/NewClaimForm";
import { SignIn } from "./components/SignIn";
import { api, setTokenSource } from "./api";
import { accessToken, restoreSession, signIn, signOut } from "./auth";
import type { User } from "./types";
import { ROLE_NAMES } from "./users";

setTokenSource(accessToken);

function useHash(): string {
  const [hash, setHash] = useState(window.location.hash);
  useEffect(() => {
    const onChange = () => setHash(window.location.hash);
    window.addEventListener("hashchange", onChange);
    return () => window.removeEventListener("hashchange", onChange);
  }, []);
  return hash;
}

// Who is signed in: undefined while the app is still finding out, null for nobody.
function useSession() {
  const [user, setUser] = useState<User | null>();
  const [error, setError] = useState("");
  useEffect(() => {
    const open = async () => {
      try {
        const signedIn = await restoreSession(() => setUser(null));
        // The API says who this is, not the browser: it reads and checks the same token.
        setUser(signedIn ? await api.me() : null);
      } catch (e) {
        const reason = e instanceof Error ? e.message : "the sign-in service does not answer";
        setError(`Could not sign in: ${reason}`);
        setUser(null);
      }
    };
    void open();
  }, []);
  return { user, error };
}

export function App() {
  const { user, error } = useSession();
  const hash = useHash();

  if (user === undefined) return <p className="signin">Loading...</p>;
  if (user === null) return <SignIn error={error} onSignIn={signIn} onSignOut={signOut} />;

  const claimId = hash.match(/^#\/claims\/([0-9a-f-]{36})$/)?.[1];
  return (
    <>
      <header className="topbar">
        <a href="#/" className="brand">
          Claims
        </a>
        <span className="who">
          {user.full_name} ({ROLE_NAMES[user.role]}){" "}
          <button type="button" className="link" onClick={() => void signOut()}>
            Sign out
          </button>
        </span>
      </header>
      <main>
        {hash === "#/new" ? (
          <NewClaimForm user={user} />
        ) : claimId ? (
          <ClaimPage key={claimId} id={claimId} user={user} />
        ) : (
          <ClaimList user={user} />
        )}
      </main>
    </>
  );
}
