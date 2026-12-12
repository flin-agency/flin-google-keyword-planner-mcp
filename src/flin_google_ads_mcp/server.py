from __future__ import annotations

from typing import Any

from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations

from . import __version__
from .auth import (
    DEFAULT_REDIRECT_URI,
    OAuthFlowError,
    build_authorization_url,
    exchange_authorization_code,
    get_local_authorization_flow_status,
    get_refresh_token_source,
    start_local_authorization_flow,
)
from .config import ConfigurationError, load_settings
from .google_ads import (
    DEFAULT_LANGUAGE_ID,
    format_google_ads_error,
    generate_keyword_historical_metrics,
    generate_keyword_ideas,
    normalize_customer_id,
    resolve_customer_id,
)

mcp = FastMCP(
    name="flin-google-keyword-planner-mcp",
    instructions=(
        "Google Ads Keyword Planner MCP. "
        "OAuth setup helpers, five keyword ideas tools, and historical metrics for existing keywords. "
        "Competition is advertising competition, not organic SEO difficulty. Missing metrics are null. "
        "Defaults are German and Switzerland; explicitly set targeting for other markets."
    ),
)


def _error_payload(exc: Exception) -> dict[str, Any]:
    error = format_google_ads_error(exc)
    if isinstance(exc, OAuthFlowError):
        error.update(code=exc.code, stage=exc.stage)
    return {"ok": False, "error": error}


@mcp.tool(
    annotations=ToolAnnotations(
        readOnlyHint=True,
        destructiveHint=False,
        idempotentHint=True,
        openWorldHint=False,
    )
)
def connection_status() -> dict[str, str]:
    """Report local setup and the running server version, without network or login.

    A local refresh token does not prove valid Google authorization. This tool
    never starts OAuth, refreshes a token, or consumes Google Ads API quota.
    """
    result = {
        "server_version": __version__,
        "configuration_status": "incomplete",
        "auth_status": "unauthenticated",
        "live_access": "not_checked",
        "next_step": "Enter the required Google Ads credentials in the extension settings.",
    }
    try:
        if get_refresh_token_source() is not None:
            result["auth_status"] = "unknown"
    except OSError:
        result["auth_status"] = "unknown"

    try:
        settings = load_settings()
    except ConfigurationError:
        return result
    for value, field_name in (
        (settings.default_customer_id, "Customer ID"),
        (settings.login_customer_id, "Manager account ID"),
    ):
        if value:
            try:
                normalize_customer_id(value)
            except ValueError:
                result["next_step"] = (
                    f"Correct the {field_name} in the extension settings (10 digits)."
                )
                return result
    result["configuration_status"] = "configured"
    if result["auth_status"] == "unauthenticated":
        result["next_step"] = (
            "Run google_ads_start_local_oauth_flow and approve the Google login."
        )
    elif not settings.default_customer_id:
        result["next_step"] = (
            "Set Customer ID or pass customer_id to a keyword tool; live access is not checked."
        )
    else:
        result["next_step"] = (
            "Run a keyword query with explicit language and location to check live access."
        )
    return result


def _run_keyword_ideas_tool(
    *,
    customer_id: str | None,
    login_customer_id: str | None,
    seed_mode: str,
    **kwargs: Any,
) -> dict[str, Any]:
    try:
        settings = load_settings()
        resolved_customer_id = resolve_customer_id(customer_id, settings)

        result = generate_keyword_ideas(
            customer_id=resolved_customer_id,
            seed_mode=seed_mode,
            login_customer_id=login_customer_id,
            **kwargs,
        )

        return {
            "ok": True,
            "customer_id": resolved_customer_id,
            **result,
        }
    except Exception as exc:
        return _error_payload(exc)


@mcp.tool()
def google_ads_authorization_url(
    redirect_uri: str = DEFAULT_REDIRECT_URI,
    state: str | None = None,
) -> dict[str, Any]:
    """Create the Google OAuth consent URL for generating a Google Ads refresh token."""
    try:
        settings = load_settings()
        authorization_url = build_authorization_url(
            client_id=settings.client_id,
            redirect_uri=redirect_uri,
            state=state,
        )
        return {
            "ok": True,
            "authorization_url": authorization_url,
            "redirect_uri": redirect_uri,
            "next_step": (
                "Open authorization_url yourself, choose the Google account, approve access, then copy the code query "
                "parameter from the redirected URL into google_ads_exchange_authorization_code."
            ),
        }
    except Exception as exc:
        return _error_payload(exc)


@mcp.tool()
def google_ads_exchange_authorization_code(
    code: str,
    redirect_uri: str = DEFAULT_REDIRECT_URI,
) -> dict[str, Any]:
    """Exchange and securely persist an OAuth code without exposing tokens in chat."""
    try:
        settings = load_settings()
        exchange_authorization_code(
            code=code,
            client_id=settings.client_id,
            client_secret=settings.client_secret,
            redirect_uri=redirect_uri,
        )
        return {
            "ok": True,
            "token_available": True,
            "token_source": "runtime",
            "persisted": True,
            "next_step": (
                "Authentication is active and securely persisted for future MCP sessions. "
                "You can now run the keyword tools."
            ),
        }
    except Exception as exc:
        return _error_payload(exc)


