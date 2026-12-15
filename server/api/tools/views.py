from django.http import JsonResponse
from django.utils.text import slugify
import base64
import json
from django.views import View
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import csrf_exempt
import requests
from django.conf import settings
import uuid
import logging
from .models import TranscriptionJob, VideoGenerationJob, Video
from .serializers import TranscriptionJobSerializer, VideoSerializer
import os
from django.core.files import File
from api.authenticate.decorators.token_required import token_required
from api.authenticate.decorators.feature_flag_required import feature_flag_required
from .actions import fetch_videos, document_convertion
from api.utils.error_response import error_response
from api.utils.openai_functions import generate_image
from api.messaging.models import Message
from api.utils.color_printer import printer
from api.utils.openai_functions import create_completion_openai
from django.http import HttpResponse
from api.utils.black_forest_labs import (
    request_flux_generation,
    get_result_url,
    request_image_edit_with_mask,
    generate_with_control_image,
)
from firecrawl import Firecrawl
from .actions import generate_audio

from .tasks import async_image_to_video

SAVE_PATH = os.path.join(settings.MEDIA_ROOT, "generated")
logger = logging.getLogger(__name__)

@method_decorator(csrf_exempt, name="dispatch")
@method_decorator(token_required, name="dispatch")
@method_decorator(feature_flag_required("audio-tools"), name="dispatch")
class Transcriptions(View):

    def get(self, request):
        user = request.user
        transcription_jobs = TranscriptionJob.objects.filter(user=user).order_by(
            "-created_at", "-id"
        )
        serializer = TranscriptionJobSerializer(transcription_jobs, many=True)
        return JsonResponse(serializer.data, safe=False)

    def delete(self, request, job_id):
        transcription_job = TranscriptionJob.objects.get(id=job_id)

        if transcription_job.user != request.user:
            return JsonResponse(
                {"error": "You are not allowed to delete this transcription job"},
                status=403,
            )

        transcription_job.delete()
        return JsonResponse({"message": "Transcription job deleted"})

    def post(self, request):
        source = request.POST.get("source")
        whisper_size = request.POST.get("whisper_size", "CLOUD")
        whisper_size = whisper_size.upper()

        user = request.user

        if source == "audio":
            audio_file = request.FILES.get("audio_file")
            if audio_file:
                transcription_job = TranscriptionJob.objects.create(
                    name=audio_file.name,
                    status="PENDING",
                    status_text="",
                    source_type="AUDIO",
                    user=user,
                    audio_file=audio_file,
                    whisper_size=whisper_size,
                )
                return JsonResponse(
                    {"message": "Audio file received", "job_id": transcription_job.id}
                )

        elif source == "youtube_url":
            youtube_url = request.POST.get("youtube_url")
            if youtube_url:
                transcription_job = TranscriptionJob.objects.create(
                    name=youtube_url,
                    status="PENDING",
                    status_text="",
                    source_type="YOUTUBE_URL",
                    user=user,
                    source_url=youtube_url,
                )
                logger.info(f"YouTube URL: {youtube_url}")
                return JsonResponse(
                    {"message": "YouTube URL received", "job_id": transcription_job.id}
                )

        elif source == "video":
            video_file = request.FILES.get("video_file")
            if video_file:
                unique_id = str(uuid.uuid4())
                video_ext = os.path.splitext(video_file.name)[1]
                video_filename = unique_id + video_ext

                django_file = File(video_file, name=video_filename)
                transcription_job = TranscriptionJob.objects.create(
                    name=video_file.name,
                    status="PENDING",
                    status_text="",
                    source_type="VIDEO",
                    user=user,
                    video_file=django_file,
                    whisper_size=whisper_size,
                )
                return JsonResponse(
                    {
                        "message": "Video file received",
                        "job_id": transcription_job.id,
                    }
                )

        return JsonResponse({"error": "Invalid data"}, status=400)

