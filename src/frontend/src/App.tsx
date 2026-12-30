import { Navigate, Route, BrowserRouter, Routes } from "react-router-dom";
import { AuthProvider, useAuth } from "./auth/AuthContext";
import { LoginPage } from "./screens/LoginPage";
import { ReceptionScreen } from "./screens/ReceptionScreen";
import { CareScreen } from "./screens/CareScreen";
import { AdminPlaceholder } from "./screens/AdminPlaceholder";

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
  const { identity, loading, expired } = useAuth();
  if (loading) return <div className="screen-loading">Loading…</div>;
  if (!identity) return <LoginPage expiredNotice={expired} />;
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
