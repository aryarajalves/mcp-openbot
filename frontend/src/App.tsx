import { FormEvent, useCallback, useEffect, useState } from "react";
import {
  type AdminUser,
  type BmPayload,
  type BmSelection,
  type BusinessManager,
  createBm,
  deleteBm,
  fetchBms,
  fetchMe,
  login,
  updateBm,
  updateBmSelection,
} from "./api";
import { BmActiveSelector } from "./components/BmActiveSelector";
import { BmModal } from "./components/BmModal";
import { LoginForm } from "./components/LoginForm";
import { PaginationBar } from "./components/PaginationBar";

const TOKEN_STORAGE_KEY = "mcp_admin_jwt";
type StatusFilter = "all" | "active" | "inactive";

export function App() {
  const [token, setToken] = useState<string | null>(() =>
    localStorage.getItem(TOKEN_STORAGE_KEY),
  );
  const [user, setUser] = useState<AdminUser | null>(null);
  const [bms, setBms] = useState<BusinessManager[]>([]);
  const [page, setPage] = useState(1);
  const [limit, setLimit] = useState(20);
  const [total, setTotal] = useState(0);
  const [totalPages, setTotalPages] = useState(0);
  const [searchInput, setSearchInput] = useState("");
  const [appliedSearch, setAppliedSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState<StatusFilter>("all");
  const [loadingBms, setLoadingBms] = useState(false);
  const [selection, setSelection] = useState<BmSelection>({
    mode: "all",
    selected_bm_id: null,
  });
  const [selectedBm, setSelectedBm] = useState<BusinessManager | null>(null);
  const [selectorRefreshKey, setSelectorRefreshKey] = useState(0);
  const [loginError, setLoginError] = useState<string | null>(null);
  const [statusMessage, setStatusMessage] = useState<string | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [modalOpen, setModalOpen] = useState(false);
  const [editingBm, setEditingBm] = useState<BusinessManager | null>(null);

  const loadBmsPage = useCallback(
    async (
      authToken: string,
      targetPage = page,
      targetLimit = limit,
      targetSearch = appliedSearch,
      targetStatus = statusFilter,
    ) => {
      setLoadingBms(true);
      try {
        const bmsRes = await fetchBms(authToken, {
          page: targetPage,
          limit: targetLimit,
          ...(targetSearch ? { search: targetSearch } : {}),
          ...(targetStatus === "all"
            ? {}
            : { is_active: targetStatus === "active" }),
        });
        setBms(bmsRes.items);
        setTotal(bmsRes.total ?? bmsRes.items.length);
        setPage(bmsRes.page ?? targetPage);
        setLimit(bmsRes.limit ?? targetLimit);
        setTotalPages(bmsRes.total_pages ?? (bmsRes.items.length > 0 ? 1 : 0));
        setSelection(bmsRes.selection);
        setSelectedBm(bmsRes.selected_bm ?? null);
      } finally {
        setLoadingBms(false);
      }
    },
    [page, limit, appliedSearch, statusFilter],
  );

  useEffect(() => {
    if (!token) {
      return;
    }
    fetchMe(token)
      .then((meRes) => {
        setUser(meRes.user);
      })
      .catch(() => {
        localStorage.removeItem(TOKEN_STORAGE_KEY);
        setToken(null);
        setUser(null);
      });
  }, [token]);

  useEffect(() => {
    if (!token) {
      return;
    }
    loadBmsPage(token, page, limit, appliedSearch, statusFilter).catch((err) => {
      setErrorMessage(
        err instanceof Error ? err.message : "Erro ao carregar Business Managers.",
      );
    });
  }, [token, page, limit, appliedSearch, statusFilter, loadBmsPage]);

  async function handleLogin(email: string, password: string) {
    setLoginError(null);
    try {
      const res = await login(email, password);
      localStorage.setItem(TOKEN_STORAGE_KEY, res.token);
      setUser(res.user);
      setToken(res.token);
    } catch (err) {
      setLoginError(err instanceof Error ? err.message : "Falha no login.");
    }
  }

  function handleLogout() {
    localStorage.removeItem(TOKEN_STORAGE_KEY);
    setToken(null);
    setUser(null);
    setBms([]);
    setTotal(0);
    setTotalPages(0);
    setPage(1);
    setSearchInput("");
    setAppliedSearch("");
    setStatusFilter("all");
    setSelectedBm(null);
    setStatusMessage(null);
    setErrorMessage(null);
  }

  async function handleSelectionChange(value: string) {
    if (!token) return;
    setErrorMessage(null);
    setStatusMessage(null);
    const next: BmSelection =
      value === "all"
        ? { mode: "all", selected_bm_id: null }
        : { mode: "single", selected_bm_id: Number(value) };

    try {
      const res = await updateBmSelection(token, next);
      setSelection(res.selection);
      if (res.selected_bm !== undefined) {
        setSelectedBm(res.selected_bm);
      } else if (next.mode === "all") {
        setSelectedBm(null);
      }
      setStatusMessage(
        "Alteração aplicada em tempo real — sem reiniciar o Docker.",
      );
    } catch (err) {
      setErrorMessage(
        err instanceof Error ? err.message : "Erro ao alterar seleção.",
      );
    }
  }

  async function handleSaveBm(payload: BmPayload) {
    if (!token) return;
    setErrorMessage(null);
    setStatusMessage(null);
    if (editingBm) {
      await updateBm(token, editingBm.id, payload);
      setStatusMessage("BM atualizada com sucesso.");
    } else {
      await createBm(token, payload);
      setStatusMessage("BM cadastrada com sucesso.");
    }
    setModalOpen(false);
    setEditingBm(null);
    setSelectorRefreshKey((prev) => prev + 1);
    await loadBmsPage(token, page, limit, appliedSearch, statusFilter);
  }

  async function handleToggleActive(bm: BusinessManager) {
    if (!token) return;
    setErrorMessage(null);
    setStatusMessage(null);
    try {
      await updateBm(token, bm.id, { is_active: !bm.is_active });
      setSelectorRefreshKey((prev) => prev + 1);
      await loadBmsPage(token, page, limit, appliedSearch, statusFilter);
      setStatusMessage(
        `BM "${bm.name}" ${!bm.is_active ? "ativada" : "desativada"} em tempo real.`,
      );
    } catch (err) {
      setErrorMessage(
        err instanceof Error ? err.message : "Erro ao atualizar status.",
      );
    }
  }

  async function handleDeleteBm(bm: BusinessManager) {
    if (!token) return;
    setErrorMessage(null);
    setStatusMessage(null);
    try {
      await deleteBm(token, bm.id);
      setSelectorRefreshKey((prev) => prev + 1);
      const nextPage = bms.length === 1 && page > 1 ? page - 1 : page;
      if (nextPage !== page) {
        setPage(nextPage);
      } else {
        await loadBmsPage(token, nextPage, limit, appliedSearch, statusFilter);
      }
      setStatusMessage(`BM "${bm.name}" removida.`);
    } catch (err) {
      setErrorMessage(
        err instanceof Error ? err.message : "Erro ao remover BM.",
      );
    }
  }

  function handleSearchSubmit(event: FormEvent) {
    event.preventDefault();
    setPage(1);
    setAppliedSearch(searchInput.trim());
  }

  function handleClearFilters() {
    setSearchInput("");
    setAppliedSearch("");
    setStatusFilter("all");
    setPage(1);
  }

  if (!token) {
    return <LoginForm onSubmit={handleLogin} error={loginError} />;
  }

  return (
    <div className="page-shell">
      <header className="topbar">
        <div>
          <h1 className="title">Painel MCP · Gerenciador de BMs</h1>
          <p className="subtitle">
            Troque a BM ativa para o OpenBot sem reiniciar o container Docker.
          </p>
        </div>

        <div className="row">
          {user && (
            <>
              <span className="subtitle">{user.email}</span>
              <span className="badge badge-info">Super Admin</span>
            </>
          )}
          <button className="btn" type="button" onClick={handleLogout}>
            Sair
          </button>
        </div>
      </header>

      <div className="stack">
        {statusMessage && (
          <div className="alert alert-success" role="status">
            {statusMessage}
          </div>
        )}
        {errorMessage && (
          <div className="alert alert-error" role="alert">
            {errorMessage}
          </div>
        )}

        <BmActiveSelector
          token={token}
          selection={selection}
          selectedBm={selectedBm}
          refreshKey={selectorRefreshKey}
          onSelectChange={handleSelectionChange}
        />

        <section className="card">
          <div className="topbar" style={{ marginBottom: 8 }}>
            <div>
              <h2 className="title" style={{ fontSize: "1.1rem" }}>
                Business Managers cadastradas
              </h2>
              <p className="subtitle">
                Tokens salvos com criptografia no PostgreSQL.
              </p>
            </div>
            <button
              className="btn btn-primary"
              type="button"
              onClick={() => {
                setEditingBm(null);
                setModalOpen(true);
              }}
            >
              + Nova BM
            </button>
          </div>

          <form className="filters-bar" onSubmit={handleSearchSubmit}>
            <input
              aria-label="Buscar BM por nome ou conta"
              className="input filters-search-input"
              type="search"
              placeholder="Buscar por nome ou conta permitida..."
              value={searchInput}
              onChange={(e) => setSearchInput(e.target.value)}
            />
            <select
              aria-label="Filtrar por status"
              className="select filters-status-select"
              value={statusFilter}
              onChange={(e) => {
                setPage(1);
                setStatusFilter(e.target.value as StatusFilter);
              }}
            >
              <option value="all">Todos os status</option>
              <option value="active">Somente ativas</option>
              <option value="inactive">Somente inativas</option>
            </select>
            <button className="btn" type="submit" disabled={loadingBms}>
              Buscar
            </button>
            {(appliedSearch || statusFilter !== "all") && (
              <button
                className="btn"
                type="button"
                onClick={handleClearFilters}
                disabled={loadingBms}
              >
                Limpar filtros
              </button>
            )}
          </form>

          {loadingBms && bms.length === 0 ? (
            <p className="subtitle" style={{ marginTop: 14 }}>
              Carregando Business Managers...
            </p>
          ) : bms.length === 0 ? (
            <p className="subtitle" style={{ marginTop: 14 }}>
              {appliedSearch || statusFilter !== "all"
                ? "Nenhuma BM encontrada para os filtros aplicados."
                : 'Nenhuma BM cadastrada ainda. Clique em "+ Nova BM" para adicionar.'}
            </p>
          ) : (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Nome</th>
                    <th>Token</th>
                    <th>Contas permitidas</th>
                    <th>Status</th>
                    <th>Ações</th>
                  </tr>
                </thead>
                <tbody>
                  {bms.map((bm) => (
                    <tr key={bm.id}>
                      <td>{bm.name}</td>
                      <td className="mono">{bm.token_masked}</td>
                      <td className="mono">
                        {bm.allowed_account_ids || "Todas"}
                      </td>
                      <td>
                        <span
                          className={`badge ${
                            bm.is_active ? "badge-active" : "badge-inactive"
                          }`}
                        >
                          {bm.is_active ? "Ativa" : "Inativa"}
                        </span>
                      </td>
                      <td>
                        <div className="row">
                          <button
                            className="btn"
                            type="button"
                            onClick={() => handleToggleActive(bm)}
                          >
                            {bm.is_active ? "Desativar" : "Ativar"}
                          </button>
                          <button
                            className="btn"
                            type="button"
                            onClick={() => {
                              setEditingBm(bm);
                              setModalOpen(true);
                            }}
                          >
                            Editar
                          </button>
                          <button
                            className="btn btn-danger"
                            type="button"
                            onClick={() => handleDeleteBm(bm)}
                          >
                            Excluir
                          </button>
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          <PaginationBar
            page={page}
            limit={limit}
            total={total}
            totalPages={totalPages}
            loading={loadingBms}
            onPageChange={(nextPage) => setPage(nextPage)}
            onLimitChange={(nextLimit) => {
              setPage(1);
              setLimit(nextLimit);
            }}
          />
        </section>
      </div>

      {modalOpen && (
        <BmModal
          initialBm={editingBm}
          onClose={() => {
            setModalOpen(false);
            setEditingBm(null);
          }}
          onSave={handleSaveBm}
        />
      )}
    </div>
  );
}

export default App;