@method_decorator(csrf_exempt, name="dispatch")
@method_decorator(token_required, name="dispatch")
@method_decorator(feature_flag_required("video-tools"), name="dispatch")
class ImageToVideo(View):
    def get(self, request):
        user = request.user

        videos = Video.objects.filter(video_generation_job__user=user)

        serializer = VideoSerializer(videos, many=True)

        return JsonResponse(serializer.data, safe=False)

    def post(self, request):
        user = request.user

        video_request_payload = json.loads(request.body)
        about = video_request_payload.get("about")

        duration = video_request_payload.get("duration", "LESS_THAN_MINUTE").upper()
        orientation = video_request_payload.get("orientation", "LANDSCAPE").upper()

        video_generation_job = VideoGenerationJob.objects.create(
            status="PENDING",
            status_text="",
            about=about,
            duration=duration,
            orientation=orientation,
            user=user,
        )

        return JsonResponse(
            {
                "message": "Video generation job created",
                "job_id": video_generation_job.id,
            }
        )

@method_decorator(csrf_exempt, name="dispatch")
@method_decorator(token_required, name="dispatch")
class MediaView(View):

    def get(self, request):
        query = request.GET.get("query", "")
        per_page = request.GET.get("per_page", 15)
        page = request.GET.get("page", 1)
        orientation = request.GET.get("orientation", "landscape")

        try:
            per_page = int(per_page)
            page = int(page)

            videos_response = fetch_videos(query, per_page, page, orientation)

            if "error" in videos_response:
                return JsonResponse(videos_response, status=400)

            return JsonResponse(videos_response, safe=False)

        except ValueError:
            return JsonResponse(
                {"error": "Invalid integer values for per_page or page"}, status=400
            )

def get_width_and_height_from_size_string(size: str):
    printer.red(f"SIZE: {size}")
    split_size = size.split("x")
    width = int(split_size[0])
    height = int(split_size[1])
    return width, height

LIST_OF_FLUX_MODELS = [
    "flux-pro-1.1-ultra",
    "flux-pro-1.1",
    "flux-pro",
    "flux-dev",
]

@method_decorator(csrf_exempt, name="dispatch")
@method_decorator(token_required, name="dispatch")
@method_decorator(feature_flag_required("image-tools"), name="dispatch")
class ImageGenerationView(View):
    def post(self, request):
        try:
            image_request_payload = json.loads(request.body)
            prompt = image_request_payload.get("prompt")
            message_id = image_request_payload.get("message_id")
            size = image_request_payload.get("size")
            model = image_request_payload.get("model")

            if model in LIST_OF_FLUX_MODELS:
                width, height = get_width_and_height_from_size_string(size)
                request_id = request_flux_generation(
                    prompt=prompt, width=width, height=height, model=model, steps=40
                )
                if not request_id:
                    raise Exception("Failed to generate image")
                image_url = get_result_url(request_id)
            else:
                image_url = generate_image(prompt=prompt, model=model, size=size)

            image_response = requests.get(image_url)
            image_content = image_response.content

            image_content_b64 = base64.b64encode(image_content).decode("utf-8")
            image_content_b64 = f"data:image/png;base64,{image_content_b64}"
            image_name = slugify(prompt[:100])
            if message_id:
                m = Message.objects.get(id=message_id)
                attachments = m.attachments or []
                attachments.append(
                    {
                        "type": "image",
                        "content": image_content_b64,
                        "name": image_name,
                    }
                )
                m.attachments = attachments
                m.save()
            return JsonResponse(
                {
                    "image_url": image_url,
                    "image_content_b64": image_content_b64,
                    "image_name": image_name,
                }
            )

        except Exception as e:
            return error_response(e)

