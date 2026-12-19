from ai_pipeline.pipeline.image_pipeline import ImagePipeline
from blogs.services.storage_service import StorageService


class ImageService:

    def __init__(self):

        self.pipeline = ImagePipeline()

        self.storage = StorageService()

    def generate_images(

        self,

        blog,


        generation_uuid,
        progress_callback=None,

    ):

        """
        Generate all images, upload them to Supabase,
        then update the blog with public URLs.
        """

        generated_images = self.pipeline.generate(
            blog,
            progress_callback=progress_callback,
        )
        total_images = len(blog.chapters) + 2
        images_saved = 0

        if progress_callback:
            progress_callback("images_saving", {"total": total_images})

        def image_saved():
            nonlocal images_saved
            images_saved += 1
            if progress_callback:
                progress_callback(
                    "image_saved",
                    {"saved": images_saved, "total": total_images},
                )

        # ------------------------------------------
        # Hero
        # ------------------------------------------

        stored = self.storage.upload_image(

            image=generated_images["hero"],

            

            generation_uuid=str(generation_uuid),

            image_name="hero",

        )

        blog.hero.image.path = stored.public_url
        image_saved()

        # ------------------------------------------
        # Chapters
        # ------------------------------------------

        for index, chapter in enumerate(blog.chapters):

            stored = self.storage.upload_image(

                image=generated_images["chapters"][index],

                

                generation_uuid=str(generation_uuid),

                image_name=f"chapter_{chapter.id}",

            )

            chapter.image.path = stored.public_url
            image_saved()

        # ------------------------------------------
        # Conclusion
        # ------------------------------------------

        stored = self.storage.upload_image(

            image=generated_images["conclusion"],

            

            generation_uuid=str(generation_uuid),

            image_name="conclusion",

        )

        blog.conclusion.image.path = stored.public_url
        image_saved()

        return blog