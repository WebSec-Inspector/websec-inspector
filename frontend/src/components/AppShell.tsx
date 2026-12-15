import React, { useEffect, useRef, useState } from "react";
import { Link, NavLink, useLocation } from "react-router-dom";
import { useAuth } from "../context/AuthContext";
import houseIcon from "../assets/figma/house.svg";
import scanIcon from "../assets/figma/scan-line.svg";
import logoutIcon from "../assets/figma/logout.svg";
import chevronDownIcon from "../assets/figma/chevron-down.svg";

type AppShellProps = {
  children: React.ReactNode;
  mode?: "user" | "admin";
};

const userNavigation = [
  { label: "Início", to: "/", icon: houseIcon, end: true },
  { label: "Nova varredura", to: "/scans/novo", icon: scanIcon },
  { label: "Todas as varreduras", to: "/varreduras", icon: scanIcon },
];

const adminNavigation = [
  { label: "Visão geral", to: "/admin", icon: houseIcon, end: true },
  { label: "Indicadores", to: "/admin/indicadores", icon: scanIcon },
  { label: "Usuários", to: "/admin/usuarios", icon: scanIcon },
  { label: "Perfis de acesso", to: "/admin/perfis", icon: scanIcon },
  { label: "Scans", to: "/admin/scans", icon: scanIcon },
  { label: "Histórico", to: "/admin/historico", icon: scanIcon },
];

function Brand() {
  return (
    <Link to="/" className="app-brand" aria-label="WebSec Inspector, início">
      <img className="app-brand__mark" src={`${import.meta.env.BASE_URL}websec-logo-v20261210.svg`} alt="" />
      <span>WebSec <b>Inspector</b></span>
    </Link>
  );
}

export default function AppShell({ children, mode = "user" }: AppShellProps) {
  const { currentUser, logout } = useAuth();
  const location = useLocation();
  const [accountOpen, setAccountOpen] = useState(false);
  const accountTrigger = useRef<HTMLButtonElement>(null);
  const navigation = mode === "admin" ? adminNavigation : userNavigation;

  useEffect(() => setAccountOpen(false), [location.pathname]);

  return (
    <div className={"app-shell app-shell--" + mode}>
      <a className="skip-link" href="#app-main-content">Pular para o conteúdo principal</a>
      <header className="app-header">
        <Brand />
        <div
          className="app-account"
          onKeyDown={(event) => {
            if (event.key === "Escape" && accountOpen) {
              setAccountOpen(false);
              accountTrigger.current?.focus();
            }
          }}
        >
          <button
            ref={accountTrigger}
            type="button"
            className="app-account__trigger"
            aria-expanded={accountOpen}
            aria-controls="app-account-menu"
            onClick={() => setAccountOpen((open) => !open)}
          >
            <span>{currentUser?.name || "Minha conta"}</span>
            <img src={chevronDownIcon} alt="" aria-hidden="true" />
          </button>
          <div id="app-account-menu" className="app-account__menu" hidden={!accountOpen}>
            <div className="app-account__identity">
              <strong>{currentUser?.name || "Conta WebSec"}</strong>
              <span>{currentUser?.email || "Perfil autenticado"}</span>
            </div>
            <Link to="/conta">
              Minha conta
            </Link>
            <button type="button" onClick={logout}>
              <img src={logoutIcon} alt="" aria-hidden="true" />
              Sair
            </button>
          </div>
        </div>
      </header>

      <div className="app-shell__body">
        <aside className="app-sidebar" aria-label={mode === "admin" ? "Navegação administrativa" : "Navegação principal"}>
          {mode === "admin" && (
            <div className="app-sidebar__context">
              <span>Administração</span>
              <small>Administrador</small>
            </div>
          )}
          <nav className="app-nav">
            {navigation.map((item) => (
              <NavLink
                key={item.to}
                to={item.to}
                end={item.end}
                className={({ isActive }) => "app-nav__link" + (isActive ? " is-active" : "")}
              >
                <img src={item.icon} alt="" aria-hidden="true" />
                <span>{item.label}</span>
              </NavLink>
            ))}
          </nav>
          {mode === "admin" && (
            <div className="app-sidebar__footer">
              <Link to="/" className="app-nav__return">
                Voltar ao dashboard
              </Link>
            </div>
          )}
        </aside>
        <main id="app-main-content" className="app-content" tabIndex={-1}>{children}</main>
      </div>
    </div>
  );
}