@method_decorator(csrf_exempt, name="dispatch")
@method_decorator(token_required, name="dispatch")
class PromptNodeView(View):
    def post(self, request):
        prompt_request_payload = json.loads(request.body)

        system_prompt = prompt_request_payload.get("system_prompt")
        model = prompt_request_payload.get("model")
        user_message = prompt_request_payload.get("user_message")

        printer.red(f"SYSTEM PROMPT: {system_prompt}")
        printer.red(f"USER MESSAGE: {user_message}")
        printer.red(f"MODEL: {model}")
        from api.messaging.tasks import get_user_organization
        from api.privacy.scope import using_privacy_organization

        organization = get_user_organization(request.user)
        with using_privacy_organization(organization.id if organization else None):
            response = create_completion_openai(
                system_prompt=system_prompt, user_message=user_message, model=model
            )
        return JsonResponse({"response": response})

@method_decorator(csrf_exempt, name="dispatch")
@method_decorator(token_required, name="dispatch")
class DocumentGeneratorView(View):
    def post(self, request):
        try:
            conversion_request_payload = json.loads(request.body)
        except json.JSONDecodeError:
            return JsonResponse({"error": "Invalid JSON body"}, status=400)

        source_text = conversion_request_payload.get("source_text")
        from_type = conversion_request_payload.get("from_type")
        to_type = conversion_request_payload.get("to_type")

        if not isinstance(source_text, str) or not source_text.strip():
            return JsonResponse({"error": "source_text is required"}, status=400)
        if not isinstance(from_type, str) or not from_type.strip():
            return JsonResponse({"error": "from_type is required"}, status=400)
        if not isinstance(to_type, str) or not to_type.strip():
            return JsonResponse({"error": "to_type is required"}, status=400)
        if to_type.strip().lower() == "pdf":
            return JsonResponse({"error": "PDF export is not supported"}, status=400)

        input_document_created_path = None
        try:
            input_document_created_path, output_filepath = document_convertion(
                source_text, from_type, to_type
            )

            if not os.path.exists(output_filepath):
                logger.error(
                    "Document conversion reported success but output does not exist: %s",
                    output_filepath,
                )
                return JsonResponse(
                    {
                        "error": "Document conversion failed: output file was not created."
                    },
                    status=500,
                )

            file_name = os.path.basename(output_filepath)
            return JsonResponse({"output_filepath": file_name})
        except Exception as e:
            logger.exception("Document conversion failed")
            return JsonResponse(
                {
                    "error": "Document conversion failed",
                    "details": str(e),
                },
                status=400,
            )
        finally:
            if input_document_created_path and os.path.exists(input_document_created_path):
                os.remove(input_document_created_path)

@method_decorator(csrf_exempt, name="dispatch")
@method_decorator(token_required, name="dispatch")
class DownloadFile(View):
    def get(self, request, file_path):
        file_name = os.path.normpath(file_path)

        full_path = os.path.join(SAVE_PATH, file_name)

        if not os.path.exists(full_path):
            return JsonResponse({"error": "File not found"}, status=404)

        with open(full_path, "rb") as file:
            response = HttpResponse(
                file.read(), content_type="application/octet-stream"
            )
            response["Content-Disposition"] = (
                f'attachment; filename="{os.path.basename(full_path)}"'
            )

        os.remove(full_path)
        return response

@method_decorator(csrf_exempt, name="dispatch")
@method_decorator(token_required, name="dispatch")
@method_decorator(feature_flag_required("image-tools"), name="dispatch")
class ImageEditorView(View):
    def post(self, request):
        try:
            image_edit_payload = json.loads(request.body)
            image_base64 = image_edit_payload.get("image")
            prompt = image_edit_payload.get("prompt")
            mask_base64 = image_edit_payload.get("mask")
            steps = image_edit_payload.get("steps", 50)
            prompt_upsampling = image_edit_payload.get("prompt_upsampling", False)
            guidance = image_edit_payload.get("guidance", 60)
            output_format = image_edit_payload.get("output_format", "png")
            safety_tolerance = image_edit_payload.get("safety_tolerance", 4)

            request_id = request_image_edit_with_mask(
                image_base64=image_base64,
                prompt=prompt,
                mask_base64=mask_base64,
                steps=steps,
                prompt_upsampling=prompt_upsampling,
                guidance=guidance,
                output_format=output_format,
                safety_tolerance=safety_tolerance,
                api_key=os.environ.get("BFL_API_KEY"),
            )

            if not request_id:
                raise Exception("Failed to edit image")

            image_url = get_result_url(request_id)

            image_response = requests.get(image_url)
            image_content = image_response.content
            image_content_b64 = base64.b64encode(image_content).decode("utf-8")
            image_content_b64 = f"data:image/jpeg;base64,{image_content_b64}"

            image_name = slugify(prompt[:100])

            return JsonResponse(
                {
                    "image_url": image_url,
                    "image_content_b64": image_content_b64,
                    "image_name": image_name,
                }
            )

        except Exception as e:
            return error_response(e)

