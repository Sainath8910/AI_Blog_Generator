import base64
from unittest.mock import Mock, patch

import requests
from django.test import SimpleTestCase

from ai_pipeline.pipeline.image_generator import ImageGenerator
from ai_pipeline.providers.image import ai_horde_provider
from ai_pipeline.providers.image import cloudflare_flux_schnell_provider
from ai_pipeline.providers.image.image_provider_manager import ImageProviderManager
from ai_pipeline.providers.image import pollinations_classic_provider


class AIHordeProviderTests(SimpleTestCase):
    def test_registered_key_request_returns_webp_bytes_without_sharing(self):
        image_bytes = b"fake-webp-data"
        queued_response = Mock()
        queued_response.json.return_value = {"id": "request-id"}
        check_response = Mock()
        check_response.json.return_value = {
            "done": True,
            "faulted": False,
            "is_possible": True,
        }
        result_response = Mock()
        result_response.json.return_value = {
            "generations": [
                {
                    "img": base64.b64encode(image_bytes).decode("ascii"),
                    "censored": False,
                }
            ],
        }

        with (
            patch.object(ai_horde_provider, "AI_HORDE_API_KEY", "test-key"),
            patch.object(
                ai_horde_provider.requests,
                "post",
                return_value=queued_response,
            ) as post,
            patch.object(
                ai_horde_provider.requests,
                "get",
                side_effect=[check_response, result_response],
            ) as get,
        ):
            provider = ai_horde_provider.AIHordeProvider()
            result = provider.generate("A quiet mountain lake")

        self.assertEqual(result, image_bytes)
        self.assertEqual(provider.mime_type, "image/webp")
        self.assertEqual(provider.extension, ".webp")
        self.assertEqual(post.call_args.kwargs["headers"]["apikey"], "test-key")
        self.assertFalse(post.call_args.kwargs["json"]["shared"])
        self.assertFalse(post.call_args.kwargs["json"]["r2"])
        self.assertEqual(get.call_count, 2)

    @patch.object(ai_horde_provider.requests, "post")
    @patch.object(ai_horde_provider, "AI_HORDE_API_KEY", None)
    def test_missing_registered_key_fails_before_network_request(self, post):
        with self.assertRaisesRegex(ValueError, "AI_HORDE_API_KEY"):
            ai_horde_provider.AIHordeProvider().generate("A quiet mountain lake")

        post.assert_not_called()

    @patch.object(ai_horde_provider, "AI_HORDE_API_KEY", "test-key")
    @patch.object(ai_horde_provider.requests, "post")
    def test_http_error_includes_ai_horde_response_detail(self, post):
        response = Mock()
        response.status_code = 403
        response.text = '{"message":"Access denied for this account"}'
        response.raise_for_status.side_effect = requests.HTTPError(
            "403 Client Error: Forbidden",
            response=response,
        )
        post.return_value = response

        with self.assertRaisesRegex(
            requests.HTTPError,
            "Access denied for this account",
        ):
            ai_horde_provider.AIHordeProvider().generate(
                "A quiet mountain lake"
            )


class CloudflareFluxSchnellProviderTests(SimpleTestCase):
    @patch.object(
        cloudflare_flux_schnell_provider,
        "CLOUDFLARE_ACCOUNT_ID",
        "test-account",
    )
    @patch.object(
        cloudflare_flux_schnell_provider,
        "CLOUDFLARE_API_TOKEN",
        "test-token",
    )
    @patch.object(cloudflare_flux_schnell_provider.requests, "post")
    def test_decodes_cloudflare_image_response(self, post):
        image_bytes = b"fake-jpeg-data"
        response = Mock()
        response.json.return_value = {
            "result": {
                "image": base64.b64encode(image_bytes).decode("ascii"),
            },
        }
        post.return_value = response

        generated = (
            cloudflare_flux_schnell_provider.CloudflareFluxSchnellProvider()
            .generate("A quiet mountain lake")
        )

        self.assertEqual(generated, image_bytes)
        self.assertEqual(
            post.call_args.kwargs["json"],
            {"prompt": "A quiet mountain lake", "steps": 4},
        )
        self.assertIn(
            "@cf/black-forest-labs/flux-1-schnell",
            post.call_args.args[0],
        )


class PollinationsClassicProviderTests(SimpleTestCase):
    def test_fetches_free_classic_image_and_tracks_format(self):
        response = Mock()
        response.content = b"fake-jpeg-data"
        response.headers = {"Content-Type": "image/jpeg"}

        with (
            patch.object(
                pollinations_classic_provider.PollinationsClassicProvider,
                "_last_request_at",
                None,
            ),
            patch.object(
                pollinations_classic_provider.requests,
                "get",
                return_value=response,
            ) as get,
        ):
            provider = (
                pollinations_classic_provider.PollinationsClassicProvider()
            )
            generated = provider.generate(
                "A quiet mountain lake",
                width=512,
                height=320,
            )

        self.assertEqual(generated, b"fake-jpeg-data")
        self.assertEqual(provider.extension, ".jpg")
        self.assertEqual(provider.mime_type, "image/jpeg")
        self.assertIn(
            "A%20quiet%20mountain%20lake",
            get.call_args.args[0],
        )
        self.assertEqual(
            get.call_args.kwargs["params"],
            {"width": 512, "height": 320},
        )

    def test_waits_until_rate_limit_window_has_passed(self):
        response = Mock()
        response.content = b"fake-jpeg-data"
        response.headers = {"Content-Type": "image/jpeg"}

        with (
            patch.object(
                pollinations_classic_provider.PollinationsClassicProvider,
                "_last_request_at",
                100.0,
            ),
            patch.object(
                pollinations_classic_provider.time,
                "monotonic",
                return_value=110.0,
            ),
            patch.object(
                pollinations_classic_provider.time,
                "sleep",
            ) as sleep,
            patch.object(
                pollinations_classic_provider.requests,
                "get",
                return_value=response,
            ),
        ):
            pollinations_classic_provider.PollinationsClassicProvider().generate(
                "A quiet mountain lake",
                width=512,
                height=320,
            )

        sleep.assert_called_once_with(35.0)


