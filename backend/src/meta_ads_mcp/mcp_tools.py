"""Registro modular das 19 tools MCP (leitura, insights, A/B e criação/gestão)."""

from __future__ import annotations

from collections.abc import Callable
import time
from typing import TYPE_CHECKING, Any

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from meta_ads_mcp import service
from meta_ads_mcp.meta_client import MetaAdsClient
from meta_ads_mcp.meta_write_client import MetaAdsWriteClient

if TYPE_CHECKING:
    from meta_ads_mcp.db import AdminRepository


def _execute_logged_tool(
    tool_name: str,
    params: dict[str, Any],
    fn: Callable[[], dict[str, Any]],
) -> dict[str, Any]:
    """Executa uma tool MCP registrando auditoria em stderr com duração e status."""
    start = time.perf_counter()
    try:
        result = fn()
    except ValueError as exc:
        duration_ms = (time.perf_counter() - start) * 1000
        service.logger.warning(
            "[MCP TOOL] tool=%s params=%s status=ERROR duration_ms=%.2f error=%s",
            tool_name,
            params,
            duration_ms,
            exc,
        )
        raise ToolError(str(exc)) from exc

    duration_ms = (time.perf_counter() - start) * 1000
    service.logger.info(
        "[MCP TOOL] tool=%s params=%s status=OK duration_ms=%.2f",
        tool_name,
        params,
        duration_ms,
    )
    return result


