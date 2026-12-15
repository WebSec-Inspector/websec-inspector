import React from "react";
import { fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { expect, test } from "vitest";
import { AuthProvider } from "../../src/context/AuthContext";
import AppShell from "../../src/components/AppShell";

function renderShell() {
  return render(
    <MemoryRouter>
      <AuthProvider>
        <AppShell mode="admin"><h1>Conteúdo principal</h1></AppShell>
      </AuthProvider>
    </MemoryRouter>,
  );
}

test("provides one main landmark and a skip link to its content", () => {
  renderShell();

  expect(screen.getAllByRole("main")).toHaveLength(1);
  expect(screen.getByRole("link", { name: "Pular para o conteúdo principal" }))
    .toHaveAttribute("href", "#app-main-content");
  expect(document.getElementById("app-main-content")).toHaveAttribute("tabindex", "-1");
});

test("account disclosure remains keyboard accessible without claiming menu semantics", () => {
  renderShell();

  const trigger = screen.getByRole("button", { name: "Minha conta" });
  expect(trigger).toHaveAttribute("aria-expanded", "false");
  expect(trigger).toHaveAttribute("aria-controls", "app-account-menu");
  expect(screen.queryByRole("menu")).not.toBeInTheDocument();
  expect(screen.getByText("Administrador")).toBeInTheDocument();

  fireEvent.click(trigger);
  expect(trigger).toHaveAttribute("aria-expanded", "true");
  const accountLink = screen.getByRole("link", { name: "Minha conta" });
  expect(accountLink).toBeInTheDocument();
  fireEvent.keyDown(accountLink, { key: "Escape" });

  expect(screen.queryByRole("link", { name: "Minha conta" })).not.toBeInTheDocument();
  expect(trigger).toHaveAttribute("aria-expanded", "false");
  expect(document.activeElement).toBe(trigger);
});
