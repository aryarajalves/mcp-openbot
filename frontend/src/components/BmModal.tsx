import { FormEvent, useState } from "react";
import type { BmPayload, BusinessManager } from "../api";

interface BmModalProps {
  initialBm: BusinessManager | null;
  onClose: () => void;
  onSave: (payload: BmPayload) => Promise<void>;
}

export function BmModal({ initialBm, onClose, onSave }: BmModalProps) {
  const isEditing = initialBm !== null;
  const [name, setName] = useState(initialBm?.name ?? "");
  const [accessToken, setAccessToken] = useState("");
  const [allowedAccountIds, setAllowedAccountIds] = useState(
    initialBm?.allowed_account_ids ?? "",
  );
  const [isActive, setIsActive] = useState(initialBm?.is_active ?? true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handleSubmit(event: FormEvent) {
    event.preventDefault();
    setError(null);
    setSaving(true);
    try {
      await onSave({
        name,
        ...(accessToken.trim() ? { access_token: accessToken.trim() } : {}),
        allowed_account_ids: allowedAccountIds,
        is_active: isActive,
      });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Erro ao salvar BM.");
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="modal-backdrop" role="dialog" aria-modal="true">
      <div className="card modal-card">
        <h2 className="title">{isEditing ? "Editar BM" : "Nova BM"}</h2>
        <p className="subtitle">
          Os tokens são criptografados antes de serem salvos no PostgreSQL.
        </p>

        <form
          className="stack"
          style={{ marginTop: 16 }}
          autoComplete="off"
          onSubmit={handleSubmit}
        >
          {error && (
            <div className="alert alert-error" role="alert">
              {error}
            </div>
          )}

          <div className="field">
            <label htmlFor="bm-name">Nome da BM</label>
            <input
              id="bm-name"
              name="bm_display_name"
              className="input"
              type="text"
              autoComplete="off"
              required
              placeholder="Ex.: BM Principal Crassus"
              value={name}
              onChange={(e) => setName(e.target.value)}
            />
          </div>

          <div className="field">
            <label htmlFor="bm-token">
              {isEditing
                ? "Novo Access Token (deixe em branco para manter o atual)"
                : "Access Token da Meta"}
            </label>
            <input
              id="bm-token"
              name="meta_access_token"
              className="input mono"
              type="password"
              autoComplete="new-password"
              spellCheck={false}
              required={!isEditing}
              placeholder="EAA..."
              value={accessToken}
              onChange={(e) => setAccessToken(e.target.value)}
            />
          </div>

          <div className="field">
            <label htmlFor="bm-accounts">
              Contas permitidas (opcional, separadas por vírgula)
            </label>
            <input
              id="bm-accounts"
              name="bm_allowed_accounts"
              className="input mono"
              type="text"
              autoComplete="off"
              placeholder="act_123456789, act_987654321"
              value={allowedAccountIds}
              onChange={(e) => setAllowedAccountIds(e.target.value)}
            />
          </div>

          <label className="checkbox-row">
            <input
              type="checkbox"
              checked={isActive}
              onChange={(e) => setIsActive(e.target.checked)}
            />
            BM ativa para o OpenBot
          </label>

          <div className="row" style={{ justifyContent: "flex-end", marginTop: 6 }}>
            <button type="button" className="btn" onClick={onClose}>
              Cancelar
            </button>
            <button
              type="submit"
              className="btn btn-primary"
              disabled={saving}
            >
              {saving ? "Salvando..." : "Salvar"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
