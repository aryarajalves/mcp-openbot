"""Registro modular das 17 tools MCP para o servidor separado de Instagram."""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from mcp.server.mcpserver import MCPServer

from meta_ads_mcp import instagram_service
from meta_ads_mcp.instagram_client import InstagramClient
from meta_ads_mcp.mcp_tools import _execute_logged_tool

if TYPE_CHECKING:
    from meta_ads_mcp.db import AdminRepository


def register_instagram_tools(
    server: MCPServer,
    repo_holder: list[Callable[[], AdminRepository | None]],
    instagram_client: InstagramClient | None = None,
) -> None:
    """Registra as 17 tools de conta, listagem, ranking, publicação, métricas e comentários do Instagram."""

    @server.tool()
    def list_instagram_accounts(
        limit: int = 20, cursor: str | None = None
    ) -> dict[str, Any]:
        """Lista contas profissionais do Instagram conectadas às Páginas das BMs ativas.

        Args:
            limit: Quantidade máxima de contas por página (padrão: 20, máximo: 100).
            cursor: Cursor opaco retornado em `next_cursor` para buscar a próxima página.
        """
        return _execute_logged_tool(
            "list_instagram_accounts",
            {"limit": limit, "cursor": cursor},
            lambda: instagram_service.list_instagram_accounts(
                limit=limit,
                cursor=cursor,
                repo=repo_holder[0](),
                instagram_client=instagram_client,
            ),
        )

    @server.tool()
    def get_instagram_profile(ig_user_id: str) -> dict[str, Any]:
        """Retorna dados do perfil do Instagram (bio, seguidores, seguindo, total de posts).

        Args:
            ig_user_id: ID da conta do Instagram (obtenha via list_instagram_accounts).
        """
        return _execute_logged_tool(
            "get_instagram_profile",
            {"ig_user_id": ig_user_id},
            lambda: instagram_service.get_instagram_profile(
                ig_user_id=ig_user_id,
                repo=repo_holder[0](),
                instagram_client=instagram_client,
            ),
        )

    @server.tool()
    def get_publishing_limit(ig_user_id: str) -> dict[str, Any]:
        """Consulta a cota de publicações usada nas últimas 24h (limite da API: 100/dia).

        Args:
            ig_user_id: ID da conta do Instagram.
        """
        return _execute_logged_tool(
            "get_publishing_limit",
            {"ig_user_id": ig_user_id},
            lambda: instagram_service.get_publishing_limit(
                ig_user_id=ig_user_id,
                repo=repo_holder[0](),
                instagram_client=instagram_client,
            ),
        )

    @server.tool()
    def list_instagram_media(
        ig_user_id: str,
        media_type: str | None = None,
        limit: int = 20,
        cursor: str | None = None,
    ) -> dict[str, Any]:
        """Lista posts, vídeos, carrosséis e Reels publicados com paginação por cursor.

        Args:
            ig_user_id: ID da conta do Instagram.
            media_type: Filtro opcional ('REELS', 'VIDEO', 'IMAGE' ou 'CAROUSEL_ALBUM').
            limit: Quantidade máxima por página (padrão: 20, máximo: 100).
            cursor: Cursor retornado em `next_cursor` para buscar a próxima página.
        """
        return _execute_logged_tool(
            "list_instagram_media",
            {
                "ig_user_id": ig_user_id,
                "media_type": media_type,
                "limit": limit,
                "cursor": cursor,
            },
            lambda: instagram_service.list_instagram_media(
                ig_user_id=ig_user_id,
                media_type=media_type,
                limit=limit,
                cursor=cursor,
                repo=repo_holder[0](),
                instagram_client=instagram_client,
            ),
        )

    @server.tool()
    def list_instagram_stories(
        ig_user_id: str,
        limit: int = 20,
        cursor: str | None = None,
    ) -> dict[str, Any]:
        """Lista Stories ativos nas últimas 24h da conta do Instagram.

        Args:
            ig_user_id: ID da conta do Instagram.
            limit: Quantidade máxima por página (padrão: 20, máximo: 100).
            cursor: Cursor retornado em `next_cursor`.
        """
        return _execute_logged_tool(
            "list_instagram_stories",
            {"ig_user_id": ig_user_id, "limit": limit, "cursor": cursor},
            lambda: instagram_service.list_instagram_stories(
                ig_user_id=ig_user_id,
                limit=limit,
                cursor=cursor,
                repo=repo_holder[0](),
                instagram_client=instagram_client,
            ),
        )

    @server.tool()
    def rank_instagram_media(
        ig_user_id: str,
        sort_by: str = "likes",
        top_n: int = 10,
        media_type: str | None = None,
        scan_limit: int = 50,
        since: int | str | None = None,
        until: int | str | None = None,
    ) -> dict[str, Any]:
        """Ranqueia Top N mídias (ex: Top 10 Reels mais curtidos, Top 20 mais compartilhados ou comentados).

        Args:
            ig_user_id: ID da conta do Instagram.
            sort_by: Critério ('likes', 'comments', 'shares', 'saved', 'reach', 'views').
            top_n: Quantidade de itens no ranking (padrão: 10, máximo: 50).
            media_type: Filtro opcional ('REELS', 'VIDEO', 'IMAGE', 'CAROUSEL_ALBUM').
            scan_limit: Janela de posts analisados (máximo: 100 para likes/comments; 50 para shares/saved/reach/views).
            since: Data/hora inicial opcional (ISO-8601 ou timestamp UNIX).
            until: Data/hora final opcional (ISO-8601 ou timestamp UNIX).
        """
        return _execute_logged_tool(
            "rank_instagram_media",
            {
                "ig_user_id": ig_user_id,
                "sort_by": sort_by,
                "top_n": top_n,
                "media_type": media_type,
                "scan_limit": scan_limit,
            },
            lambda: instagram_service.rank_instagram_media(
                ig_user_id=ig_user_id,
                sort_by=sort_by,
                top_n=top_n,
                media_type=media_type,
                scan_limit=scan_limit,
                since=since,
                until=until,
                repo=repo_holder[0](),
                instagram_client=instagram_client,
            ),
        )

    @server.tool()
    def search_instagram_comments(
        ig_user_id: str,
        query: str,
        media_id: str | None = None,
        scan_posts: int = 20,
        comments_per_post: int = 50,
        case_sensitive: bool = False,
    ) -> dict[str, Any]:
        """Busca posts ou comentários que contenham um termo específico (ex: 'preço', 'link').

        Args:
            ig_user_id: ID da conta do Instagram.
            query: Texto a procurar nos comentários.
            media_id: Opcional — se informado, busca apenas dentro desse post/Reel específico.
            scan_posts: Quantidade de posts recentes a varrer quando media_id não for informado (1..50).
            comments_per_post: Comentários analisados por post (1..100).
            case_sensitive: Diferenciar maiúsculas de minúsculas (padrão: False).
        """
        return _execute_logged_tool(
            "search_instagram_comments",
            {
                "ig_user_id": ig_user_id,
                "query": query,
                "media_id": media_id,
                "scan_posts": scan_posts,
            },
            lambda: instagram_service.search_instagram_comments(
                ig_user_id=ig_user_id,
                query=query,
                media_id=media_id,
                scan_posts=scan_posts,
                comments_per_post=comments_per_post,
                case_sensitive=case_sensitive,
                repo=repo_holder[0](),
                instagram_client=instagram_client,
            ),
        )

    @server.tool()
    def publish_instagram_image(
        ig_user_id: str,
        image_url: str,
        caption: str | None = None,
        alt_text: str | None = None,
    ) -> dict[str, Any]:
        """Publica uma imagem única no feed do Instagram (URL pública http/https).

        Args:
            ig_user_id: ID da conta do Instagram.
            image_url: URL pública da imagem.
            caption: Legenda opcional da postagem.
            alt_text: Texto alternativo de acessibilidade (opcional).
        """
        return _execute_logged_tool(
            "publish_instagram_image",
            {"ig_user_id": ig_user_id, "image_url": image_url},
            lambda: instagram_service.publish_instagram_image(
                ig_user_id=ig_user_id,
                image_url=image_url,
                caption=caption,
                alt_text=alt_text,
                repo=repo_holder[0](),
                instagram_client=instagram_client,
            ),
        )

    @server.tool()
    def publish_instagram_reel(
        ig_user_id: str,
        video_url: str,
        caption: str | None = None,
        share_to_feed: bool = True,
        cover_url: str | None = None,
        thumb_offset: int | None = None,
    ) -> dict[str, Any]:
        """Publica um vídeo como Reel no Instagram (cria container, aguarda processamento e publica).

        Args:
            ig_user_id: ID da conta do Instagram.
            video_url: URL pública do vídeo (.mp4/.mov).
            caption: Legenda opcional do Reel.
            share_to_feed: Exibir também no feed principal (padrão: True).
            cover_url: URL pública opcional da imagem de capa.
            thumb_offset: Posição da thumbnail do vídeo em milissegundos (opcional).
        """
        return _execute_logged_tool(
            "publish_instagram_reel",
            {
                "ig_user_id": ig_user_id,
                "video_url": video_url,
                "share_to_feed": share_to_feed,
            },
            lambda: instagram_service.publish_instagram_reel(
                ig_user_id=ig_user_id,
                video_url=video_url,
                caption=caption,
                share_to_feed=share_to_feed,
                cover_url=cover_url,
                thumb_offset=thumb_offset,
                repo=repo_holder[0](),
                instagram_client=instagram_client,
            ),
        )

    @server.tool()
    def publish_instagram_trial_reel(
        ig_user_id: str,
        video_url: str,
        graduation_strategy: str = "MANUAL",
        caption: str | None = None,
        share_to_feed: bool = False,
        cover_url: str | None = None,
        thumb_offset: int | None = None,
    ) -> dict[str, Any]:
        """Publica um vídeo como Trial Reel (Reel de Teste exclusivo para não seguidores) no Instagram.

        Args:
            ig_user_id: ID da conta profissional do Instagram.
            video_url: URL pública do vídeo (.mp4/.mov).
            graduation_strategy: Estratégia de graduação ('MANUAL' para liberar manualmente no app, ou 'SS_PERFORMANCE' para liberação automática por desempenho).
            caption: Legenda opcional do Trial Reel.
            share_to_feed: Exibir no feed principal após graduação (padrão: False).
            cover_url: URL pública opcional da imagem de capa.
            thumb_offset: Posição da thumbnail do vídeo em milissegundos (opcional).
        """
        return _execute_logged_tool(
            "publish_instagram_trial_reel",
            {
                "ig_user_id": ig_user_id,
                "video_url": video_url,
                "graduation_strategy": graduation_strategy,
                "share_to_feed": share_to_feed,
            },
            lambda: instagram_service.publish_instagram_trial_reel(
                ig_user_id=ig_user_id,
                video_url=video_url,
                graduation_strategy=graduation_strategy,
                caption=caption,
                share_to_feed=share_to_feed,
                cover_url=cover_url,
                thumb_offset=thumb_offset,
                repo=repo_holder[0](),
                instagram_client=instagram_client,
            ),
        )

    @server.tool()
    def publish_instagram_carousel(
        ig_user_id: str,
        items: list[dict[str, Any]],
        caption: str | None = None,
    ) -> dict[str, Any]:
        """Publica um carrossel com 2 a 10 imagens/vídeos no Instagram.

        Args:
            ig_user_id: ID da conta do Instagram.
            items: Lista de 2 a 10 objetos no formato [{"media_type": "IMAGE"|"VIDEO", "url": "https://..."}].
            caption: Legenda única do carrossel (opcional).
        """
        return _execute_logged_tool(
            "publish_instagram_carousel",
            {
                "ig_user_id": ig_user_id,
                "items_count": len(items) if isinstance(items, list) else 0,
            },
            lambda: instagram_service.publish_instagram_carousel(
                ig_user_id=ig_user_id,
                items=items,
                caption=caption,
                repo=repo_holder[0](),
                instagram_client=instagram_client,
            ),
        )

    @server.tool()
    def publish_instagram_story(
        ig_user_id: str,
        media_url: str,
        media_type: str = "IMAGE",
    ) -> dict[str, Any]:
        """Publica um Story (imagem ou vídeo) no Instagram (requer conta Business).

        Args:
            ig_user_id: ID da conta do Instagram Business.
            media_url: URL pública da imagem ou vídeo.
            media_type: Tipo da mídia ('IMAGE' ou 'VIDEO'; padrão: 'IMAGE').
        """
        return _execute_logged_tool(
            "publish_instagram_story",
            {
                "ig_user_id": ig_user_id,
                "media_url": media_url,
                "media_type": media_type,
            },
            lambda: instagram_service.publish_instagram_story(
                ig_user_id=ig_user_id,
                media_url=media_url,
                media_type=media_type,
                repo=repo_holder[0](),
                instagram_client=instagram_client,
            ),
        )

    @server.tool()
    def get_media_insights(
        media_id: str,
        metrics: list[str] | None = None,
    ) -> dict[str, Any]:
        """Retorna métricas detalhadas de um post, Reel ou Story (reach, views, likes, comments, shares, saved).

        Args:
            media_id: ID da mídia no Instagram.
            metrics: Lista opcional de métricas desejadas.
        """
        return _execute_logged_tool(
            "get_media_insights",
            {"media_id": media_id, "metrics": metrics},
            lambda: instagram_service.get_media_insights(
                media_id=media_id,
                metrics=metrics,
                repo=repo_holder[0](),
                instagram_client=instagram_client,
            ),
        )

    @server.tool()
    def get_account_insights(
        ig_user_id: str,
        period: str = "day",
        metrics: list[str] | None = None,
        since: int | str | None = None,
        until: int | str | None = None,
    ) -> dict[str, Any]:
        """Retorna métricas agregadas da conta do Instagram (alcance, views, visitas ao perfil, engajamento).

        Args:
            ig_user_id: ID da conta do Instagram.
            period: Janela ('day', 'week', 'days_28' ou 'lifetime'; padrão: 'day').
            metrics: Lista opcional de métricas.
            since: Data/hora inicial opcional (ISO-8601 ou UNIX).
            until: Data/hora final opcional (ISO-8601 ou UNIX).
        """
        return _execute_logged_tool(
            "get_account_insights",
            {"ig_user_id": ig_user_id, "period": period, "metrics": metrics},
            lambda: instagram_service.get_account_insights(
                ig_user_id=ig_user_id,
                period=period,
                metrics=metrics,
                since=since,
                until=until,
                repo=repo_holder[0](),
                instagram_client=instagram_client,
            ),
        )

    @server.tool()
    def list_media_comments(
        media_id: str,
        limit: int = 20,
        cursor: str | None = None,
    ) -> dict[str, Any]:
        """Lista comentários de um post ou Reel com paginação por cursor.

        Args:
            media_id: ID da mídia no Instagram.
            limit: Quantidade máxima por página (padrão: 20, máximo: 100).
            cursor: Cursor retornado em `next_cursor`.
        """
        return _execute_logged_tool(
            "list_media_comments",
            {"media_id": media_id, "limit": limit, "cursor": cursor},
            lambda: instagram_service.list_media_comments(
                media_id=media_id,
                limit=limit,
                cursor=cursor,
                repo=repo_holder[0](),
                instagram_client=instagram_client,
            ),
        )

    @server.tool()
    def reply_instagram_comment(
        comment_id: str,
        message: str,
    ) -> dict[str, Any]:
        """Responde a um comentário em um post ou Reel do Instagram.

        Args:
            comment_id: ID do comentário.
            message: Texto da resposta (até 2200 caracteres).
        """
        return _execute_logged_tool(
            "reply_instagram_comment",
            {"comment_id": comment_id},
            lambda: instagram_service.reply_instagram_comment(
                comment_id=comment_id,
                message=message,
                repo=repo_holder[0](),
                instagram_client=instagram_client,
            ),
        )

    @server.tool()
    def moderate_instagram_comment(
        comment_id: str,
        action: str,
    ) -> dict[str, Any]:
        """Oculta, exibe ou exclui um comentário no Instagram.

        Args:
            comment_id: ID do comentário.
            action: Ação desejada ('hide', 'unhide' ou 'delete').
        """
        return _execute_logged_tool(
            "moderate_instagram_comment",
            {"comment_id": comment_id, "action": action},
            lambda: instagram_service.moderate_instagram_comment(
                comment_id=comment_id,
                action=action,
                repo=repo_holder[0](),
                instagram_client=instagram_client,
            ),
        )
