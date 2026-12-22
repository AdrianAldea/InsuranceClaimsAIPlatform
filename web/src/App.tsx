// The whole app: sign in as a test user, then a list of claims and one claim page.
// Navigation uses the URL hash (#/claims/<id>), so the browser's back button works
// without a router library.
import { useEffect, useState } from "react";
import { ClaimList } from "./components/ClaimList";
import { ClaimPage } from "./components/ClaimPage";
import { NewClaimForm } from "./components/NewClaimForm";
import { SignIn } from "./components/SignIn";
import { setToken } from "./api";
import type { User } from "./types";
import { USERS } from "./users";

function useHash(): string {
  const [hash, setHash] = useState(window.location.hash);
  useEffect(() => {
    const onChange = () => setHash(window.location.hash);
    window.addEventListener("hashchange", onChange);
    return () => window.removeEventListener("hashchange", onChange);
  }, []);
  return hash;
}

export function App() {
  const [user, setUser] = useState<User | null>(() => {
    const name = sessionStorage.getItem("user");
    const found = USERS.find((u) => u.name === name) ?? null;
    setToken(found?.name ?? null);
    return found;
  });
  const hash = useHash();

  const signIn = (next: User) => {
    sessionStorage.setItem("user", next.name);
    setToken(next.name);
    setUser(next);
    window.location.hash = "#/";
  };
  const signOut = () => {
    sessionStorage.removeItem("user");
    setToken(null);
    setUser(null);
  };

  if (!user) return <SignIn onSignIn={signIn} />;

  const claimId = hash.match(/^#\/claims\/([0-9a-f-]{36})$/)?.[1];
  return (
    <>
      <header className="topbar">
        <a href="#/" className="brand">
          Claims
        </a>
        <span className="who">
          {user.label}{" "}
          <button type="button" className="link" onClick={signOut}>
            Switch user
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