class ImageProviderManagerTests(SimpleTestCase):
    def test_only_uses_the_registered_free_provider(self):
        manager = ImageProviderManager()

        self.assertEqual(
            manager.providers,
            [
                "cloudflare_flux_schnell",
                "pollinations_classic",
                "aihorde",
            ],
        )
        self.assertEqual(
            list(manager.registry),
            [
                "cloudflare_flux_schnell",
                "pollinations_classic",
                "aihorde",
            ],
        )

    def test_default_dimensions_stay_within_free_request_limit(self):
        manager = ImageProviderManager()
        provider = Mock()
        provider.name = "AI Horde"
        provider.extension = ".webp"
        provider.mime_type = "image/webp"
        provider.generate.return_value = b"image"
        manager.providers = ["aihorde"]
        manager.registry = {"aihorde": provider}

        manager.generate("A quiet mountain lake")

        call = provider.generate.call_args.kwargs
        self.assertLessEqual(call["width"], 576)
        self.assertLessEqual(call["height"], 576)
        self.assertLessEqual(call["width"] * call["height"], 576 * 576)

    def test_falls_back_to_pollinations_when_cloudflare_is_forbidden(self):
        manager = ImageProviderManager()
        cloudflare = Mock()
        cloudflare.name = "Cloudflare FLUX.1 Schnell"
        cloudflare.generate.side_effect = requests.HTTPError(
            "403 Forbidden",
            response=Mock(status_code=403),
        )
        pollinations = Mock()
        pollinations.name = "Pollinations Classic"
        pollinations.extension = ".jpg"
        pollinations.mime_type = "image/jpeg"
        pollinations.generate.return_value = b"fallback-image"
        horde = Mock()
        horde.name = "AI Horde"
        manager.registry = {
            "cloudflare_flux_schnell": cloudflare,
            "pollinations_classic": pollinations,
            "aihorde": horde,
        }

        image, provider_name, extension, mime_type = manager.generate(
            "A quiet mountain lake"
        )

        self.assertEqual(image, b"fallback-image")
        self.assertEqual(provider_name, "pollinations_classic")
        self.assertEqual(extension, ".jpg")
        self.assertEqual(mime_type, "image/jpeg")
        cloudflare.generate.assert_called_once()
        pollinations.generate.assert_called_once()
        horde.generate.assert_not_called()

    def test_permanent_http_error_skips_retries_and_uses_backup(self):
        manager = ImageProviderManager()
        manager.providers = ["removed", "backup"]

        removed = Mock()
        removed.name = "Removed model"
        removed.generate.side_effect = requests.HTTPError(
            "410 Gone",
            response=Mock(status_code=410),
        )
        backup = Mock()
        backup.name = "Backup model"
        backup.extension = ".webp"
        backup.mime_type = "image/webp"
        backup.generate.return_value = b"image"
        manager.registry = {"removed": removed, "backup": backup}

        image, provider_name, extension, mime_type = manager.generate(
            "A quiet mountain lake"
        )

        self.assertEqual(image, b"image")
        self.assertEqual(provider_name, "backup")
        self.assertEqual(extension, ".webp")
        self.assertEqual(mime_type, "image/webp")
        removed.generate.assert_called_once()
        backup.generate.assert_called_once()

    def test_failure_message_includes_each_provider(self):
        manager = ImageProviderManager()
        manager.providers = ["first", "second"]
        manager.max_retries = 0

        first = Mock()
        first.name = "First provider"
        first.generate.side_effect = RuntimeError("first failure")
        second = Mock()
        second.name = "Second provider"
        second.generate.side_effect = RuntimeError("second failure")
        manager.registry = {"first": first, "second": second}

        with self.assertRaises(RuntimeError) as error:
            manager.generate("A quiet mountain lake")

        self.assertIn("First provider: first failure", str(error.exception))
        self.assertIn("Second provider: second failure", str(error.exception))


class ImageGeneratorTests(SimpleTestCase):
    @patch("ai_pipeline.pipeline.image_generator.ImageProviderManager")
    def test_records_the_provider_and_image_format(self, manager_class):
        manager_class.return_value.generate.return_value = (
            b"image",
            "aihorde",
            ".webp",
            "image/webp",
        )

        generated = ImageGenerator().generate("A quiet mountain lake")

        self.assertEqual(generated.provider, "aihorde")
        self.assertEqual(generated.extension, ".webp")
        self.assertEqual(generated.mime_type, "image/webp")
