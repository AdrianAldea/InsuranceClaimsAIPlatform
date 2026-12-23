import { useAction } from "../hooks";

// The button leads to Keycloak's own page, where the person types their name and password.
// `error` is there when somebody is signed in but could not get in, for example an account
// without a role: signing out lets them choose another account.
export function SignIn({
  error,
  onSignIn,
  onSignOut,
}: {
  error: string;
  onSignIn: () => Promise<void>;
  onSignOut: () => Promise<void>;
}) {
  const action = useAction(error);
  return (
    <main className="signin">
      <h1>Insurance claims</h1>
      <p>Customers report claims and answer questions. Staff assess and decide.</p>
      {action.error && (
        <p className="error" role="alert">
          {action.error}
        </p>
      )}
      <button type="button" disabled={action.busy} onClick={() => void action.run(onSignIn)}>
        Sign in
      </button>
      {error && (
        <>
          {" "}
          <button type="button" className="link" onClick={() => void action.run(onSignOut)}>
            Use another account
          </button>
        </>
      )}
    </main>
  );
}
