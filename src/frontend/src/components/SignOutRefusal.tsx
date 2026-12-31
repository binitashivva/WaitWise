import { useAuth } from "../auth/AuthContext";
import { Banner } from "./Banner";

export function SignOutRefusal() {
  const { signOutRefused } = useAuth();
  if (!signOutRefused) return null;
  return (
    <Banner kind="error">
      The server did not sign you out: {signOutRefused}. You are still signed in. Reload the page
      and try again.
    </Banner>
  );
}
