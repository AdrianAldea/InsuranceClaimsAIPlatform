import type { User } from "../types";
import { USERS } from "../users";

export function SignIn({ onSignIn }: { onSignIn: (user: User) => void }) {
  return (
    <main className="signin">
      <h1>Insurance claims</h1>
      <p>
        Choose a test user. Customers report claims and answer questions; staff assess and
        decide.
      </p>
      <ul className="users">
        {USERS.map((user) => (
          <li key={user.name}>
            <button type="button" onClick={() => onSignIn(user)}>
              {user.label}
            </button>
          </li>
        ))}
      </ul>
    </main>
  );
}
