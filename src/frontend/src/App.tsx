import { Navigate, Route, BrowserRouter, Routes } from "react-router-dom";
import { AuthProvider, useAuth } from "./auth/AuthContext";
import { LoginPage } from "./screens/LoginPage";
import { ReceptionScreen } from "./screens/ReceptionScreen";
import { CareScreen } from "./screens/CareScreen";
import { AdminPlaceholder } from "./screens/AdminPlaceholder";
import { Banner } from "./components/Banner";
import { SignOutRefusal } from "./components/SignOutRefusal";

function SignOutBlocked() {
  const { logout } = useAuth();
  return (
    <div className="screen">
      <Banner kind="warning">
        Not signed out yet: no connection.{" "}
        <button type="button" onClick={() => void logout()}>
          Try again
        </button>
      </Banner>
      <SignOutRefusal />
    </div>
  );
}

function HomeForRole() {
  const { identity } = useAuth();
  switch (identity?.role) {
    case "Reception":
      return <ReceptionScreen />;
    case "Nurse":
    case "Doctor":
      return <CareScreen />;
    case "Admin":
      return <AdminPlaceholder />;
    default:
      return null;
  }
}

function Gate() {
  const { identity, loading, expired, signOutFailed } = useAuth();
  if (loading) return <div className="screen-loading">Loading…</div>;
  if (!identity) return <LoginPage expiredNotice={expired} />;
  if (signOutFailed) return <SignOutBlocked />;
  return <HomeForRole />;
}

export function App() {
  return (
    <BrowserRouter basename="/app">
      <AuthProvider>
        <Routes>
          <Route path="/" element={<Gate />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </AuthProvider>
    </BrowserRouter>
  );
}
