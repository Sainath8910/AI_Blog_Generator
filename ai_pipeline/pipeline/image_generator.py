from collections.abc import Callable

from ai_pipeline.models.generated_image import GeneratedImage

from ai_pipeline.providers.image.image_provider_manager import (
    ImageProviderManager,
)


class ImageGenerator:

    def __init__(self):

        self.provider = ImageProviderManager()

    def generate(
        self,
        prompt: str,
        alt_text: str = "",
        provider_callback: Callable[[str], None] | None = None,
    ) -> GeneratedImage:

        image_bytes, provider_name, extension, mime_type = self.provider.generate(
            prompt,
            provider_callback=provider_callback,
        )

        return GeneratedImage(

            image_bytes=image_bytes,

            prompt=prompt,

            alt_text=alt_text,

            extension=extension,

            mime_type=mime_type,

            provider=provider_name,
        )
