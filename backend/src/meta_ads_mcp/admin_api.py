"""Rotas HTTP da API administrativa (Super Admin + BMs) e entrega da SPA React."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
import json
from pathlib import Path
from typing import Any

from jwt import PyJWTError
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, Response
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from meta_ads_mcp import service
from meta_ads_mcp.config import AdminAuthConfig
from meta_ads_mcp.db import (
    DEFAULT_LIMIT,
    DEFAULT_PAGE,
    MAX_LIMIT,
    AdminRepository,
)
from meta_ads_mcp.security import (
    LoginRateLimiter,
    create_access_token,
    decode_access_token,
    hash_password,
    needs_password_rehash,
    verify_password,
)


def _get_client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded:
        first_ip = forwarded.split(",", 1)[0].strip()
        if first_ip:
            return first_ip
    real_ip = request.headers.get("x-real-ip", "").strip()
    if real_ip:
        return real_ip
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


def _error(message: str, status_code: int = 400) -> JSONResponse:
    return JSONResponse({"error": message}, status_code=status_code)


def _parse_int_param(
    raw: str | None,
    *,
    name: str,
    default: int,
    min_value: int,
    max_value: int | None = None,
) -> int:
    if raw is None or not raw.strip():
        return default
    try:
        value = int(raw.strip())
    except ValueError as exc:
        raise ValueError(f"Parâmetro '{name}' deve ser um número inteiro.") from exc
    if value < min_value:
        raise ValueError(f"Parâmetro '{name}' deve ser >= {min_value}.")
    if max_value is not None and value > max_value:
        raise ValueError(f"Parâmetro '{name}' deve ser <= {max_value}.")
    return value


def _parse_bool_param(raw: str | None, *, name: str) -> bool | None:
    if raw is None or not raw.strip():
        return None
    normalized = raw.strip().lower()
    if normalized in ("true", "1"):
        return True
    if normalized in ("false", "0"):
        return False
    raise ValueError(f"Parâmetro '{name}' inválido. Use 'true' ou 'false'.")


def _resolve_selected_bm(
    repo: AdminRepository, selection: dict[str, Any]
) -> dict[str, Any] | None:
    selected_id = selection.get("selected_bm_id")
    if selection.get("mode") == "single" and selected_id is not None:
        return repo.get_bm(int(selected_id))
    return None


async def _read_json(request: Request) -> dict[str, Any] | None:
    try:
        data = await request.json()
    except (json.JSONDecodeError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _authenticate_admin(
    request: Request, auth_config: AdminAuthConfig
) -> dict[str, Any] | JSONResponse:
    auth_header = request.headers.get("authorization", "")
    scheme, _, token = auth_header.strip().partition(" ")
    token = token.strip()
    if scheme.lower() != "bearer" or not token:
        return JSONResponse(
            {"error": "Autenticação necessária."},
            status_code=401,
            headers={"WWW-Authenticate": "Bearer"},
        )
    try:
        claims = decode_access_token(token, auth_config.jwt_secret)
    except PyJWTError:
        return JSONResponse(
            {"error": "Sessão inválida ou expirada."},
            status_code=401,
            headers={"WWW-Authenticate": "Bearer"},
        )
    return {
        "id": int(claims["sub"]),
        "email": claims["email"],
        "role": claims.get("role", "super_admin"),
    }


def create_admin_routes(
    repo_getter: Callable[[], AdminRepository | None],
    auth_config: AdminAuthConfig,
    rate_limiter: LoginRateLimiter | None = None,
) -> list[Route]:
    """Cria as rotas REST /api/* para o painel administrativo React."""
    limiter = rate_limiter or LoginRateLimiter(
        max_attempts=auth_config.login_rate_limit_max_attempts,
        window_seconds=auth_config.login_rate_limit_window_seconds,
    )

    def _require_repo() -> AdminRepository | JSONResponse:
        repo = repo_getter()
        if repo is None:
            return _error(
                "PostgreSQL não configurado (defina DATABASE_URL).",
                status_code=503,
            )
        return repo

    async def login(request: Request) -> Response:
        repo_or_resp = _require_repo()
        if isinstance(repo_or_resp, JSONResponse):
            return repo_or_resp

        client_ip = _get_client_ip(request)
        retry_after = limiter.check(client_ip)
        if retry_after is not None:
            service.logger.warning(
                "[AUTH] Login bloqueado por rate limit para ip=%s retry_after=%ds",
                client_ip,
                retry_after,
            )
            return JSONResponse(
                {
                    "error": f"Muitas tentativas de login. Tente novamente em {retry_after}s."
                },
                status_code=429,
                headers={"Retry-After": str(retry_after)},
            )

        body = await _read_json(request)
        if body is None:
            return _error("JSON inválido.", status_code=400)

        email = str(body.get("email") or "").strip().lower()
        password = str(body.get("password") or "")
        if not email or not password:
            return _error("Informe e-mail e senha.", status_code=400)

        user = repo_or_resp.get_user_by_email(email)
        if user is None or not verify_password(password, user["password_hash"]):
            limiter.record_failure(client_ip)
            return _error("E-mail ou senha inválidos.", status_code=401)

        limiter.reset(client_ip)
        if needs_password_rehash(user["password_hash"]):
            repo_or_resp.update_user_password_hash(
                int(user["id"]), hash_password(password)
            )

        token = create_access_token(
            user_id=int(user["id"]),
            email=user["email"],
            role=user["role"],
            secret=auth_config.jwt_secret,
        )
        return JSONResponse(
            {
                "token": token,
                "user": {
                    "id": user["id"],
                    "email": user["email"],
                    "role": user["role"],
                },
            }
        )

    async def me(request: Request) -> Response:
        user_or_resp = _authenticate_admin(request, auth_config)
        if isinstance(user_or_resp, JSONResponse):
            return user_or_resp
        return JSONResponse({"user": user_or_resp})

    async def list_bms(request: Request) -> Response:
        user_or_resp = _authenticate_admin(request, auth_config)
        if isinstance(user_or_resp, JSONResponse):
            return user_or_resp
        repo_or_resp = _require_repo()
        if isinstance(repo_or_resp, JSONResponse):
            return repo_or_resp

        try:
            page = _parse_int_param(
                request.query_params.get("page"),
                name="page",
                default=DEFAULT_PAGE,
                min_value=1,
            )
            limit = _parse_int_param(
                request.query_params.get("limit"),
                name="limit",
                default=DEFAULT_LIMIT,
                min_value=1,
                max_value=MAX_LIMIT,
            )
            is_active = _parse_bool_param(
                request.query_params.get("is_active"),
                name="is_active",
            )
        except ValueError as exc:
            return _error(str(exc), status_code=400)

        raw_search = request.query_params.get("search")
        search = raw_search.strip() if raw_search is not None and raw_search.strip() else None

        paginated = repo_or_resp.list_bms(
            page=page,
            limit=limit,
            search=search,
            is_active=is_active,
        )
        selection = repo_or_resp.get_bm_selection()
        selected_bm = _resolve_selected_bm(repo_or_resp, selection)
        return JSONResponse(
            {
                "items": paginated["items"],
                "total": paginated["total"],
                "page": paginated["page"],
                "limit": paginated["limit"],
                "total_pages": paginated["total_pages"],
                "selection": selection,
                "selected_bm": selected_bm,
            }
        )

    async def create_bm(request: Request) -> Response:
        user_or_resp = _authenticate_admin(request, auth_config)
        if isinstance(user_or_resp, JSONResponse):
            return user_or_resp
        repo_or_resp = _require_repo()
        if isinstance(repo_or_resp, JSONResponse):
            return repo_or_resp

        body = await _read_json(request)
        if body is None:
            return _error("JSON inválido.", status_code=400)

        name = str(body.get("name") or "").strip()
        access_token = str(body.get("access_token") or "").strip()
        allowed_account_ids = str(body.get("allowed_account_ids") or "").strip()
        is_active = bool(body.get("is_active", True))

        if not name:
            return _error("Informe o nome da BM.", status_code=400)
        if not access_token:
            return _error("Informe o Access Token da Meta.", status_code=400)

        item = repo_or_resp.create_bm(
            name=name,
            access_token=access_token,
            allowed_account_ids=allowed_account_ids,
            is_active=is_active,
        )
        return JSONResponse({"item": item}, status_code=201)

    async def update_bm(request: Request) -> Response:
        user_or_resp = _authenticate_admin(request, auth_config)
        if isinstance(user_or_resp, JSONResponse):
            return user_or_resp
        repo_or_resp = _require_repo()
        if isinstance(repo_or_resp, JSONResponse):
            return repo_or_resp

        bm_id = int(request.path_params["bm_id"])
        body = await _read_json(request)
        if body is None:
            return _error("JSON inválido.", status_code=400)

        name = body.get("name")
        if name is not None:
            name = str(name).strip()
            if not name:
                return _error("Nome da BM não pode ser vazio.", status_code=400)

        access_token = body.get("access_token")
        if access_token is not None:
            access_token = str(access_token).strip() or None

        allowed_account_ids = body.get("allowed_account_ids")
        if allowed_account_ids is not None:
            allowed_account_ids = str(allowed_account_ids).strip()

        is_active = body.get("is_active")
        if is_active is not None:
            is_active = bool(is_active)

        item = repo_or_resp.update_bm(
            bm_id,
            name=name,
            access_token=access_token,
            allowed_account_ids=allowed_account_ids,
            is_active=is_active,
        )
        if item is None:
            return _error("BM não encontrada.", status_code=404)

        return JSONResponse({"item": item})

    async def delete_bm(request: Request) -> Response:
        user_or_resp = _authenticate_admin(request, auth_config)
        if isinstance(user_or_resp, JSONResponse):
            return user_or_resp
        repo_or_resp = _require_repo()
        if isinstance(repo_or_resp, JSONResponse):
            return repo_or_resp

        bm_id = int(request.path_params["bm_id"])
        if not repo_or_resp.delete_bm(bm_id):
            return _error("BM não encontrada.", status_code=404)

        return JSONResponse(
            {"deleted": True, "selection": repo_or_resp.get_bm_selection()}
        )

    async def get_bm_selection(request: Request) -> Response:
        user_or_resp = _authenticate_admin(request, auth_config)
        if isinstance(user_or_resp, JSONResponse):
            return user_or_resp
        repo_or_resp = _require_repo()
        if isinstance(repo_or_resp, JSONResponse):
            return repo_or_resp

        selection = repo_or_resp.get_bm_selection()
        return JSONResponse(
            {
                "selection": selection,
                "selected_bm": _resolve_selected_bm(repo_or_resp, selection),
            }
        )

    async def set_bm_selection(request: Request) -> Response:
        user_or_resp = _authenticate_admin(request, auth_config)
        if isinstance(user_or_resp, JSONResponse):
            return user_or_resp
        repo_or_resp = _require_repo()
        if isinstance(repo_or_resp, JSONResponse):
            return repo_or_resp

        body = await _read_json(request)
        if body is None:
            return _error("JSON inválido.", status_code=400)

        mode = str(body.get("mode") or "").strip().lower()
        selected_raw = body.get("selected_bm_id")

        if mode not in ("all", "single"):
            return _error("Modo inválido. Use 'all' ou 'single'.", status_code=400)

        selected_bm_id: int | None = None
        if mode == "single":
            if selected_raw is None:
                return _error(
                    "Selecione uma BM quando mode='single'.", status_code=400
                )
            try:
                selected_bm_id = int(selected_raw)
            except (TypeError, ValueError):
                return _error("selected_bm_id inválido.", status_code=400)

            bm = repo_or_resp.get_bm(selected_bm_id)
            if bm is None:
                return _error("BM selecionada não encontrada.", status_code=404)
            if not bm["is_active"]:
                return _error(
                    "Ative a BM antes de selecioná-la no dropdown.",
                    status_code=400,
                )

        selection = repo_or_resp.set_bm_selection(mode, selected_bm_id)
        return JSONResponse(
            {
                "selection": selection,
                "selected_bm": _resolve_selected_bm(repo_or_resp, selection),
            }
        )

    return [
        Route("/api/auth/login", login, methods=["POST"]),
        Route("/api/auth/me", me, methods=["GET"]),
        Route("/api/bms", list_bms, methods=["GET"]),
        Route("/api/bms", create_bm, methods=["POST"]),
        Route("/api/bms/{bm_id:int}", update_bm, methods=["PUT"]),
        Route("/api/bms/{bm_id:int}", delete_bm, methods=["DELETE"]),
        Route("/api/settings/bm-selection", get_bm_selection, methods=["GET"]),
        Route("/api/settings/bm-selection", set_bm_selection, methods=["PUT"]),
    ]


def create_spa_routes(static_dir: Path | None) -> list[Route | Mount]:
    """Cria rotas para servir a SPA React compilada e seus arquivos estáticos."""
    if static_dir is None:
        return []
    resolved_root = static_dir.resolve()
    index_file = resolved_root / "index.html"
    if not index_file.is_file():
        return []

    async def serve_index(_request: Request) -> FileResponse:
        return FileResponse(index_file)

    def _make_file_handler(target: Path) -> Callable[[Request], Awaitable[FileResponse]]:
        async def _serve_file(_request: Request) -> FileResponse:
            return FileResponse(target)

        return _serve_file

    routes: list[Route | Mount] = []
    assets_dir = resolved_root / "assets"
    if assets_dir.is_dir():
        routes.append(
            Mount("/assets", app=StaticFiles(directory=str(assets_dir)), name="assets")
        )

    for entry in sorted(resolved_root.rglob("*")):
        if not entry.is_file():
            continue
        resolved_entry = entry.resolve()
        if not resolved_entry.is_relative_to(resolved_root):
            continue
        rel = resolved_entry.relative_to(resolved_root)
        if rel.parts[0] == "assets" or rel.as_posix() == "index.html":
            continue
        routes.append(
            Route(
                f"/{rel.as_posix()}",
                _make_file_handler(resolved_entry),
                methods=["GET"],
            )
        )

    routes.append(Route("/", serve_index, methods=["GET"]))
    routes.append(Route("/admin", serve_index, methods=["GET"]))
    return routes
