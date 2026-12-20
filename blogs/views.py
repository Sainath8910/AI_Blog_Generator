import logging
import threading
import uuid
from datetime import timedelta

from django.db import close_old_connections
from django.shortcuts import render, redirect, get_object_or_404
from django.urls import reverse
from django.views import View
from blogs.repositories.blog_repository import BlogRepository
from ai_pipeline.models.blog_request import BlogRequest
from blogs.models import Blog, GenerationProgress, Notification
from .forms import BlogGenerationForm
from .services.blog_service import BlogService
from django.views.generic import TemplateView
from django.contrib import messages
from django.http import JsonResponse
from .forms import BlogEditForm
from .services.blog_update_service import BlogUpdateService
from django.utils.decorators import method_decorator
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST
from django.core.paginator import Paginator
import json
from blogs.services.regenerate_service import RegenerateService
from .services.blog_regeneration_service import BlogRegenerationService

logger = logging.getLogger(__name__)

GENERATION_FAILURE_MESSAGE = (
    "We couldn't generate your blog right now. Our AI services may be "
    "temporarily unavailable. Please try again in a few minutes."
)


def _update_generation_progress(progress_id, state, event, details):
    if event == "llm_provider":
        model = str(details["model"])
        state.update(
            stage="writing",
            percent=max(state["percent"], 12),
            llm_model=model,
            message=f"{model} started your request.",
        )
    elif event == "content_generated":
        paragraphs = int(details["paragraphs"])
        state.update(
            stage="writing",
            percent=max(state["percent"], 35),
            paragraphs_generated=paragraphs,
            message=f"Article drafted - {paragraphs} paragraphs generated.",
        )
    elif event == "images_started":
        total = int(details["total"])
        state.update(
            stage="images",
            percent=max(state["percent"], 38),
            images_total=total,
            message=f"Preparing {total} images for your article.",
        )
    elif event == "image_started":
        current = int(details["current"])
        total = int(details["total"])
        state.update(
            stage="images",
            message=f"Generating image {current} of {total}.",
        )
    elif event == "image_provider":
        model = str(details["model"])
        current = int(details["current"])
        total = int(details["total"])
        state.update(
            stage="images",
            image_model=model,
            message=f"{model} is generating image {current} of {total}.",
        )
    elif event == "image_generated":
        completed = int(details["completed"])
        total = int(details["total"])
        state.update(
            stage="images",
            percent=max(state["percent"], 38 + round(42 * completed / total)),
            images_generated=completed,
            message=f"{completed} of {total} images generated.",
        )
    elif event == "images_saving":
        state.update(
            stage="saving",
            percent=max(state["percent"], 82),
            message="Images generated. Saving them to your library...",
        )
    elif event == "image_saved":
        saved = int(details["saved"])
        total = int(details["total"])
        state.update(
            stage="saving",
            percent=max(state["percent"], 82 + round(13 * saved / total)),
            images_saved=saved,
            message=f"Saving images: {saved} of {total}.",
        )
    elif event == "completed":
        state.update(
            status="completed",
            stage="completed",
            percent=100,
            message="Your blog is ready. Opening it now...",
            redirect_url=str(details["redirect_url"]),
        )
    elif event == "failed":
        state.update(
            status="failed",
            stage="failed",
            message=GENERATION_FAILURE_MESSAGE,
        )
    else:
        raise ValueError(f"Unknown generation progress event: {event}")

    updated = GenerationProgress.objects.filter(pk=progress_id).update(
        **state,
        updated_at=timezone.now(),
    )
    if updated != 1:
        raise RuntimeError("Generation progress record could not be updated.")


def _get_notification_session_key(request, create=False):
    session_key = request.session.session_key
    if session_key is None and create:
        request.session.create()
        session_key = request.session.session_key
    return session_key


def _create_generation_notification(session_key, blog=None):
    if blog is None:
        Notification.objects.create(
            session_key=session_key,
            notification_type="generation_failure",
            title="Blog generation failed",
            message=GENERATION_FAILURE_MESSAGE,
            url=reverse("blogs:generate"),
        )
        return

    Notification.objects.create(
        session_key=session_key,
        notification_type="generation_success",
        title="Your blog is ready",
        message=f"{blog.title[:180]} is ready to read.",
        url=reverse("blogs:detail", args=[blog.pk]),
    )


