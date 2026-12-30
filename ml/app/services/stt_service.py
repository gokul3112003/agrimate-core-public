"""Cloud speech-to-text for the opt-in /api/voice prototype (OpenAI Whisper API). Needs OPENAI_API_KEY."""
import os

from dotenv import load_dotenv
from openai import AsyncOpenAI

from app.services.errors import ServiceNotConfigured

load_dotenv()
api_key = os.getenv("OPENAI_API_KEY")
# Every outbound call has a deadline; a stalled provider must not hold a worker (ADR-0013).
TIMEOUT_S = float(os.getenv("AGRIMATE_API_TIMEOUT_S", "30"))
client = AsyncOpenAI(api_key=api_key, timeout=TIMEOUT_S, max_retries=1) if api_key else None


async def transcribe_audio(data: bytes, filename: str = "audio.webm", content_type: str = "application/octet-stream") -> str:
    """Audio is sent from memory; nothing is written to disk."""
    if not client:
        raise ServiceNotConfigured("Speech-to-text needs OPENAI_API_KEY.")
    transcript = await client.audio.transcriptions.create(model="whisper-1", file=(filename, data, content_type))
    return transcript.text
