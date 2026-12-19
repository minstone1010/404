"""Serve the built React app and FastAPI on a single port."""
import os
from pathlib import Path

from fastapi.staticfiles import StaticFiles

from .main import app

if not os.environ.get("VOC_REVIEW_TOKEN") and os.getenv("VOC_PUBLIC_DEMO") != "1":
    raise RuntimeError("공개 웹 서버에는 VOC_REVIEW_TOKEN 설정이 필요합니다.")

app.mount("/", StaticFiles(directory=Path(__file__).resolve().parents[1] / "dist", html=True))