def _run_blog_generation(progress_id, blog_request, session_key):
    close_old_connections()
    state = {
        "status": "running",
        "stage": "starting",
        "percent": 5,
        "message": "Preparing your brief...",
        "llm_model": "",
        "image_model": "",
        "paragraphs_generated": 0,
        "images_generated": 0,
        "images_total": 0,
        "images_saved": 0,
        "redirect_url": "",
    }

    try:
        blog = BlogService().generate(
            request=blog_request,
            progress_callback=lambda event, details: _update_generation_progress(
                progress_id,
                state,
                event,
                details,
            ),
        )
        try:
            _create_generation_notification(session_key, blog=blog)
        except Exception:
            logger.exception("Could not save blog generation notification.")
        _update_generation_progress(
            progress_id,
            state,
            "completed",
            {"redirect_url": reverse("blogs:detail", args=[blog.pk])},
        )
    except Exception:
        logger.exception("Blog generation failed.")
        try:
            _create_generation_notification(session_key)
        except Exception:
            logger.exception("Could not save blog generation failure notification.")
        try:
            _update_generation_progress(progress_id, state, "failed", {})
        except Exception:
            logger.exception("Could not save blog generation failure progress.")
    finally:
        close_old_connections()


def _notification_queryset(request, create_session=False):
        session_key = _get_notification_session_key(request, create=create_session)
        if session_key is None:
            return None
        return Notification.objects.filter(session_key=session_key)


@require_GET
def notifications(request):
        owner_notifications = _notification_queryset(request, create_session=True)
        unread_count = owner_notifications.filter(read_at__isnull=True).count()
        recent = owner_notifications[:10]
        return JsonResponse(
            {
                "unread_count": unread_count,
                "notifications": [
                    {
                        "id": str(item.pk),
                        "notification_type": item.notification_type,
                        "title": item.title,
                        "message": item.message,
                        "url": item.url,
                        "created_at": item.created_at.isoformat(),
                        "is_read": item.read_at is not None,
                    }
                    for item in recent
                ],
            }
        )


@require_POST
def notification_actions(request):
        owner_notifications = _notification_queryset(request, create_session=True)
        try:
            data = json.loads(request.body)
        except (json.JSONDecodeError, UnicodeDecodeError):
            return JsonResponse({"error": "Invalid JSON request."}, status=400)
        if not isinstance(data, dict):
            return JsonResponse({"error": "Invalid notification action."}, status=400)

        if data.get("mark_all") is True:
            owner_notifications.filter(read_at__isnull=True).update(
                read_at=timezone.now(),
            )
        else:
            try:
                notification_id = uuid.UUID(data["id"])
            except (KeyError, TypeError, ValueError):
                return JsonResponse(
                    {"error": "A valid notification ID is required."},
                    status=400,
                )
            notification = owner_notifications.filter(pk=notification_id).first()
            if notification is None:
                return JsonResponse(
                    {"error": "Notification not found."},
                    status=404,
                )
            if notification.read_at is None:
                owner_notifications.filter(
                    pk=notification_id,
                    read_at__isnull=True,
                ).update(read_at=timezone.now())

        return JsonResponse(
            {
                "success": True,
                "unread_count": owner_notifications.filter(
                    read_at__isnull=True,
                ).count(),
            }
        )


def _get_page_window(page_obj):
    total_pages = page_obj.paginator.num_pages
    first_page = max(1, min(page_obj.number - 1, total_pages - 2))
    last_page = min(total_pages, first_page + 2)
    return range(first_page, last_page + 1)


class GenerateBlogView(TemplateView):
    template_name = "blogs/generate_blog.html"


    def get(self, request):

        form = BlogGenerationForm()

        return self.render_to_response({
            "form": form,
        })

    def post(self, request):

        form = BlogGenerationForm(request.POST)
        is_ajax = request.headers.get("x-requested-with") == "XMLHttpRequest"

        if not form.is_valid():
            if is_ajax:
                return JsonResponse(
                    {"errors": form.errors.get_json_data()},
                    status=400,
                )

            return self.render_to_response({
                "form": form,
            })

        data = form.cleaned_data

        request_model = BlogRequest(

            topic=data["topic"],

            content_brief=data["content_brief"],

            target_audience=data["target_audience"],

            tone=data["tone"],

            length=data["length"],

            keywords=[
                keyword.strip()
                for keyword in data["keywords"].split(",")
                if keyword.strip()
            ],
        )

        try:

            GenerationProgress.objects.filter(
                updated_at__lt=timezone.now() - timedelta(days=1),
            ).delete()
            session_key = _get_notification_session_key(
                request,
                create=True,
            )
            progress = GenerationProgress.objects.create(
                session_key=session_key,
            )

            if is_ajax:
                # Keep the request available for progress polling while generation runs.
                worker = threading.Thread(
                    target=_run_blog_generation,
                    args=(progress.pk, request_model, session_key),
                    daemon=True,
                )
                try:
                    worker.start()
                except Exception as error:
                    GenerationProgress.objects.filter(pk=progress.pk).update(
                        status="failed",
                        stage="failed",
                        message=GENERATION_FAILURE_MESSAGE,
                        updated_at=timezone.now(),
                    )
                    raise
                return JsonResponse(
                    {
                        "progress_url": reverse(
                            "blogs:generation_progress",
                            args=[progress.pk],
                        ),
                    },
                    status=202,
                )

            _run_blog_generation(progress.pk, request_model, session_key)
            progress.refresh_from_db()
            if progress.status != "completed":
                raise RuntimeError(progress.message)

            messages.success(
                request,
                "Blog generated successfully."
            )

            return redirect(progress.redirect_url)

        except Exception:
            logger.exception("Blog generation request failed.")
            if is_ajax:
                return JsonResponse(
                    {"error": GENERATION_FAILURE_MESSAGE},
                    status=500,
                )

            messages.error(
                request,
                GENERATION_FAILURE_MESSAGE,
            )

            return self.render_to_response({
                "form": form,
            })


