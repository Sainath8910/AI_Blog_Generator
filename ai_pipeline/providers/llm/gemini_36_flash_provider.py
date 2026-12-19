"""
Gemini 3.6 Flash LLM provider.
"""

from google.genai.types import Content
from google.genai.types import GenerateContentConfig
from google.genai.types import Part

from ai_pipeline.config.settings import (
    MAX_OUTPUT_TOKENS,
    TEMPERATURE,
)
from ai_pipeline.providers.base.google_provider import GoogleProvider
from ai_pipeline.providers.base.llm_provider import LLMProvider
from ai_pipeline.utils.logger import logger


class Gemini36FlashProvider(GoogleProvider, LLMProvider):
    MODEL = "gemini-3.6-flash"

    @property
    def name(self) -> str:
        return "Gemini 3.6 Flash"

    def generate(
        self,
        system_prompt: str,
        user_prompt: str,
        temperature: float | None = None,
        max_output_tokens: int | None = None,
    ) -> str:
        response = self.client.models.generate_content(
            model=self.MODEL,
            contents=[
                Content(
                    role="user",
                    parts=[Part.from_text(text=user_prompt)],
                )
            ],
            config=GenerateContentConfig(
                system_instruction=system_prompt,
                temperature=(
                    temperature if temperature is not None else TEMPERATURE
                ),
                max_output_tokens=(
                    max_output_tokens
                    if max_output_tokens is not None
                    else MAX_OUTPUT_TOKENS
                ),
            ),
        )

        logger.info("%s response generated successfully.", self.name)
        return response.text
