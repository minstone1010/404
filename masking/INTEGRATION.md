# VOC 프로젝트 연동

가져온 원본: https://github.com/minstone1010/404/tree/90a9515e4021798cf63a2f1d1456113838f14d0d/masking

`backend/masking.py`가 웹 서버의 단일 마스킹 진입점입니다. 기존
`backend.excel.mask_text`, `mask_record` 호출도 이 파일로 연결됩니다.
업로드의 저장용 투영값, 유사 사례, 분석 요약의 기존 마스킹 경로에 적용됩니다.
원본 엑셀과 명시적인 원문 조회 기능은 유지됩니다. 이미 저장한 투영값이나
승인 스냅샷은 자동으로 다시 마스킹하지 않습니다.

## 실행

프로젝트 루트에서 실행합니다. 모델 두 개는 프로세스에서 처음 필요한 때
한 번만 적재합니다. 기본 모드는 `local`이며 CUDA가 있으면 GPU를 사용합니다.

```bash
python -m pip install -e '.[models]'
python masking/setup_weights.py
python masking/setup_weights.py --check-only
python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

`VOC_MASKING_DEVICE=cpu` 또는 `VOC_MASKING_DEVICE=cuda:0`으로 장치를 지정할 수 있습니다.
가중치는 두 개 합계 약 2.67GB이며 Git에서 제외합니다. 코드·설정·토크나이저와
같은 `masking/` 경로에 설치해야 합니다. 패키지를 다른 위치에 설치한 경우에도
해당 위치에서 `setup_weights.py`로 별도로 가중치를 설치해야 합니다.

모델이 없거나 추론에 실패하면 업로드는 503을 반환합니다. 원문을 마스킹 결과로
반환하거나 자동으로 규칙 모드로 전환하지 않습니다. 개발·단위 테스트에서 기존
정규식만 명시적으로 사용하려면 `VOC_MASKING_MODE=rules`를 지정합니다.

```python
from backend.masking import mask_text, mask_record

masked = mask_text("이름: 홍길동, 전화: 010-1234-5678")
record = mask_record({"title": "문의", "question": "이름: 홍길동", "answer": "", "handler": ""})
```

## 원본 대비 조정

- Python 패키지에서도 불러올 수 있도록 상대 import와 `__init__.py`를 추가했습니다.
- BERT 로더의 `local_files_only=True`를 유지하고, 다른 모델의 다운로드 설정에
  영향을 주던 `engine.py`의 프로세스 전체 오프라인 환경변수 설정은 제거했습니다.
- 기존 CUDA 실행에 더해 장치 선택을 지원합니다. CPU에서는 float32를 유지합니다.
- 이름·주소 등 탐지 임계값과 이름 경계 보정은 원본 설정을 사용합니다.
- 서버의 동시 요청은 하나의 모델 인스턴스를 공유하며 추론을 직렬화합니다.
- 기존 연락처·이메일·번호 정규식과 처리자 필드 가림도 함께 적용합니다.
- 마스킹 결과는 승인 전 사람이 확인합니다.

모델 출처와 적용 조건은 [MODEL_SOURCES.md](MODEL_SOURCES.md),
[THIRD_PARTY_MODEL_CARD.md](THIRD_PARTY_MODEL_CARD.md)를 참고하세요.
