import { Navigate, NavLink, Route, Routes } from "react-router-dom";
import { useAuth } from "./auth/AuthContext";
import LoginPage from "./pages/LoginPage";
import UploadPage from "./pages/UploadPage";
import ReviewQueuePage from "./pages/ReviewQueuePage";
import CasesPage from "./pages/CasesPage";
import CaseDetailPage from "./pages/CaseDetailPage";
import UnmatchedLinesPage from "./pages/UnmatchedLinesPage";
import DashboardPage from "./pages/DashboardPage";

function RequireAuth({ children }: { children: JSX.Element }) {
  const { isAuthenticated } = useAuth();
  return isAuthenticated ? children : <Navigate to="/login" replace />;
}

export default function App() {
  const { isAuthenticated, logout } = useAuth();

  return (
    <div className="app-shell">
      {isAuthenticated && (
        <nav className="topnav">
          <span className="brand">
            <span className="logo-mark">LD</span>
            LedgerDrift
          </span>
          <NavLink to="/dashboard">Dashboard</NavLink>
          <NavLink to="/upload">Ingestion</NavLink>
          <NavLink to="/review">Verification queue</NavLink>
          <NavLink to="/unmatched">Unmatched lines</NavLink>
          <NavLink to="/cases">Finance review queue</NavLink>
          <button className="logout" onClick={logout}>
            Log out
          </button>
        </nav>
      )}

      <main>
        <Routes>
          <Route path="/login" element={<LoginPage />} />
          <Route
            path="/dashboard"
            element={
              <RequireAuth>
                <DashboardPage />
              </RequireAuth>
            }
          />
          <Route
            path="/upload"
            element={
              <RequireAuth>
                <UploadPage />
              </RequireAuth>
            }
          />
          <Route
            path="/review"
            element={
              <RequireAuth>
                <ReviewQueuePage />
              </RequireAuth>
            }
          />
          <Route
            path="/unmatched"
            element={
              <RequireAuth>
                <UnmatchedLinesPage />
              </RequireAuth>
            }
          />
          <Route
            path="/cases"
            element={
              <RequireAuth>
                <CasesPage />
              </RequireAuth>
            }
          />
          <Route
            path="/cases/:caseId"
            element={
              <RequireAuth>
                <CaseDetailPage />
              </RequireAuth>
            }
          />
          <Route path="*" element={<Navigate to={isAuthenticated ? "/cases" : "/login"} replace />} />
        </Routes>
      </main>
    </div>
  );
}
