"""Read a soil test report (photo or PDF) with Claude vision. OPT-IN: AGRIMATE_READER=cloud plus a key.

The default reader is offline (app.reader, ADR-0002); this module runs only when the operator chose the
cloud reader, it sends the image off the device, and the API response says so (`engine: "cloud-vision"`).

The model only transcribes what is printed. It never computes doses and never
fills a gap: an unreadable value comes back as legible=False and is asked of
the farmer by the service layer.
"""
from __future__ import annotations

import base64
import os
from typing import Optional

import anthropic

from .models import SoilReportExtraction

MODEL = os.getenv("AGRIMATE_EXTRACT_MODEL", "claude-opus-5-5")
IMAGE_TYPES = {"image/jpeg", "image/png", "image/webp", "image/gif"}
PDF_TYPE = "application/pdf"
MAX_IMAGE_BYTES = 5 * 1024 * 1024     # API limit per image
MAX_PDF_BYTES = 32 * 1024 * 1024      # API limit per request
TIMEOUT_S = float(os.getenv("AGRIMATE_API_TIMEOUT_S", "60"))   # a stalled provider must not hold a worker
MAX_RETRIES = 1

SYSTEM_PROMPT = """You transcribe Indian soil test reports (Soil Health Cards and private or government lab reports) into structured data for a fertilizer calculator. A farmer will act on the numbers, so accuracy matters more than completeness.

For each parameter (pH, EC, organic carbon, available nitrogen, phosphorus and potassium):
- Copy the label, number and unit exactly as printed. Do not estimate, infer, round or convert anything.
- Take the unit from the value's cell or its column header. If no unit is printed for that value, set unit to null.
- If the parameter is printed but you can't read its number with certainty (blur, glare, folds, handwriting, cropped), set value to null and legible to false.
- If the parameter is not on the report, set printed_label, value and unit to null and legible to true.
- Keep phosphorus and potassium in the form printed. If the label or unit says P2O5 or K2O, include that in printed_label or unit.

If the image is not a soil test report, set is_soil_test_report to false and leave every value null."""


class ExtractionUnavailable(RuntimeError):
    """The vision service can't be reached or isn't configured (no credentials, network, rate limit)."""


class ExtractionFailed(RuntimeError):
    """The service answered but produced no usable transcription."""


class FileTooLarge(ValueError):
    pass


class UnsupportedFile(ValueError):
    pass


def media_block(data: bytes, media_type: str) -> dict:
    if media_type == PDF_TYPE:
        if len(data) > MAX_PDF_BYTES:
            raise FileTooLarge("PDF is larger than 32 MB.")
        return {"type": "document",
                "source": {"type": "base64", "media_type": PDF_TYPE,
                           "data": base64.standard_b64encode(data).decode("ascii")}}
    if media_type in IMAGE_TYPES:
        if len(data) > MAX_IMAGE_BYTES:
            raise FileTooLarge("Photo is larger than 5 MB. Retake it at a lower resolution.")
        return {"type": "image",
                "source": {"type": "base64", "media_type": media_type,
                           "data": base64.standard_b64encode(data).decode("ascii")}}
    raise UnsupportedFile(f"Unsupported file type {media_type!r}. Upload a JPG, PNG, WEBP or PDF.")


def default_client() -> anthropic.AsyncAnthropic:
    """Reads ANTHROPIC_API_KEY from the environment; always with a deadline and a single retry."""
    return anthropic.AsyncAnthropic(timeout=TIMEOUT_S, max_retries=MAX_RETRIES)


async def extract_report(data: bytes, media_type: str,
                         client: Optional[anthropic.AsyncAnthropic] = None) -> SoilReportExtraction:
    block = media_block(data, media_type)
    try:
        client = client or default_client()
        response = await client.beta.messages.parse(
            model=MODEL,
            max_tokens=8000,
            # Server-side fallback: if a safety classifier declines the request,
            # the API re-runs it on a fallback model inside the same call.
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            output_config={"effort": "medium"},
            output_format=SoilReportExtraction,
            system=SYSTEM_PROMPT,
            messages=[{"role": "user", "content": [
                block,
                {"type": "text", "text": "Transcribe this soil test report."},
            ]}],
        )
    except anthropic.AuthenticationError as exc:
        raise ExtractionUnavailable("The report reader isn't configured: the API key was rejected.") from exc
    except anthropic.PermissionDeniedError as exc:
        raise ExtractionUnavailable("The report reader's API key lacks permission for this model.") from exc
    except anthropic.RateLimitError as exc:
        raise ExtractionUnavailable("The report reader is busy. Try again in a minute.") from exc
    except anthropic.BadRequestError as exc:
        raise ExtractionFailed(f"The report reader rejected the file: {exc.message}") from exc
    except anthropic.APIStatusError as exc:
        raise ExtractionUnavailable(f"The report reader returned an error ({exc.status_code}).") from exc
    except anthropic.APITimeoutError as exc:
        raise ExtractionUnavailable("The report reader took too long to answer. Try again in a minute.") from exc
    except anthropic.APIConnectionError as exc:
        raise ExtractionUnavailable("Can't reach the report reader. Check the internet connection.") from exc
    except anthropic.AnthropicError as exc:
        # e.g. no credentials could be resolved at all
        raise ExtractionUnavailable(f"The report reader isn't configured: {exc}") from exc
    except TypeError as exc:
        # anthropic 2.x raises a bare TypeError, not an AnthropicError, when no key or token is set at all.
        if "authentication method" not in str(exc):
            raise
        raise ExtractionUnavailable("The report reader isn't configured: no API key is set.") from exc

    if response.stop_reason == "refusal":
        raise ExtractionFailed("The report reader declined this image.")
    if response.stop_reason == "max_tokens" or response.parsed_output is None:
        raise ExtractionFailed("The report reader didn't return a complete transcription.")
    return response.parsed_output
