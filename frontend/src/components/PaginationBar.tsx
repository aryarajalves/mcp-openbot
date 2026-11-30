interface PaginationBarProps {
  page: number;
  limit: number;
  total: number;
  totalPages: number;
  loading?: boolean;
  onPageChange: (nextPage: number) => void;
  onLimitChange: (nextLimit: number) => void;
}

const LIMIT_OPTIONS = [10, 20, 50, 100];

export function PaginationBar({
  page,
  limit,
  total,
  totalPages,
  loading = false,
  onPageChange,
  onLimitChange,
}: PaginationBarProps) {
  const safeTotalPages = Math.max(totalPages, 1);

  return (
    <div className="pagination-bar" aria-label="Paginação de Business Managers">
      <span className="subtitle">
        Página {page} de {safeTotalPages} · {total} BM(s)
      </span>

      <div className="row">
        <label className="pagination-limit-label" htmlFor="bms-limit-select">
          Por página:
        </label>
        <select
          id="bms-limit-select"
          className="select pagination-limit-select"
          value={String(limit)}
          disabled={loading}
          onChange={(e) => onLimitChange(Number(e.target.value))}
        >
          {LIMIT_OPTIONS.map((opt) => (
            <option key={opt} value={String(opt)}>
              {opt}
            </option>
          ))}
        </select>

        <button
          className="btn"
          type="button"
          disabled={loading || page <= 1}
          onClick={() => onPageChange(page - 1)}
        >
          Anterior
        </button>
        <button
          className="btn"
          type="button"
          disabled={loading || totalPages === 0 || page >= totalPages}
          onClick={() => onPageChange(page + 1)}
        >
          Próxima
        </button>
      </div>
    </div>
  );
}