class ImageVaryView(View):
    def post(self, request):
        image_vary_payload = json.loads(request.body)
        prompt = image_vary_payload.get("prompt")
        control_image_base64 = image_vary_payload.get("control_image_base64")
        guidance = image_vary_payload.get("guidance", 30)
        safety_tolerance = image_vary_payload.get("safety_tolerance", 2)

        request_id = generate_with_control_image(
            prompt=prompt,
            control_image_base64=control_image_base64,
            guidance=guidance,
            safety_tolerance=safety_tolerance,
        )

        if not request_id:
            raise Exception("Failed to generate image")

        image_url = get_result_url(request_id)

        image_response = requests.get(image_url)
        image_content = image_response.content
        image_content_b64 = base64.b64encode(image_content).decode("utf-8")
        image_content_b64 = f"data:image/jpeg;base64,{image_content_b64}"

        image_name = slugify(prompt[:100])

        return JsonResponse(
            {
                "image_url": image_url,
                "image_content_b64": image_content_b64,
                "image_name": image_name,
            }
        )

def fetch_url_content(url: str) -> str | None:
    try:
        firecrawl = Firecrawl(api_key=settings.FIRECRAWL_API_KEY)
        doc = firecrawl.scrape(url, formats=["markdown", "html"])
        return doc.markdown
    except Exception as e:
        logger.error(f"Error fetching URL content: {e}")
        return None

@method_decorator(csrf_exempt, name="dispatch")
@method_decorator(token_required, name="dispatch")
@method_decorator(feature_flag_required("web-scraping"), name="dispatch")
class WebsiteFetcherView(View):
    def post(self, request):
        fetch_url_payload = json.loads(request.body)
        url = fetch_url_payload.get("url")

        content = fetch_url_content(url)
        if not content:
            return JsonResponse({"error": "No content found"}, status=400)

        return JsonResponse({"content": content})

@method_decorator(csrf_exempt, name="dispatch")
@method_decorator(token_required, name="dispatch")
@method_decorator(feature_flag_required("video-tools"), name="dispatch")
class ImageToVideoView(View):
    def post(self, request):
        image_to_video_payload = json.loads(request.body)
        prompt_image_b64 = image_to_video_payload.get("image_b64")
        prompt_text = image_to_video_payload.get("prompt")
        ratio = image_to_video_payload.get("ratio")
        message_id = image_to_video_payload.get("message_id")

        async_image_to_video.delay(
            prompt_image_b64,
            prompt_text,
            ratio,
            request.user.id,
            message_id,
        )

        return JsonResponse(
            {
                "message": "Video generation job created, you'll receive a notification when ready"
            }
        )

@method_decorator(csrf_exempt, name="dispatch")
@method_decorator(token_required, name="dispatch")
@method_decorator(feature_flag_required("audio-tools"), name="dispatch")
class AudioGeneratorView(View):
    def post(self, request):
        audio_request_payload = json.loads(request.body)

        text = audio_request_payload.get("text")
        voice = audio_request_payload.get("voice")
        message_id = audio_request_payload.get("message_id")

        print(text, voice, message_id, "DATA")

        generate_audio(
            text, voice["id"], voice["provider"], request.user.id, message_id
        )
        return JsonResponse({"message": "Audio generation job created"})
