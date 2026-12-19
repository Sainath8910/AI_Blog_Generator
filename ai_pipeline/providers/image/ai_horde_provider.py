"""
AI Horde free community image provider.
"""

import base64
import binascii
import time

import requests

from ai_pipeline.config.settings import AI_HORDE_API_KEY
from ai_pipeline.providers.base.image_provider import ImageProvider
from ai_pipeline.utils.logger import logger


class AIHordeProvider(ImageProvider):
    extension = ".webp"
    mime_type = "image/webp"
    max_retries = 0

    BASE_URL = "https://aihorde.net/api/v2"
    MAX_WAIT_SECONDS = 180
    POLL_INTERVAL_SECONDS = 5

    @property
    def name(self) -> str:
        return "AI Horde - Free Community Queue"

    @staticmethod
    def _raise_for_status(response: requests.Response) -> None:
        try:
            response.raise_for_status()
        except requests.HTTPError as exc:
            detail = response.text.strip()
            if detail:
                raise requests.HTTPError(
                    f"{exc} - AI Horde response: {detail[:500]}",
                    response=response,
                ) from exc
            raise

    def generate(
        self,
        prompt: str,
        width: int = 1024,
        height: int = 1024,
    ) -> bytes:
        if not AI_HORDE_API_KEY:
            raise ValueError(
                "AI_HORDE_API_KEY is required for the free AI Horde fallback."
            )

        headers = {
            "apikey": AI_HORDE_API_KEY,
            "Client-Agent": "AI_Blog_Generator",
        }
        payload = {
            "prompt": prompt,
            "params": {
                "width": width,
                "height": height,
                "steps": 20,
                "n": 1,
            },
            "shared": False,
            "r2": False,
        }

        response = requests.post(
            f"{self.BASE_URL}/generate/async",
            headers=headers,
            json=payload,
            timeout=30,
        )
        self._raise_for_status(response)

        try:
            submission = response.json()
        except ValueError as exc:
            raise ValueError("AI Horde returned an invalid queue response.") from exc

        if not isinstance(submission, dict):
            raise ValueError("AI Horde returned an invalid queue response.")

        request_id = submission.get("id")
        if not isinstance(request_id, str) or not request_id:
            raise ValueError("AI Horde did not return a generation request ID.")

        check_url = f"{self.BASE_URL}/generate/check/{request_id}"
        deadline = time.monotonic() + self.MAX_WAIT_SECONDS

        while True:
            status_response = requests.get(
                check_url,
                headers=headers,
                timeout=30,
            )
            self._raise_for_status(status_response)

            try:
                status = status_response.json()
            except ValueError as exc:
                raise ValueError("AI Horde returned an invalid queue status.") from exc

            if not isinstance(status, dict):
                raise ValueError("AI Horde returned an invalid queue status.")
            if status.get("faulted"):
                raise RuntimeError("AI Horde reported that the generation faulted.")
            if status.get("is_possible") is False:
                raise RuntimeError(
                    "AI Horde has no eligible workers for this image request."
                )
            if status.get("done"):
                break

            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError(
                    f"AI Horde did not finish within {self.MAX_WAIT_SECONDS} seconds."
                )
            time.sleep(min(self.POLL_INTERVAL_SECONDS, remaining))

        result_response = requests.get(
            f"{self.BASE_URL}/generate/status/{request_id}",
            headers=headers,
            timeout=30,
        )
        self._raise_for_status(result_response)

        try:
            result = result_response.json()
        except ValueError as exc:
            raise ValueError("AI Horde returned an invalid image response.") from exc

        generations = result.get("generations") if isinstance(result, dict) else None
        if not isinstance(generations, list) or not generations:
            raise ValueError("AI Horde completed without returning an image.")

        generation = generations[0]
        if not isinstance(generation, dict):
            raise ValueError("AI Horde returned an invalid image result.")
        if generation.get("censored"):
            raise RuntimeError("AI Horde censored the generated image.")

        image_data = generation.get("img")
        if not isinstance(image_data, str) or not image_data:
            raise ValueError("AI Horde returned no image data.")

        try:
            image_bytes = base64.b64decode(image_data, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise ValueError("AI Horde returned invalid base64 image data.") from exc

        logger.info("%s image generated successfully.", self.name)
        return image_bytes
