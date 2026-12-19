"""
Pollinations' free, unauthenticated Classic image endpoint.
"""

import threading
import time
from urllib.parse import quote

import requests

from ai_pipeline.config.settings import IMAGE_TIMEOUT
from ai_pipeline.providers.base.image_provider import ImageProvider


class PollinationsClassicProvider(ImageProvider):
    RATE_LIMIT_SECONDS = 45
    BASE_URL = "https://image.pollinations.ai/prompt/"
    max_retries = 0
    _rate_limit_lock = threading.Lock()
    _last_request_at: float | None = None

    @property
    def name(self) -> str:
        return "Pollinations Classic - Sana (Free)"

    @staticmethod
    def _raise_for_status(response: requests.Response) -> None:
        try:
            response.raise_for_status()
        except requests.HTTPError as exc:
            detail = response.text.strip()
            if detail:
                raise requests.HTTPError(
                    f"{exc} - Pollinations response: {detail[:500]}",
                    response=response,
                ) from exc
            raise

    def _wait_for_rate_limit(self) -> None:
        with self._rate_limit_lock:
            now = time.monotonic()
            if self._last_request_at is not None:
                wait = self.RATE_LIMIT_SECONDS - (
                    now - self._last_request_at
                )
                if wait > 0:
                    time.sleep(wait)
            type(self)._last_request_at = time.monotonic()

    def generate(
        self,
        prompt: str,
        width: int = 1024,
        height: int = 1024,
    ) -> bytes:
        if width <= 0 or height <= 0:
            raise ValueError("Image width and height must be positive.")
        if width > 768 or height > 768:
            raise ValueError(
                "Pollinations Classic supports dimensions up to 768 pixels."
            )

        self._wait_for_rate_limit()
        response = requests.get(
            f"{self.BASE_URL}{quote(prompt, safe='')}",
            params={"width": width, "height": height},
            timeout=IMAGE_TIMEOUT,
        )
        self._raise_for_status(response)

        media_type = response.headers.get(
            "Content-Type",
            "",
        ).split(";", 1)[0].strip().lower()
        image_formats = {
            "image/jpeg": (".jpg", "image/jpeg"),
            "image/png": (".png", "image/png"),
            "image/webp": (".webp", "image/webp"),
        }
        image_format = image_formats.get(media_type)
        if image_format is None:
            raise ValueError(
                "Pollinations returned a non-image response "
                f"({media_type or 'unknown content type'})."
            )
        if not response.content:
            raise ValueError("Pollinations returned an empty image.")

        self.extension, self.mime_type = image_format
        return response.content
