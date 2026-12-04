"""Fetch and normalize provider model lists without changing local settings."""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable
from typing import TYPE_CHECKING

import httpx

if TYPE_CHECKING:
    from app.services.connections import Connection


_OPENAI_EXCLUDED = (
    "embedding", "tts", "whisper", "transcribe", "dall-e", "gpt-image",
    "moderation", "realtime", "audio",
)

async def _get_page(
    client: httpx.AsyncClient, url: str, headers: dict, params: dict | None = None
) -> dict:
    response = await client.get(url, headers=headers, params=params)
    response.raise_for_status()
    payload = response.json()
    if not isinstance(payload, dict):
        raise ValueError("Expected a catalogue object")
    return payload


async def _get_pages(
    client: httpx.AsyncClient,
    url: str,
    headers: dict,
    items_key: str,
    cursor_param: str,
    next_cursor: Callable[[dict], str | None],
) -> AsyncIterator[list[dict]]:
    params = None
    seen = set()
    while True:
        page = await _get_page(client, url, headers, params)
        yield _page_items(page, items_key)
        cursor = next_cursor(page)
        if cursor is None:
            return
        if not isinstance(cursor, str) or not cursor or cursor in seen:
            raise ValueError("Invalid catalogue pagination cursor")
        seen.add(cursor)
        params = {cursor_param: cursor}


def _page_items(page: dict, key: str) -> list[dict]:
    items = page.get(key)
    if not isinstance(items, list) or not all(isinstance(item, dict) for item in items):
        raise ValueError("Expected a list of catalogue entries")
    return items


async def fetch_models(client: httpx.AsyncClient, provider: str, connection: Connection) -> list[str]:
    if provider == "google":
        pages = _get_pages(
            client, "https://generativelanguage.googleapis.com/v1beta/models",
            {"x-goog-api-key": connection.api_key}, "models", "pageToken",
            lambda page: page.get("nextPageToken") or None,
        )
        ids = [
            entry["name"].removeprefix("models/")
            async for page in pages for entry in page
            if "generateContent" in entry.get("supportedGenerationMethods", [])
        ]
    elif provider == "anthropic":
        pages = _get_pages(
            client, "https://api.anthropic.com/v1/models",
            {"x-api-key": connection.api_key, "anthropic-version": "2023-06-01"}, "data", "after_id",
            lambda page: page["last_id"] if page.get("has_more") else None,
        )
        ids = [entry["id"] async for page in pages for entry in page]
    else:
        urls = {
            "openai": "https://api.openai.com/v1/models",
            "openrouter": "https://openrouter.ai/api/v1/models",
        }
        url = f"{connection.base_url.rstrip('/')}/models" if provider == "cliproxy" else urls[provider]
        headers = {"Authorization": f"Bearer {connection.api_key}"} if connection.api_key else {}
        entries = _page_items(await _get_page(client, url, headers), "data")
        if provider == "openrouter":
            entries = [
                entry for entry in entries
                if all(
                    "text" in (entry.get("architecture") or {}).get(modality, [])
                    for modality in ("input_modalities", "output_modalities")
                )
            ]
        ids = [entry["id"] for entry in entries]
        if provider == "openai":
            ids = [
                model_id for model_id in ids
                if not any(term in model_id.lower() for term in _OPENAI_EXCLUDED)
            ]

    ids = {model_id.strip() for model_id in ids}
    return sorted(model_id for model_id in ids if 0 < len(model_id) <= 100)
