"""AI 없이 검토 API만 켜는 개발용 서버.

실행:  python -m backend.review.dev_app
주소:  http://127.0.0.1:8001/docs  (API를 버튼으로 눌러 볼 수 있는 화면)

진짜 서버(python -m backend)에도 같은 API가 붙어 있으므로,
여기서 되는 것은 진짜 서버에서도 같은 주소로 동작한다.
"""
import os

import uvicorn
from fastapi import FastAPI

from backend.review.api import router

app = FastAPI(title="VOC 검토 API (개발용, AI 없음)")
app.include_router(router)


@app.get("/")
def home():
    return {"message": "검토 API 개발 서버입니다. /docs 에서 API를 확인하세요."}


if __name__ == "__main__":
    port = int(os.getenv("REVIEW_DEV_PORT", "8001"))
    print(f"검토 API 개발 서버 | http://127.0.0.1:{port}/docs | AI 없음")
    uvicorn.run(app, host="127.0.0.1", port=port)