@require_GET
def generation_progress(request, generation_id):
    session_key = _get_notification_session_key(request)
    if session_key is None:
        return JsonResponse(
            {"error": "Generation progress not found."},
            status=404,
        )

    try:
        progress = GenerationProgress.objects.get(
            pk=generation_id,
            session_key=session_key,
        )
    except GenerationProgress.DoesNotExist:
        return JsonResponse(
            {"error": "Generation progress not found."},
            status=404,
        )

    return JsonResponse(
        {
            "status": progress.status,
            "stage": progress.stage,
            "percent": progress.percent,
            "message": progress.message,
            "llm_model": progress.llm_model,
            "image_model": progress.image_model,
            "paragraphs_generated": progress.paragraphs_generated,
            "images_generated": progress.images_generated,
            "images_total": progress.images_total,
            "images_saved": progress.images_saved,
            "redirect_url": progress.redirect_url,
        }
    )
        
"""class PreviewBlogView(View):

    template_name = "blogs/preview_blog.html"

    def get(self, request, pk):

        blog = get_object_or_404(
            Blog.objects.prefetch_related("chapters"),
            pk=pk,
            is_deleted=False,
        )

        return render(
            request,
            self.template_name,
            {
                "blog": blog,
                "chapters": blog.chapters.all(),
            },
        )"""

class DashboardView(TemplateView):
    """
    User dashboard.
    """

    template_name = "blogs/dashboard.html"

    def get(self, request, *args, **kwargs):

        blogs = Blog.objects.filter(
            is_deleted=False,
        )

        total_blogs = blogs.count()

        draft_blogs = blogs.filter(
            status="draft"
        ).count()

        published_blogs = blogs.filter(
            status="published"
        ).count()

        recent_blogs = (
            blogs
            .order_by("-created_at")[:6]
        )

        from django.db.models import Count
        chapter_count = blogs.aggregate(tc=Count('chapters'))['tc'] or 0
        total_images = (total_blogs * 2) + chapter_count

        context = {

            "total_blogs": total_blogs,

            "draft_blogs": draft_blogs,

            "published_blogs": published_blogs,

            "recent_blogs": recent_blogs,

            "total_images": total_images,

            "storage_used": "Calculating...",

        }

        return self.render_to_response(context)
    


def blog_detail(request, blog_id):

    from django.shortcuts import get_object_or_404
    from blogs.models import Blog
    blog = get_object_or_404(Blog, id=blog_id)
    # prefetch not strictly necessary if template iterates normally, but good practice if needed

    return render(

        request,

        "blogs/detail.html",

        {

            "blog": blog,

            "chapters": blog.chapters.all(),

        },

    )

def my_blogs(request):

    search = request.GET.get("q", "").strip()

    category = request.GET.get("category", "").strip()

    status = request.GET.get("status", "").strip()

    sort = request.GET.get("sort", "-created_at").strip()

    blogs = BlogRepository.get_user_blogs(

        search,

        category,

        status,

        sort,

    )

    paginator = Paginator(

        blogs,

        6,

    )

    page_number = request.GET.get("page")

    page_obj = paginator.get_page(page_number)

    raw_categories = Blog.objects.filter(is_deleted=False).values_list("category", flat=True)
    categories = sorted(list(set(c.strip() for c in raw_categories if c and c.strip())))

    return render(

        request,

        "blogs/my_blogs.html",

        {

            "page_obj": page_obj,

            "page_range": _get_page_window(page_obj),

            "search": search,

            "selected_category": category,

            "selected_status": status,

            "selected_sort": sort,

            "categories": categories,

        },

    )
