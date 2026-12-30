import os
from anthropic import AsyncAnthropic
from dotenv import load_dotenv

from app.services.errors import ServiceNotConfigured

load_dotenv()
api_key = os.getenv("ANTHROPIC_API_KEY")
TIMEOUT_S = float(os.getenv("AGRIMATE_API_TIMEOUT_S", "30"))
client = AsyncAnthropic(api_key=api_key, timeout=TIMEOUT_S, max_retries=1) if api_key else None
MODEL = os.getenv("AGRIMATE_LLM_MODEL", "claude-opus-5-5")

async def generate_agri_response(text: str) -> str:
    if not client:
        raise ServiceNotConfigured("The voice assistant needs ANTHROPIC_API_KEY.")

    prompt = f"""You are Agrimate, an AI-powered smart farming assistant.
A farmer has asked you the following question or made the following statement:
"{text}"

Provide a concise, helpful, and easily understandable response in the same language.
Keep it under 3 sentences as it will be read aloud via voice.
Do not state fertilizer quantities; tell the farmer to upload their soil test report for a dose plan."""

    # Thinking is always on for this model and counts toward max_tokens, so leave room.
    response = await client.beta.messages.create(
        model=MODEL,
        max_tokens=2000,
        output_config={"effort": "low"},
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
        system="You are an expert agronomist providing tailored advice to farmers.",
        messages=[
            {"role": "user", "content": prompt}
        ]
    )
    if response.stop_reason == "refusal":
        return "Sorry, I can't help with that. Please ask your agriculture officer."
    return next((b.text for b in response.content if b.type == "text"), "")
