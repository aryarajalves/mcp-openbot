import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import App from "../App";
import type { BmSelection, BusinessManager } from "../api";

function mockJsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function buildPaginatedBmsResponse(
  urlStr: string,
  allItems: BusinessManager[],
  selection: BmSelection,
) {
  const url = new URL(urlStr, "http://localhost");
  const page = Number(url.searchParams.get("page") || "1");
  const limit = Number(url.searchParams.get("limit") || "20");
  const search = (url.searchParams.get("search") || "").trim().toLowerCase();
  const isActiveParam = url.searchParams.get("is_active");

  const filtered = allItems.filter((bm) => {
    if (isActiveParam === "true" && !bm.is_active) return false;
    if (isActiveParam === "false" && bm.is_active) return false;
    if (
      search &&
      !bm.name.toLowerCase().includes(search) &&
      !bm.allowed_account_ids.toLowerCase().includes(search)
    ) {
      return false;
    }
    return true;
  });

  const total = filtered.length;
  const total_pages = total > 0 ? Math.ceil(total / limit) : 0;
  const offset = (page - 1) * limit;
  const items = filtered.slice(offset, offset + limit);
  const selected_bm =
    selection.mode === "single" && selection.selected_bm_id !== null
      ? allItems.find((bm) => bm.id === selection.selected_bm_id) ?? null
      : null;

  return {
    items,
    total,
    page,
    limit,
    total_pages,
    selection,
    selected_bm,
  };
}

