"""
Instagram Graph API client.
All outbound calls to Meta's Graph API live here.
"""

import asyncio
import logging
import os
from typing import Optional

import httpx
from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger(__name__)

GRAPH_BASE = "https://graph.facebook.com/v19.0"
MAX_RETRIES = 3
RETRY_BACKOFF_BASE = 2  # seconds


def _get_token() -> str:
    token = os.getenv("INSTAGRAM_ACCESS_TOKEN", "")
    if not token:
        raise ValueError("INSTAGRAM_ACCESS_TOKEN is not set in environment.")
    return token


async def _request(
    method: str,
    url: str,
    retries: int = MAX_RETRIES,
    **kwargs,
) -> dict:
    """Generic async HTTP request with exponential backoff on rate-limit errors."""
    async with httpx.AsyncClient(timeout=30) as client:
        for attempt in range(retries):
            try:
                resp = await client.request(method, url, **kwargs)
                data = resp.json()
                logger.debug("Graph API %s %s → %s %s", method, url, resp.status_code, data)

                # Rate limit hit — back off and retry
                if resp.status_code == 429 or (
                    isinstance(data.get("error"), dict)
                    and data["error"].get("code") in (4, 17, 32, 613)
                ):
                    wait = RETRY_BACKOFF_BASE ** (attempt + 1)
                    logger.warning("Rate limited. Retrying in %ss (attempt %d/%d)", wait, attempt + 1, retries)
                    await asyncio.sleep(wait)
                    continue

                if resp.status_code >= 400:
                    logger.error("Graph API error: %s", data)

                return data

            except httpx.RequestError as exc:
                logger.error("HTTP request failed (attempt %d): %s", attempt + 1, exc)
                if attempt < retries - 1:
                    await asyncio.sleep(RETRY_BACKOFF_BASE ** attempt)

    return {"error": {"message": "Max retries exceeded"}}


async def reply_to_comment(comment_id: str, message: str) -> dict:
    """Post a public reply to an Instagram comment."""
    token = _get_token()
    url = f"{GRAPH_BASE}/{comment_id}/replies"
    result = await _request("POST", url, params={"access_token": token, "message": message})
    if "error" in result:
        logger.error("reply_to_comment failed for %s: %s", comment_id, result["error"])
    else:
        logger.info("Replied to comment %s", comment_id)
    return result


async def send_dm(instagram_user_id: str, message: str) -> dict:
    """
    Send a private DM to an Instagram user.

    NOTE: The recipient must have previously messaged the business account,
    OR the business must have the 'instagram_manage_messages' permission
    approved via Meta's App Review. See README for details.
    """
    token = _get_token()
    ig_account_id = os.getenv("INSTAGRAM_BUSINESS_ACCOUNT_ID", "")
    if not ig_account_id:
        raise ValueError("INSTAGRAM_BUSINESS_ACCOUNT_ID is not set.")

    url = f"{GRAPH_BASE}/{ig_account_id}/messages"
    payload = {
        "recipient": {"id": instagram_user_id},
        "message": {"text": message},
    }
    result = await _request(
        "POST",
        url,
        params={"access_token": token},
        json=payload,
    )
    if "error" in result:
        logger.error("send_dm failed for user %s: %s", instagram_user_id, result["error"])
    else:
        logger.info("DM sent to user %s", instagram_user_id)
    return result


async def get_post_details(post_id: str) -> Optional[dict]:
    """
    Fetch basic details about an Instagram media post.
    Returns dict with 'caption' and 'thumbnail_url', or None on failure.
    """
    token = _get_token()
    url = f"{GRAPH_BASE}/{post_id}"
    result = await _request(
        "GET",
        url,
        params={
            "fields": "id,caption,media_type,media_url,thumbnail_url,timestamp",
            "access_token": token,
        },
    )
    if "error" in result:
        logger.error("get_post_details failed for %s: %s", post_id, result.get("error"))
        return None

    thumbnail = result.get("thumbnail_url") or result.get("media_url")
    caption = result.get("caption", "")
    return {
        "post_id": post_id,
        "caption": caption[:300] if caption else "",
        "thumbnail_url": thumbnail or "",
        "media_type": result.get("media_type", ""),
        "timestamp": result.get("timestamp", ""),
    }


async def get_token_info(token: Optional[str] = None) -> dict:
    """Debug endpoint — returns token expiry / scopes info."""
    t = token or _get_token()
    url = f"{GRAPH_BASE}/debug_token"
    app_secret = os.getenv("FACEBOOK_APP_SECRET", "")
    page_id = os.getenv("FACEBOOK_PAGE_ID", "")
    result = await _request(
        "GET",
        url,
        params={
            "input_token": t,
            "access_token": f"{page_id}|{app_secret}",
        },
    )
    return result.get("data", result)
