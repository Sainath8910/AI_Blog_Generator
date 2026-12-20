import json
import uuid
from types import SimpleNamespace
from unittest.mock import Mock, patch

from django.core.paginator import Paginator
from django.test import Client
from django.test import SimpleTestCase
from django.test import RequestFactory
from django.test import TestCase
from django.urls import reverse
from blogs.models import Blog, BlogChapter, GenerationProgress, Notification

from blogs.views import (
    GENERATION_FAILURE_MESSAGE,
    GenerateBlogView,
    _create_generation_notification,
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

    @patch("blogs.views.GenerationProgress.objects.filter")
    def test_generation_failure_hides_provider_error_details(self, filter_progress):
        filter_progress.return_value.update.return_value = 1

        _update_generation_progress(
            "progress-id",
            self.state,
            "failed",
            {"error": RuntimeError("private provider response")},
        )

        self.assertEqual(self.state["message"], GENERATION_FAILURE_MESSAGE)
        self.assertNotIn("private provider response", self.state["message"])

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
        request.session = Mock()
        request.session.session_key = "generation-session"

        response = GenerateBlogView.as_view()(request)

        self.assertEqual(response.status_code, 202)
        self.assertEqual(
            json.loads(response.content),
            {"progress_url": f"/blogs/generate/progress/{progress_id}/"},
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

        request = RequestFactory().get("/blogs/generate/progress/")
        request.session = SimpleNamespace(session_key="generation-session")
        generation_id = uuid.uuid4()
        response = generation_progress(request, generation_id)

        payload = json.loads(response.content)
        get_progress.assert_called_once_with(
            pk=generation_id,
            session_key="generation-session",
        )
        self.assertEqual(payload["images_generated"], 2)
        self.assertEqual(payload["images_total"], 4)
        self.assertEqual(payload["percent"], 59)
        self.assertEqual(payload["llm_model"], "gemini-3.5-flash-lite")


class NotificationSessionTests(TestCase):
    def test_notifications_are_isolated_to_the_browser_session(self):
        response = self.client.get(reverse("blogs:notifications"))
        self.assertEqual(response.status_code, 200)
        session_key = self.client.session.session_key
        own_notification = Notification.objects.create(
            session_key=session_key,
            notification_type="generation_success",
            title="Your blog is ready",
            message="A blog is ready to read.",
            url="/blogs/1/",
        )
        other_client = Client()

        own_response = self.client.get(reverse("blogs:notifications"))
        other_response = other_client.get(reverse("blogs:notifications"))

        self.assertEqual(own_response.json()["unread_count"], 1)
        self.assertEqual(
            [item["id"] for item in own_response.json()["notifications"]],
            [str(own_notification.pk)],
        )
        self.assertEqual(other_response.json()["unread_count"], 0)
        self.assertEqual(other_response.json()["notifications"], [])

    def test_notification_actions_mark_read_within_the_same_session(self):
        self.client.get(reverse("blogs:notifications"))
        notification = Notification.objects.create(
            session_key=self.client.session.session_key,
            notification_type="generation_failure",
            title="Blog generation failed",
            message="Please try again.",
            url="/blogs/generate/",
        )
        other_client = Client()
        other_client.get(reverse("blogs:notifications"))
        foreign_response = other_client.post(
            reverse("blogs:notification_actions"),
            data=json.dumps({"id": str(notification.pk)}),
            content_type="application/json",
        )

        self.assertEqual(foreign_response.status_code, 404)
        notification.refresh_from_db()
        self.assertIsNone(notification.read_at)
        response = self.client.post(
            reverse("blogs:notification_actions"),
            data=json.dumps({"id": str(notification.pk)}),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 200)
        notification.refresh_from_db()
        self.assertIsNotNone(notification.read_at)

    def test_generation_notifications_are_saved_to_the_generating_session(self):
        blog = Blog.objects.create(
            topic="Completed topic",
            title="Completed blog",
            slug="completed-blog-notification",
            description="Completed content",
            category="Test",
            hero={},
            conclusion={},
        )

        _create_generation_notification("generation-session", blog=blog)
        _create_generation_notification("failed-session")

        success = Notification.objects.get(
            session_key="generation-session",
            notification_type="generation_success",
        )
        failure = Notification.objects.get(
            session_key="failed-session",
            notification_type="generation_failure",
        )
        self.assertEqual(success.url, reverse("blogs:detail", args=[blog.pk]))
        self.assertEqual(failure.message, GENERATION_FAILURE_MESSAGE)

    def test_generation_progress_is_scoped_to_the_browser_session(self):
        self.client.get(reverse("blogs:notifications"))
        progress = GenerationProgress.objects.create(
            session_key=self.client.session.session_key,
        )
        progress_url = reverse(
            "blogs:generation_progress",
            args=[progress.pk],
        )
        other_client = Client()

        self.assertEqual(self.client.get(progress_url).status_code, 200)
        self.assertEqual(other_client.get(progress_url).status_code, 404)


class BlogRichContentEditTests(TestCase):
    def setUp(self):
        self.blog = Blog.objects.create(
            topic="Original topic",
            title="Editable blog",
            slug="editable-blog",
            description="Original description",
            category="Technology",
            hero={"subtitle": "Original subtitle", "image": {}},
            conclusion={"paragraphs": [], "image": {}},
        )
        self.chapter = BlogChapter.objects.create(
            blog=self.blog,
            order=1,
            purpose="Original purpose",
            title="Original chapter",
            paragraphs=["Original paragraph"],
            bullet_points=[],
        )

    def test_edit_page_includes_all_content_block_editors(self):
        response = self.client.get(
            reverse("blogs:edit", args=[self.blog.pk])
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Code Examples")
        self.assertContains(response, "Tables")
        self.assertContains(response, "Key Takeaways")
        self.assertContains(response, "Conclusion")
        self.assertNotContains(response, "(JSON)")
        rendered_edit_page = response.content.decode()
        self.assertGreater(
            rendered_edit_page.index('id="conclusionEditor"'),
            rendered_edit_page.index("Original paragraph"),
        )
        self.assertContains(response, "Conclusion image description")

    def test_update_endpoint_persists_rich_blog_and_chapter_content(self):
        code_examples = [
            {
                "title": "Sample",
                "language": "python",
                "code": "print('hello')",
                "explanation": "Print a greeting.",
            }
        ]
        tables = [
            {
                "title": "Comparison",
                "headers": ["Option", "Value"],
                "rows": [["A", "1"]],
            }
        ]
        payload = {
            "title": "Updated title",
            "description": "Updated description",
            "category": "Engineering",
            "language": "English",
            "tone": "Friendly",
            "target_audience": "Developers",
            "status": "draft",
            "topic": "Updated topic",
            "blog_type": "Tutorial",
            "length": "Long",
            "keywords": ["testing", "editing"],
            "tags": ["guide"],
            "hero": {
                "title": "Updated title",
                "subtitle": "A useful guide",
                "summary": "A short summary",
                "image": {"path": "/media/hero.png", "alt_text": "Hero"},
            },
            "key_takeaways": [{"title": "One", "description": "First takeaway"}],
            "faq": [{"question": "Why?", "answer": "Because."}],
            "resources": [{"title": "Docs", "url": "https://example.test"}],
            "call_to_action": {"title": "Learn more", "button_text": "Start"},
            "conclusion": {"paragraphs": ["Final thought"], "image": {}},
            "chapters": [
                {
                    "id": self.chapter.pk,
                    "title": "Updated chapter",
                    "purpose": "Explain the feature",
                    "paragraphs": ["Updated paragraph"],
                    "bullet_points": ["Updated point"],
                    "numbered_steps": [{"title": "Step 1", "description": "Do it."}],
                    "tips": ["A useful tip"],
                    "warnings": ["Be careful"],
                    "notes": ["Remember this"],
                    "examples": [{"title": "Example", "description": "Details"}],
                    "quotes": [{"text": "A quote", "author": "Author"}],
                    "code_examples": code_examples,
                    "tables": tables,
                }
            ],
        }

        response = self.client.post(
            reverse("blogs:update", args=[self.blog.pk]),
            data=json.dumps(payload),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 200)
        self.blog.refresh_from_db()
        self.chapter.refresh_from_db()
        self.assertEqual(self.blog.key_takeaways, payload["key_takeaways"])
        self.assertEqual(self.blog.faq, payload["faq"])
        self.assertEqual(self.blog.resources, payload["resources"])
        self.assertEqual(self.blog.call_to_action, payload["call_to_action"])
        self.assertEqual(self.blog.conclusion, payload["conclusion"])
        self.assertEqual(self.blog.keywords, payload["keywords"])
        self.assertEqual(self.chapter.numbered_steps, payload["chapters"][0]["numbered_steps"])
        self.assertEqual(self.chapter.code_examples, code_examples)
        self.assertEqual(self.chapter.tables, tables)
        self.assertEqual(self.chapter.tips, payload["chapters"][0]["tips"])
        self.assertEqual(self.chapter.examples, payload["chapters"][0]["examples"])

        detail_response = self.client.get(
            reverse("blogs:detail", args=[self.blog.pk])
        )
        self.assertEqual(detail_response.status_code, 200)
        self.assertContains(detail_response, "Example")
        self.assertContains(detail_response, "A quote")
        self.assertContains(detail_response, "Sample")
        self.assertContains(detail_response, "Print a greeting.")
        self.assertContains(detail_response, "Comparison")
        rendered_detail = detail_response.content.decode()
        self.assertLess(
            rendered_detail.index("Learn more"),
            rendered_detail.index('id="conclusion"'),
        )

    def test_conclusion_renders_without_call_to_action(self):
        self.blog.call_to_action = None
        self.blog.conclusion = {
            "paragraphs": ["A standalone final thought."],
            "image": {},
        }
        self.blog.save(update_fields=["call_to_action", "conclusion"])

        response = self.client.get(
            reverse("blogs:detail", args=[self.blog.pk])
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "A standalone final thought.")
        self.assertContains(response, 'id="conclusion"')