describe("Painel Admin MCP React", () => {
  beforeEach(() => {
    localStorage.clear();
    vi.restoreAllMocks();
  });

  it("realiza login de Super Admin, exibe erro se inválido e permite sair", async () => {
    const user = userEvent.setup();
    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation(
      async (input, init) => {
        const url = String(input);
        if (url === "/api/auth/login" && init?.method === "POST") {
          const body = JSON.parse(String(init.body));
          if (body.password === "errada") {
            return mockJsonResponse({ error: "E-mail ou senha inválidos." }, 401);
          }
          return mockJsonResponse({
            token: "jwt-token-123",
            user: { id: 1, email: "super@crassus.com", role: "super_admin" },
          });
        }
        if (url === "/api/auth/me") {
          return mockJsonResponse({
            user: { id: 1, email: "super@crassus.com", role: "super_admin" },
          });
        }
        if (url.startsWith("/api/bms")) {
          return mockJsonResponse(
            buildPaginatedBmsResponse(
              url,
              [],
              { mode: "all", selected_bm_id: null },
            ),
          );
        }
        return mockJsonResponse({ error: "Not found" }, 404);
      },
    );

    render(<App />);

    const heroImg = screen.getByAltText("Ilustração do Painel MCP Meta Ads");
    expect(heroImg).toBeInTheDocument();
    expect(heroImg).toHaveAttribute("src", "/login-hero.jpg");

    const passwordInputField = screen.getByLabelText("Senha");
    expect(passwordInputField).toHaveAttribute("type", "password");
    await user.click(screen.getByRole("button", { name: "Mostrar senha" }));
    expect(passwordInputField).toHaveAttribute("type", "text");
    await user.click(screen.getByRole("button", { name: "Ocultar senha" }));
    expect(passwordInputField).toHaveAttribute("type", "password");

    await user.type(screen.getByLabelText("E-mail"), "super@crassus.com");
    await user.type(passwordInputField, "errada");
    await user.click(screen.getByRole("button", { name: "Entrar" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "E-mail ou senha inválidos.",
    );

    const passwordInput = screen.getByLabelText("Senha");
    await user.clear(passwordInput);
    await user.type(passwordInput, "correta");
    await user.click(screen.getByRole("button", { name: "Entrar" }));

    expect(
      await screen.findByText("Painel MCP · Gerenciador de BMs"),
    ).toBeInTheDocument();
    expect(screen.getByText("super@crassus.com")).toBeInTheDocument();
    expect(screen.getByText("Super Admin")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Sair" }));
    expect(
      await screen.findByText("Painel MCP · Meta Ads"),
    ).toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalled();
  });

  it("exibe mensagem de rate limit (429) na tela de login", async () => {
    const user = userEvent.setup();
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      mockJsonResponse(
        { error: "Muitas tentativas de login. Tente novamente em 900s." },
        429,
      ),
    );

    render(<App />);
    await user.type(screen.getByLabelText("E-mail"), "super@crassus.com");
    await user.type(screen.getByLabelText("Senha"), "errada");
    await user.click(screen.getByRole("button", { name: "Entrar" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Muitas tentativas de login. Tente novamente em 900s.",
    );
  });

  it("cria, edita, alterna status, seleciona no dropdown e exclui BMs sem reiniciar Docker", async () => {
    const user = userEvent.setup();
    localStorage.setItem("mcp_admin_jwt", "jwt-token-123");

    let nextId = 2;
    let items: BusinessManager[] = [
      {
        id: 1,
        name: "BM Principal",
        token_masked: "EAA111...9999",
        allowed_account_ids: "act_1001",
        is_active: true,
        created_at: "2026-11-28T14:00:00Z",
        updated_at: "2026-11-28T14:00:00Z",
      },
    ];
    let selection: BmSelection = { mode: "all", selected_bm_id: null };

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      const method = init?.method ?? "GET";

      if (url === "/api/auth/me") {
        return mockJsonResponse({
          user: { id: 1, email: "super@crassus.com", role: "super_admin" },
        });
      }
      if (url.startsWith("/api/bms") && method === "GET") {
        return mockJsonResponse(buildPaginatedBmsResponse(url, items, selection));
      }
      if (url === "/api/bms" && method === "POST") {
        const body = JSON.parse(String(init?.body));
        const created: BusinessManager = {
          id: nextId++,
          name: body.name,
          token_masked: "EAA222...8888",
          allowed_account_ids: body.allowed_account_ids || "",
          is_active: body.is_active ?? true,
          created_at: "2026-11-28T14:05:00Z",
          updated_at: "2026-11-28T14:05:00Z",
        };
        items = [...items, created];
        return mockJsonResponse({ item: created }, 201);
      }
      if (url.startsWith("/api/bms/") && method === "PUT") {
        const id = Number(url.split("/").pop());
        const body = JSON.parse(String(init?.body));
        items = items.map((bm) =>
          bm.id === id ? { ...bm, ...body } : bm,
        );
        const updated = items.find((bm) => bm.id === id)!;
        return mockJsonResponse({ item: updated });
      }
      if (url.startsWith("/api/bms/") && method === "DELETE") {
        const id = Number(url.split("/").pop());
        items = items.filter((bm) => bm.id !== id);
        if (selection.selected_bm_id === id) {
          selection = { mode: "all", selected_bm_id: null };
        }
        return mockJsonResponse({ deleted: true, selection });
      }
      if (url === "/api/settings/bm-selection" && method === "PUT") {
        selection = JSON.parse(String(init?.body));
        return mockJsonResponse({ selection });
      }
      return mockJsonResponse({ error: "Not found" }, 404);
    });

    render(<App />);

    const table = await screen.findByRole("table");
    expect(within(table).getByText("BM Principal")).toBeInTheDocument();

    // Selecionar BM Principal no dropdown em tempo real
    const select = screen.getByLabelText("BM ativa no OpenBot");
    await user.selectOptions(select, "1");
    expect(await screen.findByRole("status")).toHaveTextContent(
      "Alteração aplicada em tempo real — sem reiniciar o Docker.",
    );

    // Abrir popup "+ Nova BM" e criar BM Contingencia
    await user.click(screen.getByRole("button", { name: "+ Nova BM" }));
    expect(screen.getByRole("dialog")).toBeInTheDocument();
    const bmNameInput = screen.getByLabelText("Nome da BM");
    const bmTokenInput = screen.getByLabelText("Access Token da Meta");
    expect(bmNameInput).toHaveValue("");
    expect(bmNameInput).toHaveAttribute("autocomplete", "off");
    expect(bmTokenInput).toHaveValue("");
    expect(bmTokenInput).toHaveAttribute("autocomplete", "new-password");
    await user.type(bmNameInput, "BM Contingencia");
    await user.type(bmTokenInput, "EAA2222228888");
    await user.type(
      screen.getByLabelText("Contas permitidas (opcional, separadas por vírgula)"),
      "act_2002",
    );
    await user.click(screen.getByRole("button", { name: "Salvar" }));

    await waitFor(() => {
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    });
    expect(within(table).getByText("BM Contingencia")).toBeInTheDocument();
    expect(within(table).getByText("EAA222...8888")).toBeInTheDocument();

    // Editar BM Contingencia
    const editButtons = screen.getAllByRole("button", { name: "Editar" });
    await user.click(editButtons[1]);
    const nameInput = screen.getByLabelText("Nome da BM");
    await user.clear(nameInput);
    await user.type(nameInput, "BM Contingencia Editada");
    await user.click(screen.getByRole("button", { name: "Salvar" }));

    expect(
      await within(table).findByText("BM Contingencia Editada"),
    ).toBeInTheDocument();

    // Desativar a segunda BM
    const toggleButtons = screen.getAllByRole("button", { name: "Desativar" });
    await user.click(toggleButtons[1]);
    expect(await within(table).findByText("Inativa")).toBeInTheDocument();

    // Excluir a segunda BM
    const deleteButtons = screen.getAllByRole("button", { name: "Excluir" });
    await user.click(deleteButtons[1]);
    await waitFor(() => {
      expect(
        within(table).queryByText("BM Contingencia Editada"),
      ).not.toBeInTheDocument();
    });
  });

  it("pagina a tabela de BMs, aplica filtros no backend e mantém o seletor de BMs ativas independente da página", async () => {
    const user = userEvent.setup();
    localStorage.setItem("mcp_admin_jwt", "jwt-token-123");

    const allItems: BusinessManager[] = Array.from({ length: 12 }, (_, idx) => {
      const id = idx + 1;
      return {
        id,
        name: `BM ${String(id).padStart(2, "0")}`,
        token_masked: `EAA${id}...9999`,
        allowed_account_ids: `act_${id}`,
        is_active: id !== 2,
        created_at: "2026-11-28T14:00:00Z",
        updated_at: "2026-11-28T14:00:00Z",
      };
    });
    // Seleciona a BM 12 (que está na página 2 quando limit=10)
    let selection: BmSelection = { mode: "single", selected_bm_id: 12 };
    const requestedUrls: string[] = [];

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      requestedUrls.push(url);
      const method = init?.method ?? "GET";

      if (url === "/api/auth/me") {
        return mockJsonResponse({
          user: { id: 1, email: "super@crassus.com", role: "super_admin" },
        });
      }
      if (url.startsWith("/api/bms") && method === "GET") {
        // Simula o endpoint do seletor retornando apenas 5 BMs ativas iniciais (sem a 12) para validar o fallback de selected_bm
        const parsed = new URL(url, "http://localhost");
        const res = buildPaginatedBmsResponse(url, allItems, selection);
        if (parsed.searchParams.get("is_active") === "true" && !parsed.searchParams.get("search")) {
          res.items = res.items.slice(0, 5);
        }
        return mockJsonResponse(res);
      }
      if (url === "/api/settings/bm-selection" && method === "PUT") {
        selection = JSON.parse(String(init?.body));
        const selected_bm =
          selection.mode === "single" && selection.selected_bm_id !== null
            ? allItems.find((bm) => bm.id === selection.selected_bm_id) ?? null
            : null;
        return mockJsonResponse({ selection, selected_bm });
      }
      return mockJsonResponse({ error: "Not found" }, 404);
    });

    render(<App />);

    const table = await screen.findByRole("table");
    expect(within(table).getByText("BM 01")).toBeInTheDocument();

    // O seletor independente recebeu is_active=true e preserva BM 12 selecionada mesmo fora da página 1
    const activeSelect = screen.getByLabelText("BM ativa no OpenBot") as HTMLSelectElement;
    await waitFor(() => {
      expect(activeSelect.value).toBe("12");
      expect(within(activeSelect).getByText("BM 12")).toBeInTheDocument();
    });
    expect(requestedUrls.some((u) => u.includes("is_active=true"))).toBe(true);

    // Alterar itens por página para 10 e navegar para Página 2
    await user.selectOptions(screen.getByLabelText("Por página:"), "10");
    expect(await within(table).findByText("BM 10")).toBeInTheDocument();
    expect(within(table).queryByText("BM 11")).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Próxima" }));
    expect(await within(table).findByText("BM 11")).toBeInTheDocument();
    expect(within(table).getByText("BM 12")).toBeInTheDocument();
    expect(screen.getByText("Página 2 de 2 · 12 BM(s)")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Anterior" }));
    expect(await within(table).findByText("BM 01")).toBeInTheDocument();

    // Buscar por nome no backend e filtrar por status inativa
    await user.type(screen.getByLabelText("Buscar BM por nome ou conta"), "BM 02");
    await user.click(screen.getByRole("button", { name: "Buscar" }));
    expect(await within(table).findByText("BM 02")).toBeInTheDocument();
    expect(
      requestedUrls.some((u) => u.includes("search=BM+02") && u.includes("page=1")),
    ).toBe(true);

    await user.selectOptions(screen.getByLabelText("Filtrar por status"), "inactive");
    expect(
      requestedUrls.some((u) => u.includes("is_active=false")),
    ).toBe(true);
  });
});
