"""
Cloudflare Workers AI FLUX.1 Schnell image provider.
"""

import base64
import binascii

import requests

from ai_pipeline.config.settings import (
    CLOUDFLARE_ACCOUNT_ID,
    CLOUDFLARE_API_TOKEN,
    IMAGE_TIMEOUT,
)
from ai_pipeline.providers.base.image_provider import ImageProvider


class CloudflareFluxSchnellProvider(ImageProvider):
    extension = ".jpg"
    mime_type = "image/jpeg"
    max_retries = 0
    MODEL = "@cf/black-forest-labs/flux-1-schnell"

    @property
    def name(self) -> str:
        return "Cloudflare Workers AI - FLUX.1 Schnell"

    @staticmethod
    def _raise_for_status(response: requests.Response) -> None:
        try:
            response.raise_for_status()
        except requests.HTTPError as exc:
            detail = response.text.strip()
            if detail:
                raise requests.HTTPError(
                    f"{exc} - Cloudflare response: {detail[:500]}",
                    response=response,
                ) from exc
            raise

    def generate(
        self,
        prompt: str,
        width: int = 1024,
        height: int = 1024,
    ) -> bytes:
        if not CLOUDFLARE_ACCOUNT_ID or not CLOUDFLARE_API_TOKEN:
            raise ValueError(
                "CLOUDFLARE_ACCOUNT_ID and CLOUDFLARE_API_TOKEN are required "
                "for the Cloudflare Workers AI provider."
            )

        url = (
            "https://api.cloudflare.com/client/v4/accounts/"
            f"{CLOUDFLARE_ACCOUNT_ID}/ai/run/{self.MODEL}"
        )
        response = requests.post(
            url,
            headers={
                "Authorization": f"Bearer {CLOUDFLARE_API_TOKEN}",
                "Content-Type": "application/json",
            },
            json={"prompt": prompt, "steps": 4},
            timeout=IMAGE_TIMEOUT,
        )
        self._raise_for_status(response)

        try:
            body = response.json()
        except ValueError as exc:
            raise ValueError(
                "Cloudflare returned an invalid image response."
            ) from exc

        result = body.get("result", body) if isinstance(body, dict) else None
        image_data = result.get("image") if isinstance(result, dict) else None
        if not isinstance(image_data, str) or not image_data:
            raise ValueError("Cloudflare returned no generated image data.")

        try:
            return base64.b64decode(image_data, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise ValueError(
                "Cloudflare returned invalid base64 image data."
            ) from exc
