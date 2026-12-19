"""
Image Provider Manager.
"""

import time
from collections.abc import Callable

from requests import HTTPError

from ai_pipeline.config.settings import (
    IMAGE_PRIMARY_PROVIDER,
    IMAGE_BACKUP_PROVIDERS,
    IMAGE_WIDTH,
    IMAGE_HEIGHT,
)
from ai_pipeline.providers.image.cloudflare_flux_schnell_provider import (
    CloudflareFluxSchnellProvider,
)
from ai_pipeline.providers.image.ai_horde_provider import (
    AIHordeProvider,
)
from ai_pipeline.providers.image.pollinations_classic_provider import (
    PollinationsClassicProvider,
)
from ai_pipeline.utils.logger import logger


class ImageProviderManager:

    def __init__(self):

        self.registry = {
            "cloudflare_flux_schnell": CloudflareFluxSchnellProvider(),
            "pollinations_classic": PollinationsClassicProvider(),
            "aihorde": AIHordeProvider(),
        }

        self.providers = [
            IMAGE_PRIMARY_PROVIDER,
            *IMAGE_BACKUP_PROVIDERS,
        ]

        self.max_retries = 2

    def generate(
        self,
        prompt: str,
        width: int = IMAGE_WIDTH,
        height: int = IMAGE_HEIGHT,
        provider_callback: Callable[[str], None] | None = None,
    ) -> tuple[bytes, str, str, str]:

        last_exception = None
        failures = []

        for provider_name in self.providers:

            provider = self.registry[provider_name]

            logger.info(
                "Using image provider: %s",
                provider.name,
            )
            if provider_callback:
                provider_callback(provider.name)

            max_retries = getattr(
                type(provider),
                "max_retries",
                self.max_retries,
            )

            for attempt in range(max_retries + 1):

                try:

                    image_bytes = provider.generate(
                        prompt=prompt,
                        width=width,
                        height=height,
                    )
                    return (
                        image_bytes,
                        provider_name,
                        provider.extension,
                        provider.mime_type,
                    )

                except Exception as e:

                    logger.warning(
                        "%s failed (%s)",
                        provider.name,
                        e,
                    )

                    last_exception = e
                    failures.append(f"{provider.name}: {e}")

                    status_code = getattr(
                        getattr(e, "response", None),
                        "status_code",
                        None,
                    )
                    if (
                        isinstance(e, HTTPError)
                        and status_code is not None
                        and 400 <= status_code < 500
                    ):
                        break

                    if attempt < max_retries:

                        wait = 2 ** attempt

                        logger.info(
                            "Retrying in %s seconds...",
                            wait,
                        )

                        time.sleep(wait)

            logger.info("Switching provider...")

        raise RuntimeError(
            "All image providers failed:\n" + "\n".join(failures)
        ) from last_exception