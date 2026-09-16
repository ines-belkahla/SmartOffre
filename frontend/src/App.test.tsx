import { render, screen, fireEvent, waitFor, cleanup } from "@testing-library/react";
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import App from "./App";

describe("Frontend UI - App Component", () => {
  beforeEach(() => {
    sessionStorage.clear();
    vi.restoreAllMocks();
  });

  afterEach(() => {
    cleanup();
  });

  it("renders login form by default with quick-fill role accounts", () => {
    render(<App />);

    expect(screen.getByRole("heading", { name: /Ouvrir votre espace/i })).toBeInTheDocument();
    expect(screen.getByLabelText(/Adresse e-mail/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/Mot de passe/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Entrer dans l'espace/i })).toBeInTheDocument();

    // Check quick-fill buttons
    expect(screen.getByRole("button", { name: "Ingénieur" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Directeur" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Administrateur" })).toBeInTheDocument();
  });

  it("populates email when quick-fill button is clicked", () => {
    render(<App />);
    const emailInput = screen.getByLabelText(/Adresse e-mail/i) as HTMLInputElement;

    fireEvent.click(screen.getByRole("button", { name: "Directeur" }));
    expect(emailInput.value).toBe("director@example.com");

    fireEvent.click(screen.getByRole("button", { name: "Administrateur" }));
    expect(emailInput.value).toBe("admin@example.com");
  });

  it("switches to signup mode and validates password confirmation", async () => {
    render(<App />);

    const signupToggle = screen.getByRole("button", { name: /S'inscrire/i });
    fireEvent.click(signupToggle);

    expect(screen.getByRole("heading", { name: /Créer votre espace/i })).toBeInTheDocument();
    expect(screen.getByLabelText(/Nom complet/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/Confirmer le mot de passe/i)).toBeInTheDocument();

    // Fill mismatched passwords
    const nameInput = screen.getByLabelText(/Nom complet/i);
    const emailInput = screen.getByLabelText(/Adresse e-mail/i);
    const passwordInput = screen.getByLabelText(/^Mot de passe/i);
    const confirmInput = screen.getByLabelText(/Confirmer le mot de passe/i);

    fireEvent.change(nameInput, { target: { value: "Nouvel Ingénieur" } });
    fireEvent.change(emailInput, { target: { value: "new@example.com" } });
    fireEvent.change(passwordInput, { target: { value: "password123" } });
    fireEvent.change(confirmInput, { target: { value: "differentPassword123" } });

    fireEvent.click(screen.getByRole("button", { name: /Créer mon compte/i }));

    await waitFor(() => {
      expect(screen.getByRole("alert")).toHaveTextContent("Les mots de passe ne correspondent pas.");
    });
  });
});
