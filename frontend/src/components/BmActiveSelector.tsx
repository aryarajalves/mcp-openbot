import { FormEvent, useCallback, useEffect, useState } from "react";
import { type BmSelection, type BusinessManager, fetchBms } from "../api";

interface BmActiveSelectorProps {
  token: string;
  selection: BmSelection;
  selectedBm: BusinessManager | null;
  refreshKey: number;
  onSelectChange: (value: string) => Promise<void>;
}

export function BmActiveSelector({
  token,
  selection,
  selectedBm,
  refreshKey,
  onSelectChange,
}: BmActiveSelectorProps) {
  const [options, setOptions] = useState<BusinessManager[]>([]);
  const [searchInput, setSearchInput] = useState("");
  const [appliedSearch, setAppliedSearch] = useState("");
  const [loading, setLoading] = useState(false);

  const loadActiveOptions = useCallback(async () => {
    setLoading(true);
    try {
      const res = await fetchBms(token, {
        page: 1,
        limit: 20,
        is_active: true,
        ...(appliedSearch ? { search: appliedSearch } : {}),
      });
      setOptions(res.items);
    } catch {
      // Erros de rede/sessão são tratados no fluxo principal do App.
    } finally {
      setLoading(false);
    }
  }, [token, appliedSearch, refreshKey]);

  useEffect(() => {
    void loadActiveOptions();
  }, [loadActiveOptions]);

  function handleSearchSubmit(event: FormEvent) {
    event.preventDefault();
    setAppliedSearch(searchInput.trim());
  }

  function handleClearSearch() {
    setSearchInput("");
    setAppliedSearch("");
  }

  const dropdownValue =
    selection.mode === "single" && selection.selected_bm_id !== null
      ? String(selection.selected_bm_id)
      : "all";

  const displayOptions = [...options];
  if (
    selectedBm &&
    selectedBm.is_active &&
    !displayOptions.some((bm) => bm.id === selectedBm.id)
  ) {
    displayOptions.unshift(selectedBm);
  }

  return (
    <section className="card">
      <div className="stack">
        <form className="selector-search-row" onSubmit={handleSearchSubmit}>
          <input
            aria-label="Filtrar BMs ativas"
            className="input"
            type="search"
            placeholder="Filtrar BMs ativas..."
            value={searchInput}
            onChange={(e) => setSearchInput(e.target.value)}
          />
          <button className="btn" type="submit" disabled={loading}>
            Filtrar
          </button>
          {appliedSearch && (
            <button
              className="btn"
              type="button"
              onClick={handleClearSearch}
              disabled={loading}
            >
              Limpar
            </button>
          )}
        </form>

        <div className="field">
          <div className="row" style={{ justifyContent: "space-between" }}>
            <label htmlFor="active-bm-select">BM ativa no OpenBot</label>
            {loading && (
              <span className="subtitle" role="status">
                Carregando BMs ativas...
              </span>
            )}
          </div>
          <select
            id="active-bm-select"
            className="select"
            value={dropdownValue}
            disabled={loading}
            onChange={(e) => void onSelectChange(e.target.value)}
          >
            <option value="all">Todas as BMs ativas</option>
            {displayOptions.map((bm) => (
              <option key={bm.id} value={String(bm.id)}>
                {bm.name}
              </option>
            ))}
          </select>
        </div>
      </div>
    </section>
  );
}
