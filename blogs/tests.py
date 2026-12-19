import json
import uuid
from unittest.mock import patch

from django.core.paginator import Paginator
from django.test import SimpleTestCase
from django.test import RequestFactory

from blogs.views import (
    GenerateBlogView,
    _get_page_window,
    _update_generation_progress,
    generation_progress,
)


class GenerationProgressTests(SimpleTestCase):
    def test_pagination_window_shows_three_pages_near_current_page(self):
        paginator = Paginator(range(72), 6)

        self.assertEqual(list(_get_page_window(paginator.get_page(1))), [1, 2, 3])
        self.assertEqual(list(_get_page_window(paginator.get_page(6))), [5, 6, 7])
        self.assertEqual(list(_get_page_window(paginator.get_page(12))), [10, 11, 12])

    def setUp(self):
        self.state = {
            "status": "running",
            "stage": "images",
            "percent": 38,
            "message": "Preparing images.",
            "llm_model": "Gemini 2.5 Flash",
            "image_model": "",
            "paragraphs_generated": 7,
            "images_generated": 0,
            "images_total": 4,
            "images_saved": 0,
            "redirect_url": "",
        }

    @patch("blogs.views.GenerationProgress.objects.filter")
    def test_image_progress_tracks_generated_count_and_percentage(self, filter_progress):
        filter_progress.return_value.update.return_value = 1

        _update_generation_progress(
            "progress-id",
            self.state,
            "image_generated",
            {"completed": 2, "total": 4},
        )

        self.assertEqual(self.state["images_generated"], 2)
        self.assertEqual(self.state["percent"], 59)
        self.assertEqual(self.state["message"], "2 of 4 images generated.")

    @patch("blogs.views.GenerationProgress.objects.filter")
    def test_progress_reports_the_selected_text_model(self, filter_progress):
        filter_progress.return_value.update.return_value = 1

        _update_generation_progress(
            "progress-id",
            self.state,
            "llm_provider",
            {"model": "Gemini 3.5 Flash Lite"},
        )

        self.assertEqual(self.state["llm_model"], "Gemini 3.5 Flash Lite")
        self.assertEqual(
            self.state["message"],
            "Gemini 3.5 Flash Lite started your request.",
        )

    @patch("blogs.views.threading.Thread")
    @patch("blogs.views.GenerationProgress.objects.create")
    @patch("blogs.views.GenerationProgress.objects.filter")
    def test_ajax_generation_starts_worker_and_returns_progress_url(
        self,
        _filter_progress,
        create_progress,
        thread,
    ):
        progress_id = uuid.uuid4()
        create_progress.return_value.pk = progress_id
        request = RequestFactory().post(
            "/blogs/generate/",
            {
                "topic": "AI in healthcare",
                "content_brief": "Explain practical use cases.",
                "target_audience": "Beginners",
                "tone": "Professional",
                "length": "Short",
                "keywords": "AI, healthcare",
            },
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
        )

        response = GenerateBlogView.as_view()(request)

        self.assertEqual(response.status_code, 202)
        self.assertEqual(
            json.loads(response.content),
            {
                "progress_url": f"/blogs/generate/progress/{progress_id}/",
            },
        )
        _filter_progress.assert_called_once()
        thread.return_value.start.assert_called_once()

    @patch("blogs.views.GenerationProgress.objects.get")
    def test_progress_endpoint_returns_live_counters(self, get_progress):
        progress = get_progress.return_value
        progress.status = "running"
        progress.stage = "images"
        progress.percent = 59
        progress.message = "2 of 4 images generated."
        progress.llm_model = "gemini-3.5-flash-lite"
        progress.image_model = "Cloudflare Workers AI - FLUX.1 Schnell"
        progress.paragraphs_generated = 8
        progress.images_generated = 2
        progress.images_total = 4
        progress.images_saved = 0
        progress.redirect_url = ""

        response = generation_progress(
            RequestFactory().get("/blogs/generate/progress/"),
            uuid.uuid4(),
        )

        payload = json.loads(response.content)
        self.assertEqual(payload["images_generated"], 2)
        self.assertEqual(payload["images_total"], 4)
        self.assertEqual(payload["percent"], 59)
        self.assertEqual(payload["llm_model"], "gemini-3.5-flash-lite")
