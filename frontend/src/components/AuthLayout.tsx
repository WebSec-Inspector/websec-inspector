import React from "react";
import { Link } from "react-router-dom";

/** Layout compartilhado pelas telas de autenticação do Figma. */
export default function AuthLayout({ children }: { children: React.ReactNode }) {
  return (
    <main className="auth-page">
      <header className="auth-header">
        <Link to="/login" className="brand" aria-label="WebSec Inspector — início">
          <img className="brand-mark" src={`${import.meta.env.BASE_URL}websec-logo-v20261210.svg`} alt="" />
          <span>WebSec <b>Inspector</b></span>
        </Link>
      </header>

      <div className="auth-main">
        <section className="auth-story" aria-label="Sobre o WebSec Inspector">
          <div className="security-art" aria-hidden="true" />
          <div className="story-copy">
            <h2>Segurança hoje para um amanhã mais confiável.</h2>
            <p>Monitore riscos, acompanhe varreduras e proteja o que move o seu negócio.</p>
          </div>
        </section>
        <section className="auth-panel">{children}</section>
      </div>
    </main>
  );
}