@mcp.tool()
def google_ads_start_local_oauth_flow(
    redirect_uri: str = DEFAULT_REDIRECT_URI,
) -> dict[str, Any]:
    """Return a Google account-selection URL for the user to open manually; never launch a browser."""
    try:
        settings = load_settings()
        flow = start_local_authorization_flow(
            settings=settings,
            redirect_uri=redirect_uri,
        )
        return {
            "ok": True,
            **flow,
            "next_step": (
                "Open or copy authorization_url into the browser profile you want to use on this computer. "
                "Choose the Google account with Ads access and approve. The MCP does not launch a browser. "
                "After the local success page appears, run google_ads_oauth_status. Do not paste the callback URL or code into chat."
            ),
        }
    except Exception as exc:
        return _error_payload(exc)


@mcp.tool()
def google_ads_oauth_status() -> dict[str, Any]:
    """Return local OAuth callback status and whether a runtime token is available."""
    try:
        return {
            "ok": True,
            **get_local_authorization_flow_status(),
        }
    except Exception as exc:
        return _error_payload(exc)


@mcp.tool(
    annotations=ToolAnnotations(
        readOnlyHint=True, destructiveHint=False, openWorldHint=True
    )
)
def keyword_ideas_from_keywords(
    keywords: list[str],
    customer_id: str | None = None,
    language_id: str = DEFAULT_LANGUAGE_ID,
    location_ids: list[str] | None = None,
    network: str = "GOOGLE_SEARCH_AND_PARTNERS",
    include_adult_keywords: bool = False,
    limit: int = 50,
    page_token: str | None = None,
    keyword_annotation: list[str] | None = None,
    aggregate_metric_types: list[str] | None = None,
    login_customer_id: str | None = None,
    include_average_cpc: bool = False,
) -> dict[str, Any]:
    """Generate keyword ideas using KeywordSeed."""
    return _run_keyword_ideas_tool(
        customer_id=customer_id,
        login_customer_id=login_customer_id,
        seed_mode="keywords",
        keywords=keywords,
        language_id=language_id,
        location_ids=location_ids,
        network=network,
        include_adult_keywords=include_adult_keywords,
        limit=limit,
        page_token=page_token,
        keyword_annotation=keyword_annotation,
        aggregate_metric_types=aggregate_metric_types,
        include_average_cpc=include_average_cpc,
    )


@mcp.tool(
    annotations=ToolAnnotations(
        readOnlyHint=True, destructiveHint=False, openWorldHint=True
    )
)
def keyword_ideas_from_url(
    url: str,
    customer_id: str | None = None,
    language_id: str = DEFAULT_LANGUAGE_ID,
    location_ids: list[str] | None = None,
    network: str = "GOOGLE_SEARCH_AND_PARTNERS",
    include_adult_keywords: bool = False,
    limit: int = 50,
    page_token: str | None = None,
    keyword_annotation: list[str] | None = None,
    aggregate_metric_types: list[str] | None = None,
    login_customer_id: str | None = None,
    include_average_cpc: bool = False,
) -> dict[str, Any]:
    """Generate keyword ideas using UrlSeed."""
    return _run_keyword_ideas_tool(
        customer_id=customer_id,
        login_customer_id=login_customer_id,
        seed_mode="url",
        url=url,
        language_id=language_id,
        location_ids=location_ids,
        network=network,
        include_adult_keywords=include_adult_keywords,
        limit=limit,
        page_token=page_token,
        keyword_annotation=keyword_annotation,
        aggregate_metric_types=aggregate_metric_types,
        include_average_cpc=include_average_cpc,
    )


@mcp.tool(
    annotations=ToolAnnotations(
        readOnlyHint=True, destructiveHint=False, openWorldHint=True
    )
)
def keyword_ideas_from_keyword_and_url(
    keywords: list[str],
    url: str,
    customer_id: str | None = None,
    language_id: str = DEFAULT_LANGUAGE_ID,
    location_ids: list[str] | None = None,
    network: str = "GOOGLE_SEARCH_AND_PARTNERS",
    include_adult_keywords: bool = False,
    limit: int = 50,
    page_token: str | None = None,
    keyword_annotation: list[str] | None = None,
    aggregate_metric_types: list[str] | None = None,
    login_customer_id: str | None = None,
    include_average_cpc: bool = False,
) -> dict[str, Any]:
    """Generate keyword ideas using KeywordAndUrlSeed."""
    return _run_keyword_ideas_tool(
        customer_id=customer_id,
        login_customer_id=login_customer_id,
        seed_mode="keyword_and_url",
        keywords=keywords,
        url=url,
        language_id=language_id,
        location_ids=location_ids,
        network=network,
        include_adult_keywords=include_adult_keywords,
        limit=limit,
        page_token=page_token,
        keyword_annotation=keyword_annotation,
        aggregate_metric_types=aggregate_metric_types,
        include_average_cpc=include_average_cpc,
    )


