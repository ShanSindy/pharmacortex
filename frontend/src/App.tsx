import { lazy, Suspense } from "react";
import { Navigate, Route, Routes } from "react-router";
import { SessionProvider, useSession } from "./session";
import { canAct } from "./nav";
import { Layout } from "./components/Layout";
import { Loading } from "./components/States";
import { LoginPage } from "./pages/LoginPage";
import { OverviewPage } from "./pages/OverviewPage";

const MedicationsPage = lazy(() => import("./pages/MedicationsPage"));
const InventoryPage = lazy(() => import("./pages/InventoryPage"));
const SuppliersPage = lazy(() => import("./pages/SuppliersPage"));
const ForecastPage = lazy(() => import("./pages/ForecastPage"));
const RisksPage = lazy(() => import("./pages/RisksPage"));
const RecommendationsPage = lazy(() => import("./pages/RecommendationsPage"));
const AnomaliesPage = lazy(() => import("./pages/AnomaliesPage"));
const AssistantPage = lazy(() => import("./pages/AssistantPage"));
const ModelsPage = lazy(() => import("./pages/ModelsPage"));
const AccessPage = lazy(() => import("./pages/AccessPage"));
const AuditPage = lazy(() => import("./pages/AuditPage"));
const TasksPage = lazy(() => import("./pages/TasksPage"));
const HuddlePage = lazy(() => import("./pages/HuddlePage"));

function Routed() {
  const { user } = useSession();
  if (!user) return <LoginPage />;
  return (
    <Layout>
      <Suspense fallback={<Loading label="Loading page" />}>
        <Routes>
          <Route path="/" element={<OverviewPage />} />
          <Route path="/medications" element={<MedicationsPage />} />
          <Route path="/inventory" element={<InventoryPage />} />
          <Route path="/suppliers" element={<SuppliersPage />} />
          <Route path="/forecast" element={<ForecastPage />} />
          <Route path="/risks" element={<RisksPage />} />
          <Route path="/recommendations" element={<RecommendationsPage />} />
          <Route path="/anomalies" element={<AnomaliesPage />} />
          <Route path="/tasks" element={<TasksPage />} />
          <Route path="/huddle" element={<HuddlePage />} />
          <Route path="/assistant" element={<AssistantPage />} />
          <Route path="/models" element={<ModelsPage />} />
          <Route path="/access" element={canAct(user.role, "admin") ? <AccessPage /> : <Navigate to="/" replace />} />
          <Route path="/audit" element={canAct(user.role, "admin") ? <AuditPage /> : <Navigate to="/" replace />} />
          <Route path="*" element={<div className="page"><h1>Page not found</h1><p>Use the navigation to choose a section.</p></div>} />
        </Routes>
      </Suspense>
    </Layout>
  );
}

export function App() {
  return <SessionProvider><Routed /></SessionProvider>;
}
