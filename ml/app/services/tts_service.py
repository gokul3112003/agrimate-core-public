import base64
import os

from dotenv import load_dotenv
from openai import AsyncOpenAI

from app.services.errors import ServiceNotConfigured

load_dotenv()
api_key = os.getenv("OPENAI_API_KEY")
TIMEOUT_S = float(os.getenv("AGRIMATE_API_TIMEOUT_S", "30"))
client = AsyncOpenAI(api_key=api_key, timeout=TIMEOUT_S, max_retries=1) if api_key else None


async def generate_speech(text: str) -> str:
    if not client:
        raise ServiceNotConfigured("Text-to-speech needs OPENAI_API_KEY.")

    response = await client.audio.speech.create(
        model="tts-1",
        voice="alloy",
        input=text
    )
    # Return as base64 so the frontend can play it directly.
    return base64.b64encode(response.content).decode("utf-8")