def register_meta_ads_tools(
    server: MCPServer,
    repo_holder: list[Callable[[], AdminRepository | None]],
    meta_client: MetaAdsClient | None = None,
    write_client: MetaAdsWriteClient | None = None,
) -> None:
    """Registra todas as tools de leitura, métricas e escrita do Meta Ads."""

    @server.tool()
    def list_ad_accounts(
        limit: int = 20, cursor: str | None = None
    ) -> dict[str, Any]:
        """Lista contas de anúncio do Meta Ads acessíveis pelas BMs ativas com paginação por cursor.

        Args:
            limit: Quantidade máxima de itens por página (padrão: 20, máximo: 100).
            cursor: Cursor opaco retornado em `next_cursor` para buscar a próxima página.
        """
        return _execute_logged_tool(
            "list_ad_accounts",
            {"limit": limit, "cursor": cursor},
            lambda: service.list_ad_accounts(
                limit=limit,
                cursor=cursor,
                repo=repo_holder[0](),
                meta_client=meta_client,
            ),
        )

    @server.tool()
    def list_pages(
        limit: int = 20, cursor: str | None = None
    ) -> dict[str, Any]:
        """Lista Páginas do Facebook e contas do Instagram vinculadas às BMs ativas com paginação por cursor.

        Args:
            limit: Quantidade máxima de itens por página (padrão: 20, máximo: 100).
            cursor: Cursor opaco retornado em `next_cursor` para buscar a próxima página.
        """
        return _execute_logged_tool(
            "list_pages",
            {"limit": limit, "cursor": cursor},
            lambda: service.list_pages(
                limit=limit,
                cursor=cursor,
                repo=repo_holder[0](),
                meta_client=meta_client,
            ),
        )

    @server.tool()
    def list_ad_videos(
        account_id: str, limit: int = 20, cursor: str | None = None
    ) -> dict[str, Any]:
        """Lista os vídeos já existentes na biblioteca da conta de anúncios com paginação por cursor.

        Args:
            account_id: ID da conta de anúncio (ex: 'act_123456789').
            limit: Quantidade máxima de vídeos por página (padrão: 20, máximo: 100).
            cursor: Cursor retornado em `next_cursor` para buscar a próxima página.
        """
        return _execute_logged_tool(
            "list_ad_videos",
            {"account_id": account_id, "limit": limit, "cursor": cursor},
            lambda: service.list_ad_videos(
                account_id=account_id,
                limit=limit,
                cursor=cursor,
                repo=repo_holder[0](),
                meta_client=meta_client,
            ),
        )

    @server.tool()
    def list_businesses(
        limit: int = 20, cursor: str | None = None
    ) -> dict[str, Any]:
        """Lista os Business Managers (business_id) acessíveis pelas BMs ativas (útil para Experiments A/B).

        Args:
            limit: Quantidade máxima de BMs por página (padrão: 20, máximo: 100).
            cursor: Cursor opaco retornado em `next_cursor` para buscar a próxima página.
        """
        return _execute_logged_tool(
            "list_businesses",
            {"limit": limit, "cursor": cursor},
            lambda: service.list_businesses(
                limit=limit,
                cursor=cursor,
                repo=repo_holder[0](),
                meta_client=meta_client,
            ),
        )

    @server.tool()
    def list_ab_tests(
        business_id: str, limit: int = 20, cursor: str | None = None
    ) -> dict[str, Any]:
        """Lista Experimentos A/B oficiais (Ad Studies) de um Business Manager.

        Requer permissão `business_management` no token da BM.

        Args:
            business_id: ID do Business Manager (obtenha via list_businesses).
            limit: Quantidade máxima de estudos por página (padrão: 20, máximo: 100).
            cursor: Cursor retornado em `next_cursor` para buscar a próxima página.
        """
        return _execute_logged_tool(
            "list_ab_tests",
            {"business_id": business_id, "limit": limit, "cursor": cursor},
            lambda: service.list_ab_tests(
                business_id=business_id,
                limit=limit,
                cursor=cursor,
                repo=repo_holder[0](),
                meta_client=meta_client,
            ),
        )

    @server.tool()
    def search_ad_library(
        search_terms: str | None = None,
        search_page_ids: list[str] | None = None,
        ad_reached_countries: list[str] | None = None,
        ad_type: str = "ALL",
        ad_active_status: str = "ACTIVE",
        media_type: str = "ALL",
        publisher_platforms: list[str] | None = None,
        search_type: str = "KEYWORD_UNORDERED",
        languages: list[str] | None = None,
        ad_delivery_date_min: str | None = None,
        ad_delivery_date_max: str | None = None,
        limit: int = 20,
        cursor: str | None = None,
    ) -> dict[str, Any]:
        """Busca anúncios públicos na Biblioteca de Anúncios da Meta (Ad Library API) para pesquisa de mercado e criativos.

        Retorna textos principais, headlines, descrições, plataformas, data de início, dias ativos (`days_active`) e link de prévia (`ad_snapshot_url`).

        Args:
            search_terms: Palavras-chave ou nome do anunciante (obrigatório se `search_page_ids` não for informado).
            search_page_ids: Lista de até 10 IDs de Páginas do Facebook (opcional).
            ad_reached_countries: Países em código ISO (padrão: ["BR"]).
            ad_type: 'ALL' (padrão) ou 'POLITICAL_AND_ISSUE_ADS'.
            ad_active_status: 'ACTIVE' (padrão), 'INACTIVE' ou 'ALL'.
            media_type: 'ALL' (padrão), 'IMAGE', 'VIDEO', 'MEME' ou 'NONE'.
            publisher_platforms: Lista opcional: 'FACEBOOK', 'INSTAGRAM', 'MESSENGER', 'AUDIENCE_NETWORK', 'THREADS'.
            search_type: 'KEYWORD_UNORDERED' (padrão) ou 'KEYWORD_EXACT_PHRASE'.
            languages: Lista opcional de códigos de idioma (ex: ["pt"]).
            ad_delivery_date_min: Data mínima de veiculação no formato YYYY-MM-DD (opcional).
            ad_delivery_date_max: Data máxima de veiculação no formato YYYY-MM-DD (opcional).
            limit: Quantidade máxima de anúncios por página (padrão: 20, máximo: 100).
            cursor: Cursor retornado em `next_cursor` para buscar a próxima página.
        """
        return _execute_logged_tool(
            "search_ad_library",
            {
                "search_terms": search_terms,
                "search_page_ids": search_page_ids,
                "ad_reached_countries": ad_reached_countries,
                "ad_type": ad_type,
                "ad_active_status": ad_active_status,
                "media_type": media_type,
                "limit": limit,
                "cursor": cursor,
            },
            lambda: service.search_ad_library(
                search_terms=search_terms,
                search_page_ids=search_page_ids,
                ad_reached_countries=ad_reached_countries,
                ad_type=ad_type,
                ad_active_status=ad_active_status,
                media_type=media_type,
                publisher_platforms=publisher_platforms,
                search_type=search_type,
                languages=languages,
                ad_delivery_date_min=ad_delivery_date_min,
                ad_delivery_date_max=ad_delivery_date_max,
                limit=limit,
                cursor=cursor,
                repo=repo_holder[0](),
                meta_client=meta_client,
            ),
        )

    @server.tool()
    def list_campaigns(
        account_id: str,
        status: str | None = None,
        limit: int = 20,
        cursor: str | None = None,
    ) -> dict[str, Any]:
        """Lista as campanhas de uma conta de anúncio com paginação por cursor.

        Args:
            account_id: ID da conta de anúncio (ex: 'act_123456789').
            status: Filtro opcional ('ACTIVE', 'PAUSED' ou 'ARCHIVED').
            limit: Quantidade máxima de itens por página (padrão: 20, máximo: 100).
            cursor: Cursor retornado em `next_cursor` para buscar a próxima página.
        """
        return _execute_logged_tool(
            "list_campaigns",
            {
                "account_id": account_id,
                "status": status,
                "limit": limit,
                "cursor": cursor,
            },
            lambda: service.list_campaigns(
                account_id=account_id,
                status=status,
                limit=limit,
                cursor=cursor,
                repo=repo_holder[0](),
                meta_client=meta_client,
            ),
        )

    @server.tool()
    def list_adsets(
        account_id: str | None = None,
        campaign_id: str | None = None,
        status: str | None = None,
        limit: int = 20,
        cursor: str | None = None,
    ) -> dict[str, Any]:
        """Lista os conjuntos de anúncios (ad sets) de uma conta ou campanha com paginação por cursor.

        Args:
            account_id: ID da conta de anúncio.
            campaign_id: ID da campanha (opcional se account_id for informado).
            status: Filtro opcional ('ACTIVE', 'PAUSED' ou 'ARCHIVED').
            limit: Quantidade máxima de itens por página (padrão: 20, máximo: 100).
            cursor: Cursor retornado em `next_cursor` para buscar a próxima página.
        """
        return _execute_logged_tool(
            "list_adsets",
            {
                "account_id": account_id,
                "campaign_id": campaign_id,
                "status": status,
                "limit": limit,
                "cursor": cursor,
            },
            lambda: service.list_adsets(
                account_id=account_id,
                campaign_id=campaign_id,
                status=status,
                limit=limit,
                cursor=cursor,
                repo=repo_holder[0](),
                meta_client=meta_client,
            ),
        )

    @server.tool()
    def list_ads(
        account_id: str | None = None,
        campaign_id: str | None = None,
        adset_id: str | None = None,
        status: str | None = None,
        limit: int = 20,
        cursor: str | None = None,
    ) -> dict[str, Any]:
        """Lista os anúncios de uma conta, campanha ou conjunto de anúncios com paginação por cursor.

        Args:
            account_id: ID da conta de anúncio.
            campaign_id: ID da campanha (opcional).
            adset_id: ID do conjunto de anúncios (opcional).
            status: Filtro opcional ('ACTIVE', 'PAUSED' ou 'ARCHIVED').
            limit: Quantidade máxima de itens por página (padrão: 20, máximo: 100).
            cursor: Cursor retornado em `next_cursor` para buscar a próxima página.
        """
        return _execute_logged_tool(
            "list_ads",
            {
                "account_id": account_id,
                "campaign_id": campaign_id,
                "adset_id": adset_id,
                "status": status,
                "limit": limit,
                "cursor": cursor,
            },
            lambda: service.list_ads(
                account_id=account_id,
                campaign_id=campaign_id,
                adset_id=adset_id,
                status=status,
                limit=limit,
                cursor=cursor,
                repo=repo_holder[0](),
                meta_client=meta_client,
            ),
        )

    @server.tool()
    def get_campaign_insights(
        campaign_id: str, date_preset: str = "last_7d"
    ) -> dict[str, Any]:
        """Retorna métricas de desempenho de uma campanha (inclui CPC, CPA, CPL, CTR e ROAS).

        Args:
            campaign_id: ID da campanha.
            date_preset: Período ('today', 'yesterday', 'last_7d', 'last_14d', 'last_30d', 'this_month', 'last_month', 'maximum').
        """
        return _execute_logged_tool(
            "get_campaign_insights",
            {"campaign_id": campaign_id, "date_preset": date_preset},
            lambda: service.get_campaign_insights(
                campaign_id=campaign_id,
                date_preset=date_preset,
                repo=repo_holder[0](),
                meta_client=meta_client,
            ),
        )

    @server.tool()
    def get_insights(
        object_id: str,
        level: str = "ad",
        date_preset: str = "last_7d",
        time_increment: str | None = None,
        limit: int = 20,
        cursor: str | None = None,
    ) -> dict[str, Any]:
        """Retorna métricas detalhadas (gasto, impressões, cliques, CTR, CPC, CPM, compras, CPA, leads, CPL e ROAS) com paginação por cursor.

        Args:
            object_id: ID da conta (ex: 'act_123'), campanha, conjunto ou anúncio.
            level: Nível da quebra ('ad', 'adset', 'campaign' ou 'account'; padrão: 'ad').
            date_preset: Período ('today', 'yesterday', 'last_7d', 'last_14d', 'last_30d', 'this_month', 'last_month', 'maximum').
            time_increment: Opcional ('1' para diário, '7' para semanal, 'all_days' para consolidado).
            limit: Quantidade máxima de linhas por página (padrão: 20, máximo: 100).
            cursor: Cursor retornado em `next_cursor` para buscar a próxima página.
        """
        return _execute_logged_tool(
            "get_insights",
            {
                "object_id": object_id,
                "level": level,
                "date_preset": date_preset,
                "time_increment": time_increment,
                "limit": limit,
                "cursor": cursor,
            },
            lambda: service.get_insights(
                object_id=object_id,
                level=level,
                date_preset=date_preset,
                time_increment=time_increment,
                limit=limit,
                cursor=cursor,
                repo=repo_holder[0](),
                meta_client=meta_client,
            ),
        )

    @server.tool()
    def update_status(object_id: str, status: str) -> dict[str, Any]:
        """Ativa, pausa ou arquiva uma campanha, conjunto ou anúncio.

        Args:
            object_id: ID da campanha, conjunto (ad set) ou anúncio.
            status: Novo status ('ACTIVE', 'PAUSED' ou 'ARCHIVED').
        """
        return _execute_logged_tool(
            "update_status",
            {"object_id": object_id, "status": status},
            lambda: service.update_status(
                object_id=object_id,
                status=status,
                repo=repo_holder[0](),
                write_client=write_client,
            ),
        )

    @server.tool()
    def update_budget(
        object_id: str,
        daily_budget_brl: float | None = None,
        lifetime_budget_brl: float | None = None,
    ) -> dict[str, Any]:
        """Atualiza o orçamento diário ou vitalício (em reais BRL) de uma campanha ou conjunto.

        Args:
            object_id: ID da campanha ou conjunto de anúncios.
            daily_budget_brl: Novo orçamento diário em BRL (ex: 150.0).
            lifetime_budget_brl: Novo orçamento vitalício em BRL (informe apenas um dos dois).
        """
        return _execute_logged_tool(
            "update_budget",
            {
                "object_id": object_id,
                "daily_budget_brl": daily_budget_brl,
                "lifetime_budget_brl": lifetime_budget_brl,
            },
            lambda: service.update_budget(
                object_id=object_id,
                daily_budget_brl=daily_budget_brl,
                lifetime_budget_brl=lifetime_budget_brl,
                repo=repo_holder[0](),
                write_client=write_client,
            ),
        )

    @server.tool()
    def create_campaign(
        account_id: str,
        name: str,
        objective: str = "OUTCOME_SALES",
        status: str = "PAUSED",
        daily_budget_brl: float | None = None,
        lifetime_budget_brl: float | None = None,
        bid_strategy: str | None = None,
        special_ad_categories: list[str] | None = None,
    ) -> dict[str, Any]:
        """Cria uma nova campanha no Meta Ads (criada como PAUSED por padrão por segurança).

        Args:
            account_id: ID da conta de anúncio (ex: 'act_123').
            name: Nome da campanha.
            objective: Objetivo ('OUTCOME_SALES', 'OUTCOME_LEADS', 'OUTCOME_TRAFFIC', 'OUTCOME_AWARENESS', 'OUTCOME_ENGAGEMENT', 'OUTCOME_APP_PROMOTION').
            status: Status inicial (padrão: 'PAUSED').
            daily_budget_brl: Orçamento diário CBO em BRL (opcional se o orçamento ficar no conjunto).
            lifetime_budget_brl: Orçamento vitalício CBO em BRL (alternativa ao daily_budget_brl).
            bid_strategy: Estratégia de lance CBO ('LOWEST_COST_WITHOUT_CAP', 'LOWEST_COST_WITH_BID_CAP', 'COST_CAP', 'LOWEST_COST_WITH_MIN_ROAS'). Em campanhas CBO assume 'LOWEST_COST_WITHOUT_CAP' por padrão.
            special_ad_categories: Lista de categorias especiais (vazio por padrão).
        """
        return _execute_logged_tool(
            "create_campaign",
            {
                "account_id": account_id,
                "name": name,
                "objective": objective,
                "status": status,
                "daily_budget_brl": daily_budget_brl,
                "lifetime_budget_brl": lifetime_budget_brl,
                "bid_strategy": bid_strategy,
            },
            lambda: service.create_campaign(
                account_id=account_id,
                name=name,
                objective=objective,
                status=status,
                daily_budget_brl=daily_budget_brl,
                lifetime_budget_brl=lifetime_budget_brl,
                bid_strategy=bid_strategy,
                special_ad_categories=special_ad_categories,
                repo=repo_holder[0](),
                write_client=write_client,
            ),
        )

    @server.tool()
    def create_adset(
        account_id: str,
        campaign_id: str,
        name: str,
        daily_budget_brl: float | None = None,
        lifetime_budget_brl: float | None = None,
        optimization_goal: str = "OFFSITE_CONVERSIONS",
        billing_event: str = "IMPRESSIONS",
        bid_strategy: str | None = None,
        bid_amount_brl: float | None = None,
        countries: list[str] | None = None,
        age_min: int = 18,
        age_max: int = 65,
        genders: list[int] | None = None,
        pixel_id: str | None = None,
        custom_event_type: str | None = None,
        start_time: str | None = None,
        end_time: str | None = None,
        publisher_platforms: list[str] | None = None,
        facebook_positions: list[str] | None = None,
        instagram_positions: list[str] | None = None,
        audience_network_positions: list[str] | None = None,
        messenger_positions: list[str] | None = None,
        device_platforms: list[str] | None = None,
        status: str = "PAUSED",
    ) -> dict[str, Any]:
        """Cria um conjunto de anúncios (ad set) com suporte a CBO, bid_amount e posicionamentos manuais.

        Args:
            account_id: ID da conta de anúncio.
            campaign_id: ID da campanha onde o conjunto será criado.
            name: Nome do conjunto de anúncios.
            daily_budget_brl: Orçamento diário ABO em BRL (omitir quando a campanha for CBO).
            lifetime_budget_brl: Orçamento vitalício ABO em BRL (omitir em campanhas CBO).
            optimization_goal: Meta de otimização (ex: 'OFFSITE_CONVERSIONS', 'LINK_CLICKS', 'LEAD_GENERATION').
            billing_event: Evento de cobrança (padrão: 'IMPRESSIONS').
            bid_strategy: Estratégia de lance opcional ('LOWEST_COST_WITHOUT_CAP', 'LOWEST_COST_WITH_BID_CAP', 'COST_CAP', 'LOWEST_COST_WITH_MIN_ROAS'). Omitir em campanhas CBO sem teto para herdar da campanha.
            bid_amount_brl: Valor máximo de lance/custo em BRL (obrigatório quando bid_strategy for 'COST_CAP' ou 'LOWEST_COST_WITH_BID_CAP').
            countries: Lista de países ISO (padrão: ['BR']).
            age_min: Idade mínima (padrão: 18).
            age_max: Idade máxima (padrão: 65).
            genders: Lista opcional ([1] masculino, [2] feminino).
            pixel_id: ID do Pixel da Meta (opcional, usado para conversões).
            custom_event_type: Evento de conversão do pixel (ex: 'PURCHASE', 'LEAD').
            start_time: Data/hora de início ISO-8601 (opcional).
            end_time: Data/hora de término ISO-8601 (opcional).
            publisher_platforms: Plataformas permitidas (ex: ['facebook', 'instagram'] para excluir 'audience_network' e 'messenger').
            facebook_positions: Posições no Facebook (ex: ['feed', 'story', 'facebook_reels'] para excluir 'marketplace' e 'instream_video').
            instagram_positions: Posições no Instagram (ex: ['stream', 'story', 'reels', 'explore']).
            audience_network_positions: Posições no Audience Network (opcional: ['classic', 'rewarded_video']).
            messenger_positions: Posições no Messenger (opcional: ['messenger_home', 'sponsored_messages', 'story']).
            device_platforms: Dispositivos permitidos (opcional: ['mobile', 'desktop']).
            status: Status inicial (padrão: 'PAUSED').
        """
        return _execute_logged_tool(
            "create_adset",
            {
                "account_id": account_id,
                "campaign_id": campaign_id,
                "name": name,
                "daily_budget_brl": daily_budget_brl,
                "lifetime_budget_brl": lifetime_budget_brl,
                "bid_strategy": bid_strategy,
                "bid_amount_brl": bid_amount_brl,
                "publisher_platforms": publisher_platforms,
                "status": status,
            },
            lambda: service.create_adset(
                account_id=account_id,
                campaign_id=campaign_id,
                name=name,
                daily_budget_brl=daily_budget_brl,
                lifetime_budget_brl=lifetime_budget_brl,
                optimization_goal=optimization_goal,
                billing_event=billing_event,
                bid_strategy=bid_strategy,
                bid_amount_brl=bid_amount_brl,
                countries=countries,
                age_min=age_min,
                age_max=age_max,
                genders=genders,
                pixel_id=pixel_id,
                custom_event_type=custom_event_type,
                start_time=start_time,
                end_time=end_time,
                publisher_platforms=publisher_platforms,
                facebook_positions=facebook_positions,
                instagram_positions=instagram_positions,
                audience_network_positions=audience_network_positions,
                messenger_positions=messenger_positions,
                device_platforms=device_platforms,
                status=status,
                repo=repo_holder[0](),
                write_client=write_client,
            ),
        )

    @server.tool()
    def upload_ad_image(
        account_id: str,
        image_url: str | None = None,
        image_base64: str | None = None,
        filename: str = "creative.jpg",
    ) -> dict[str, Any]:
        """Envia uma imagem para a biblioteca da conta de anúncios e retorna o image_hash.

        Args:
            account_id: ID da conta de anúncio.
            image_url: URL pública (http/https) da imagem a ser enviada.
            image_base64: Conteúdo da imagem em base64 (alternativa à image_url).
            filename: Nome do arquivo (padrão: 'creative.jpg').
        """
        return _execute_logged_tool(
            "upload_ad_image",
            {"account_id": account_id, "image_url": image_url, "filename": filename},
            lambda: service.upload_ad_image(
                account_id=account_id,
                image_url=image_url,
                image_base64=image_base64,
                filename=filename,
                repo=repo_holder[0](),
                write_client=write_client,
            ),
        )

    @server.tool()
    def upload_ad_video(
        account_id: str,
        video_url: str,
        title: str | None = None,
        description: str | None = None,
    ) -> dict[str, Any]:
        """Envia um vídeo via URL pública (http/https) para a biblioteca da conta e retorna o video_id.

        Args:
            account_id: ID da conta de anúncio.
            video_url: URL pública direta (http/https) do arquivo de vídeo (.mp4/.mov).
            title: Título opcional do vídeo na biblioteca.
            description: Descrição opcional do vídeo.
        """
        return _execute_logged_tool(
            "upload_ad_video",
            {"account_id": account_id, "video_url": video_url, "title": title},
            lambda: service.upload_ad_video(
                account_id=account_id,
                video_url=video_url,
                title=title,
                description=description,
                repo=repo_holder[0](),
                write_client=write_client,
            ),
        )

    @server.tool()
    def create_ad_creative(
        account_id: str,
        name: str,
        page_id: str,
        message: str,
        link_url: str,
        headline: str | None = None,
        description: str | None = None,
        call_to_action: str = "LEARN_MORE",
        image_hash: str | None = None,
        image_url: str | None = None,
        video_id: str | None = None,
        instagram_actor_id: str | None = None,
    ) -> dict[str, Any]:
        """Cria um criativo de anúncio de imagem ou vídeo com texto, link, CTA e thumbnail.

        Args:
            account_id: ID da conta de anúncio.
            name: Nome interno do criativo.
            page_id: ID da Página do Facebook vinculada (consulte via list_pages).
            message: Texto principal (copy) do anúncio.
            link_url: URL de destino do clique (http/https).
            headline: Título curto do anúncio (opcional).
            description: Descrição adicional (opcional).
            call_to_action: Botão CTA (ex: 'LEARN_MORE', 'SHOP_NOW', 'SIGN_UP', 'WHATSAPP_MESSAGE').
            image_hash: Hash da imagem (ou thumbnail obrigatória quando usar video_id).
            image_url: URL pública da imagem (ou thumbnail quando usar video_id e não informar image_hash).
            video_id: ID do vídeo (obtido via upload_ad_video ou list_ad_videos). Exige thumbnail via image_hash ou image_url.
            instagram_actor_id: ID da conta do Instagram vinculada (opcional).
        """
        return _execute_logged_tool(
            "create_ad_creative",
            {
                "account_id": account_id,
                "name": name,
                "page_id": page_id,
                "call_to_action": call_to_action,
                "video_id": video_id,
            },
            lambda: service.create_ad_creative(
                account_id=account_id,
                name=name,
                page_id=page_id,
                message=message,
                link_url=link_url,
                headline=headline,
                description=description,
                call_to_action=call_to_action,
                image_hash=image_hash,
                image_url=image_url,
                video_id=video_id,
                instagram_actor_id=instagram_actor_id,
                repo=repo_holder[0](),
                write_client=write_client,
            ),
        )

    @server.tool()
    def create_ad(
        account_id: str,
        adset_id: str,
        creative_id: str,
        name: str,
        status: str = "PAUSED",
    ) -> dict[str, Any]:
        """Cria o anúncio final vinculando um conjunto de anúncios a um criativo (padrão PAUSED).

        Args:
            account_id: ID da conta de anúncio.
            adset_id: ID do conjunto de anúncios.
            creative_id: ID do criativo criado via create_ad_creative.
            name: Nome do anúncio.
            status: Status inicial (padrão: 'PAUSED').
        """
        return _execute_logged_tool(
            "create_ad",
            {
                "account_id": account_id,
                "adset_id": adset_id,
                "creative_id": creative_id,
                "name": name,
                "status": status,
            },
            lambda: service.create_ad(
                account_id=account_id,
                adset_id=adset_id,
                creative_id=creative_id,
                name=name,
                status=status,
                repo=repo_holder[0](),
                write_client=write_client,
            ),
        )

    @server.tool()
    def create_ab_test(
        business_id: str,
        name: str,
        start_time: int | str,
        end_time: int | str,
        cells: list[dict[str, Any]],
        study_type: str = "SPLIT_TEST",
        description: str | None = None,
    ) -> dict[str, Any]:
        """Cria um Experimento A/B oficial na Meta (Ad Study) com divisão aleatória de público.

        Requer permissão `business_management` no token da BM além de `ads_management`.

        Args:
            business_id: ID do Business Manager (consulte via list_businesses).
            name: Nome do experimento A/B.
            start_time: Início do teste (timestamp UNIX em segundos ou ISO-8601, ex: '2026-12-01T00:00:00Z').
            end_time: Término do teste (timestamp UNIX ou ISO-8601, posterior a start_time).
            cells: Lista com 2+ células mutuamente exclusivas, ex: [{"name": "Grupo A", "treatment_percentage": 50, "campaigns": ["111"]}, {"name": "Grupo B", "treatment_percentage": 50, "campaigns": ["222"]}]. Todas devem usar 'campaigns', 'adsets' ou 'ads'.
            study_type: Tipo do estudo ('SPLIT_TEST' ou 'SPLIT_TEST_V2'; padrão: 'SPLIT_TEST').
            description: Descrição opcional do experimento.
        """
        return _execute_logged_tool(
            "create_ab_test",
            {
                "business_id": business_id,
                "name": name,
                "study_type": study_type,
                "start_time": start_time,
                "end_time": end_time,
                "cells_count": len(cells) if isinstance(cells, list) else 0,
            },
            lambda: service.create_ab_test(
                business_id=business_id,
                name=name,
                start_time=start_time,
                end_time=end_time,
                cells=cells,
                study_type=study_type,
                description=description,
                repo=repo_holder[0](),
                write_client=write_client,
            ),
        )
