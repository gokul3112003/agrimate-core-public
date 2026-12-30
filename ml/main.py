import os

# Before anything can import onnxruntime: no usage telemetry (see app/reader/engines.py).
os.environ.setdefault("ORT_DISABLE_TELEMETRY", "1")

from pathlib import Path  # noqa: E402

from fastapi import FastAPI  # noqa: E402
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from app.api.endpoints import router as api_router
from app.api.soil_plan import METRICS, router as soil_plan_router
from app.services.errors import install_error_handlers
from app.services.http_guards import BodyLimitMiddleware, SecurityHeadersMiddleware
from app.services.observability import install_observability
from app.services.upload_gate import UploadGateMiddleware
from dotenv import load_dotenv
import os

load_dotenv()

app = FastAPI(title="Agrimate ML Backend",
              description="Soil-report reader, fertilizer plans and a rating-class index; opt-in voice prototype")

# ADR-0005 §8: named origins only, no credentials (the API uses no cookies).
CORS_ORIGINS = [o.strip() for o in os.getenv("CORS_ORIGINS", "http://localhost:3001,http://localhost:8000").split(",")
                if o.strip()]
install_error_handlers(app)  # one JSON error shape with a stable `code` (ADR-0013)
app.add_middleware(BodyLimitMiddleware)  # both inside CORS, so the page can read why an upload was refused
app.add_middleware(UploadGateMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_credentials=False,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type", "Authorization"],
)
app.add_middleware(SecurityHeadersMiddleware)
install_observability(app, METRICS)  # last added = outermost: it sees every request, refused ones too

app.include_router(api_router, prefix="/api")
app.include_router(soil_plan_router, prefix="/api")

STATIC_DIR = Path(__file__).resolve().parent / "app" / "static"


@app.get("/soil", include_in_schema=False)
def soil_page():
    """Demo page: photograph a soil report, get a fertilizer plan."""
    return FileResponse(STATIC_DIR / "soil.html")


@app.get("/health")
def health_check():
    return {"status": "OK", "service": "Agrimate ML"}

if __name__ == "__main__":
    import uvicorn
    port = int(os.getenv("PORT", 8000))
    uvicorn.run("main:app", host="0.0.0.0", port=port, reload=True)
