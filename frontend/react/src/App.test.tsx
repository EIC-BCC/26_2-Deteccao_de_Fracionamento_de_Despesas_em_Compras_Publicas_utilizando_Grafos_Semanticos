import React from "react";
import { render, screen } from "@testing-library/react";

import App from "./App";

jest.mock("./context/AuthContext", () => ({
  AuthProvider: ({ children }: { children: React.ReactNode }) => <>{children}</>,
  useAuth: () => ({ user: null, loading: false }),
}));
jest.mock("./components/PrivateRoute", () => ({
  PrivateRoute: ({ children }: { children: React.ReactNode }) => <>{children}</>,
}));
jest.mock("./components/Navbar", () => () => <nav>Navegação</nav>);
jest.mock("./pages/logIn/LogInPage", () => ({
  LoginPage: () => <h1>Login NEMESIS</h1>,
}));
jest.mock("pages/home/landingPage", () => ({
  LandingPage: () => <h1>Página inicial</h1>,
}));
jest.mock("pages/visualizacao3D/Visualizacao3DPage", () => ({
  Visualizacao3DPage: () => <div>Visualização 3D</div>,
}));
jest.mock("pages/consultaEmpenhos/ConsultaEmpenhosPage", () => ({
  ConsultasEmpenhos: () => <div>Consulta</div>,
}));
jest.mock("./pages/noPermission/NoPermissionPage", () => ({
  NoPermissionPage: () => <div>Sem permissão</div>,
}));
jest.mock("./pages/admin/AdminPage", () => ({
  AdminPage: () => <div>Administração</div>,
}));
jest.mock("./pages/admin/UsageDashboardPage", () => ({
  UsageDashboardPage: () => <div>Uso do sistema</div>,
}));
jest.mock("./pages/fracionamento/Fracionamentos", () => ({
  Fracionamentos: () => <div>Fracionamentos</div>,
}));
jest.mock("./pages/geografia/PainelGeograficoPage", () => ({
  PainelGeograficoPage: () => <div>Geografia</div>,
}));
jest.mock("./pages/variabilidade/VariabilidadeSemanticaPage", () => ({
  VariabilidadeSemanticaPage: () => <div>Variabilidade</div>,
}));
jest.mock("./pages/variabilidade/PainelVariabilidadeGeograficaPage", () => ({
  PainelVariabilidadeGeograficaPage: () => <div>Variabilidade geográfica</div>,
}));
jest.mock("./pages/sobrepreco/SobreprecoFormPage", () => ({
  SobreprecoFormPage: () => <div>Sobrepreço</div>,
}));
jest.mock("./pages/sobrepreco/SobreprecoResultadosPage", () => ({
  SobreprecoResultadosPage: () => <div>Resultados de sobrepreço</div>,
}));
jest.mock("./pages/sobrepreco/PainelSobreprecoGeograficoPage", () => ({
  PainelSobreprecoGeograficoPage: () => <div>Sobrepreço geográfico</div>,
}));

describe("application routes", () => {
  test("renders the login route without the navigation bar", () => {
    window.history.pushState({}, "", "/nemesis/login");

    render(<App />);

    expect(
      screen.getByRole("heading", { name: "Login NEMESIS" })
    ).toBeInTheDocument();
    expect(screen.queryByRole("navigation")).not.toBeInTheDocument();
  });

  test("renders a private route with the navigation bar", () => {
    window.history.pushState({}, "", "/nemesis/home");

    render(<App />);

    expect(
      screen.getByRole("heading", { name: "Página inicial" })
    ).toBeInTheDocument();
    expect(screen.getByRole("navigation")).toBeInTheDocument();
  });
});
