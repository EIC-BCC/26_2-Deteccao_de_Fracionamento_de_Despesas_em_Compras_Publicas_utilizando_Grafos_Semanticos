import { BrowserRouter as Router, Routes, Route, Navigate, useLocation } from "react-router-dom";
import { Visualizacao3DPage } from "pages/visualizacao3D/Visualizacao3DPage";
import { LandingPage } from "pages/home/landingPage";
import { ConsultasEmpenhos } from "pages/consultaEmpenhos/ConsultaEmpenhosPage";
import { LoginPage } from "./pages/logIn/LogInPage";
import { PrivateRoute } from "./components/PrivateRoute";
import Navbar from "./components/Navbar";
import { Fracionamentos } from "./pages/fracionamento/Fracionamentos";
import { VariabilidadeSemanticaPage } from "./pages/variabilidade/VariabilidadeSemanticaPage";
import { AuthProvider } from "./context/AuthContext";
import { UnidadesProvider } from "./context/UnidadesContext";
import { NoPermissionPage } from "./pages/noPermission/NoPermissionPage";
import { AdminPage } from "./pages/admin/AdminPage";
import { UsageDashboardPage } from "./pages/admin/UsageDashboardPage";
import { PainelGeograficoPage } from "./pages/geografia/PainelGeograficoPage";
import { PainelVariabilidadeGeograficaPage } from "./pages/variabilidade/PainelVariabilidadeGeograficaPage";

// Novas páginas
import { SobreprecoFormPage } from "./pages/sobrepreco/SobreprecoFormPage";
import { SobreprecoResultadosPage } from "./pages/sobrepreco/SobreprecoResultadosPage";
import { PainelSobreprecoGeograficoPage } from "./pages/sobrepreco/PainelSobreprecoGeograficoPage";

const AppRoutes = () => {
  const location = useLocation();
  const hideNavbar = location.pathname === "/login";

  return (
    <>
      {!hideNavbar && <Navbar />}
      <Routes>
        <Route path="/login" element={<LoginPage />} />
        <Route
          path="/sem-permissao"
          element={
            <PrivateRoute>
              <NoPermissionPage />
            </PrivateRoute>
          }
        />
        <Route path="/" element={<Navigate to="/login" replace />} />
        <Route
          path="/home"
          element={
            <PrivateRoute>
              <LandingPage />
            </PrivateRoute>
          }
        />
        <Route
          path="/admin"
          element={
            <PrivateRoute permission="admin.manage">
              <AdminPage />
            </PrivateRoute>
          }
        />
        <Route
          path="/admin/uso"
          element={
            <PrivateRoute permission="admin.usage.read">
              <UsageDashboardPage />
            </PrivateRoute>
          }
        />
        <Route
          path="/visualizer"
          element={
            <PrivateRoute permission="consulta.read">
              <Visualizacao3DPage />
            </PrivateRoute>
          }
        />
        <Route
          path="/query"
          element={
            <PrivateRoute permission="consulta.read">
              <ConsultasEmpenhos />
            </PrivateRoute>
          }
        />
        <Route
          path="/tabela_fracionamento"
          element={
            <PrivateRoute permission="fracionamento.read">
              <Fracionamentos />
            </PrivateRoute>
          }
        />
        <Route
          path="/indicadores-geograficos"
          element={
            <PrivateRoute permission="fracionamento.read">
              <PainelGeograficoPage />
            </PrivateRoute>
          }
        />
        <Route
          path="/variabilidade-semantica"
          element={
            <PrivateRoute permission="variabilidade.read">
              <VariabilidadeSemanticaPage />
            </PrivateRoute>
          }
        />
        <Route
          path="/variabilidade-semantica/geografia"
          element={
            <PrivateRoute permission="variabilidade.read">
              <PainelVariabilidadeGeograficaPage />
            </PrivateRoute>
          }
        />

        {/* Novo fluxo de sobrepreço */}
        <Route
          path="/sobrepreco"
          element={
            <PrivateRoute permission="sobrepreco.read">
              <SobreprecoFormPage />
            </PrivateRoute>
          }
        />
        <Route
          path="/sobrepreco/resultados"
          element={
            <PrivateRoute permission="sobrepreco.read">
              <SobreprecoResultadosPage />
            </PrivateRoute>
          }
        />
        <Route
          path="/sobrepreco/geografia"
          element={
            <PrivateRoute permission="sobrepreco.read">
              <PainelSobreprecoGeograficoPage />
            </PrivateRoute>
          }
        />
      </Routes>
    </>
  );
}

export default function App() {
  return (
    <Router
      basename="/nemesis"
      future={{ v7_startTransition: true, v7_relativeSplatPath: true }}
    >
      <AuthProvider>
        <UnidadesProvider>
          <AppRoutes />
        </UnidadesProvider>
      </AuthProvider>
    </Router>
  );
}