def edit_blog(request, blog_id):

    blog = BlogRepository.get_blog(blog_id)
    chapters = list(blog.chapters.all())
    edit_data = {
        "hero": blog.hero or {},
        "keywords": blog.keywords or [],
        "tags": blog.tags or [],
        "key_takeaways": blog.key_takeaways or [],
        "faq": blog.faq or [],
        "resources": blog.resources,
        "call_to_action": blog.call_to_action,
        "conclusion": blog.conclusion or {},
        "chapters": [
            {
                "id": chapter.id,
                "purpose": chapter.purpose,
                "numbered_steps": chapter.numbered_steps or [],
                "tips": chapter.tips or [],
                "warnings": chapter.warnings or [],
                "notes": chapter.notes or [],
                "examples": chapter.examples or [],
                "quotes": chapter.quotes or [],
                "code_examples": chapter.code_examples or [],
                "tables": chapter.tables or [],
            }
            for chapter in chapters
        ],
    }

    return render(
        request,
        "blogs/edit_blog.html",
        {
            "blog": blog,
            "chapters": chapters,
            "edit_data": edit_data,
        },
    )
@require_POST
def delete_blog(request, blog_id):

    try:

        blog = BlogRepository.get_blog(blog_id)

        BlogRepository.delete_blog(blog)

        return JsonResponse(
            {
                "success": True,
            }
        )

    except Blog.DoesNotExist:

        return JsonResponse(
            {
                "success": False,
                "message": "Blog not found."
            },
            status=404,
        )
@require_POST
def update_blog(request, blog_id):
    blog = BlogRepository.get_blog(blog_id)

    data = json.loads(request.body)

    BlogRepository.update_blog(

        blog,

        data,

    )

    return JsonResponse(

        {

            "success":True

        }

    )

@require_POST
def regenerate_paragraph(request):

    data = json.loads(request.body)

    paragraph = data["paragraph"]

    chapter_title = data.get("chapter_title", "")

    tone = data.get("tone", "Professional")

    audience = data.get("target_audience", "General")

    improved = RegenerateService.regenerate_paragraph(
        paragraph,
        chapter_title,
        tone,
        audience,
    )

    return JsonResponse(
        {
            "success": True,
            "paragraph": improved,
        }
    )

@require_POST
def regenerate_image(request):

    data = json.loads(request.body)

    stored = RegenerateService.regenerate_image(

        paragraphs=data["paragraphs"],

        generation_uuid=data["generation_uuid"],

        image_name=data["image_name"],

    )

    return JsonResponse({

        "success": True,

        "image": {

            "path": stored.public_url,

            "storage_path": stored.storage_path,

            "prompt": stored.prompt,

            "alt_text": stored.alt_text,

            "provider": stored.provider,

        }

    })

@require_POST
def regenerate_chapter(request):

    data = json.loads(request.body)

    chapter = RegenerateService.regenerate_chapter(

        title=data["title"],

        paragraphs=data["paragraphs"],

        bullet_points=data["bullet_points"],

        tone=data["tone"],

        audience=data["target_audience"],

    )

    return JsonResponse({

        "success":True,

        "chapter":chapter,

    })

@require_POST
def regenerate_entire_blog(request):

    data = json.loads(request.body)

    blog = BlogRepository.get_blog(
        data["blog_id"]
    )

    try:

        service = BlogRegenerationService()

        blog = service.regenerate(blog)

        return JsonResponse(
            {
                "success": True,
                "blog_id": blog.id,
            }
        )

    except Exception as e:

        return JsonResponse(
            {
                "success": False,
                "message": str(e),
            },
            status=500,
        )

def deleted_blogs(request):
    from django.db.models import Q
    search = request.GET.get("q", "").strip()
    category = request.GET.get("category", "").strip()
    sort = request.GET.get("sort", "-created_at").strip()

    blogs = Blog.objects.filter(is_deleted=True)
    if search:
        blogs = blogs.filter(
            Q(title__icontains=search) |
            Q(topic__icontains=search) |
            Q(description__icontains=search)
        )
    if category:
        blogs = blogs.filter(category=category)
    
    blogs = blogs.order_by(sort)

    paginator = Paginator(blogs, 6)
    page_number = request.GET.get("page")
    page_obj = paginator.get_page(page_number)

    raw_categories = Blog.objects.filter(is_deleted=True).values_list("category", flat=True)
    categories = sorted(list(set(c.strip() for c in raw_categories if c and c.strip())))

    return render(
        request,
        "blogs/deleted_blogs.html",
        {
            "page_obj": page_obj,
            "page_range": _get_page_window(page_obj),
            "search": search,
            "selected_category": category,
            "selected_sort": sort,
            "categories": categories,
        },
    )

@require_POST
def restore_blog(request, blog_id):
    try:
        blog = Blog.objects.get(id=blog_id, is_deleted=True)
        blog.is_deleted = False
        blog.save(update_fields=["is_deleted"])
        return JsonResponse({"success": True})
    except Blog.DoesNotExist:
        return JsonResponse({"success": False, "message": "Blog not found."}, status=404)