@mcp.tool(
    annotations=ToolAnnotations(
        readOnlyHint=True, destructiveHint=False, openWorldHint=True
    )
)
def keyword_ideas_from_site(
    site_url: str,
    customer_id: str | None = None,
    language_id: str = DEFAULT_LANGUAGE_ID,
    location_ids: list[str] | None = None,
    network: str = "GOOGLE_SEARCH_AND_PARTNERS",
    include_adult_keywords: bool = False,
    limit: int = 50,
    page_token: str | None = None,
    keyword_annotation: list[str] | None = None,
    aggregate_metric_types: list[str] | None = None,
    login_customer_id: str | None = None,
    include_average_cpc: bool = False,
) -> dict[str, Any]:
    """Generate keyword ideas using SiteSeed."""
    return _run_keyword_ideas_tool(
        customer_id=customer_id,
        login_customer_id=login_customer_id,
        seed_mode="site",
        site_url=site_url,
        language_id=language_id,
        location_ids=location_ids,
        network=network,
        include_adult_keywords=include_adult_keywords,
        limit=limit,
        page_token=page_token,
        keyword_annotation=keyword_annotation,
        aggregate_metric_types=aggregate_metric_types,
        include_average_cpc=include_average_cpc,
    )


@mcp.tool(
    annotations=ToolAnnotations(
        readOnlyHint=True, destructiveHint=False, openWorldHint=True
    )
)
def keyword_ideas_historical(
    keywords: list[str],
    start_year: int,
    start_month: str | int,
    end_year: int,
    end_month: str | int,
    include_average_cpc: bool = False,
    customer_id: str | None = None,
    language_id: str = DEFAULT_LANGUAGE_ID,
    location_ids: list[str] | None = None,
    network: str = "GOOGLE_SEARCH_AND_PARTNERS",
    include_adult_keywords: bool = False,
    limit: int = 50,
    page_token: str | None = None,
    keyword_annotation: list[str] | None = None,
    aggregate_metric_types: list[str] | None = None,
    login_customer_id: str | None = None,
) -> dict[str, Any]:
    """Generate keyword ideas with historical metrics options (year-month range)."""
    return _run_keyword_ideas_tool(
        customer_id=customer_id,
        login_customer_id=login_customer_id,
        seed_mode="keywords",
        keywords=keywords,
        start_year=start_year,
        start_month=start_month,
        end_year=end_year,
        end_month=end_month,
        include_average_cpc=include_average_cpc,
        language_id=language_id,
        location_ids=location_ids,
        network=network,
        include_adult_keywords=include_adult_keywords,
        limit=limit,
        page_token=page_token,
        keyword_annotation=keyword_annotation,
        aggregate_metric_types=aggregate_metric_types,
    )


@mcp.tool(
    annotations=ToolAnnotations(
        readOnlyHint=True, destructiveHint=False, openWorldHint=True
    )
)
def keyword_historical_metrics(
    keywords: list[str],
    customer_id: str | None = None,
    language_id: str = DEFAULT_LANGUAGE_ID,
    location_ids: list[str] | None = None,
    network: str = "GOOGLE_SEARCH_AND_PARTNERS",
    include_adult_keywords: bool = False,
    start_year: int | None = None,
    start_month: str | int | None = None,
    end_year: int | None = None,
    end_month: str | int | None = None,
    include_average_cpc: bool = False,
    login_customer_id: str | None = None,
) -> dict[str, Any]:
    """Get historical volumes and bids for up to 10,000 supplied keywords, without new ideas.

    Google may combine close variants. Omit dates for the default past 12 months;
    otherwise supply all four date fields. Unmatched keywords are not assumed zero.
    Defaults: German, Switzerland, Search and Partners. Use location_ids=[] for all locations.
    """
    try:
        resolved_customer_id = resolve_customer_id(customer_id, load_settings())
        result = generate_keyword_historical_metrics(
            customer_id=resolved_customer_id,
            keywords=keywords,
            language_id=language_id,
            location_ids=location_ids,
            network=network,
            include_adult_keywords=include_adult_keywords,
            start_year=start_year,
            start_month=start_month,
            end_year=end_year,
            end_month=end_month,
            include_average_cpc=include_average_cpc,
            login_customer_id=login_customer_id,
        )
        return {"ok": True, "customer_id": resolved_customer_id, **result}
    except Exception as exc:
        return _error_payload(exc)


def main() -> None:
    try:
        # Validate early if env vars are missing.
        load_settings()
    except ConfigurationError:
        # Keep startup non-fatal so tool calls can report missing vars via MCP.
        pass

    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
