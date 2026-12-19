"""
Image generation pipeline.
"""

from ai_pipeline.models.blog import Blog
from ai_pipeline.models.generated_image import GeneratedImage
from ai_pipeline.pipeline.image_generator import ImageGenerator
from ai_pipeline.utils.logger import logger
from collections.abc import Callable


class ImagePipeline:
    """
    Generates all images for a blog.

    Returns GeneratedImage objects.
    """

    def __init__(self):
        self.generator = ImageGenerator()

    def generate(
        self,
        blog: Blog,
        progress_callback: Callable[[str, dict[str, object]], None] | None = None,
    ) -> dict:
        """
        Generate all images.

        Returns a dictionary of GeneratedImage objects.
        """

        images_total = len(blog.chapters) + 2
        images_generated = 0

        if progress_callback:
            progress_callback("images_started", {"total": images_total})

        def generate_image(prompt: str, alt_text: str) -> GeneratedImage:
            nonlocal images_generated
            current_image = images_generated + 1
            if progress_callback:
                progress_callback(
                    "image_started",
                    {"current": current_image, "total": images_total},
                )

            generated = self.generator.generate(
                prompt=prompt,
                alt_text=alt_text,
                provider_callback=(
                    lambda model: progress_callback(
                        "image_provider",
                        {
                            "model": model,
                            "current": current_image,
                            "total": images_total,
                        },
                    )
                    if progress_callback
                    else None
                ),
            )
            images_generated += 1
            if progress_callback:
                progress_callback(
                    "image_generated",
                    {"completed": images_generated, "total": images_total},
                )
            return generated

        logger.info("Generating hero image...")
        images = {
            "hero": generate_image(
                prompt=blog.hero.image.prompt,
                alt_text=blog.hero.image.alt_text,
            ),
            "chapters": [],
            "conclusion": None,
        }

        for chapter in blog.chapters:

            logger.info(
                "Generating image for Chapter %s",
                chapter.id,
            )

            images["chapters"].append(
                generate_image(
                    prompt=chapter.image.prompt,
                    alt_text=chapter.image.alt_text,
                )
            )

        logger.info("Generating conclusion image...")

        images["conclusion"] = generate_image(
            prompt=blog.conclusion.image.prompt,
            alt_text=blog.conclusion.image.alt_text,
        )

        logger.info("Image generation completed.")

        return images