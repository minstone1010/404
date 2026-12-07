# KORAIL VOC 업무 자동화 시스템

민원 엑셀을 등록하면 로컬 AI가 고객 요청을 요약하고 분류와 처리부서를 제안합니다. 담당자는 검토함에서 제안값을 확인하고 최종 승인합니다. 승인된 민원은 부서별 확정 엑셀로 내려받을 수 있고, 통계·보고서에서 민원 추이와 월간 비교 보고서를 확인할 수 있습니다.

[사용 방법](#사용-방법) · [엑셀 양식](#엑셀-양식) · [통계 및 월간 보고서](#통계-및-월간-보고서) · [Ubuntu 실행](#ubuntu-실행) · [데이터와 설정](#데이터와-설정) · [문제 해결](#문제-해결) · [개발 및 검증](#개발-및-검증)

## 사용 방법

서버가 실행 중이면 [기본 화면](http://localhost:5173/)을 엽니다. 원격 Ubuntu에 VS Code로 연결한 경우 **포트** 탭에서 `5173`을 전달한 뒤 브라우저에서 엽니다.

1. **새 민원 분석**에서 엑셀을 추가하고 **등록 및 분석 시작**을 누릅니다. 여러 파일을 올릴 수 있으며, 선택한 파일만 등록·분석합니다.
2. **AI 분석 진행 상황**에서 파일별 성공·실패 건수를 확인합니다. **입력 오류**는 원본 행을 확인하고, **분석 오류**는 개별 민원에 대한 추론 오류를 확인합니다. **분석 중단**을 누르면 진행 중인 건을 저장한 뒤 중단합니다. 중단된 파일은 **이 파일 다시 분석**에서 다시 요청할 수 있습니다.
3. **검토함**에는 등록된 전체 민원이 표시됩니다. 접수번호와 제목·요약 옆에서 **1차 원인, 2차 원인, 발생 장소 1, 발생 장소 2, 처리부서**를 확인하고 수정할 수 있습니다. 제목을 누르면 개인정보를 가린 질문과 분류 8개의 AI 최초값·현재 값·확인 사유를 볼 수 있습니다.
4. 검토함 맨 오른쪽의 **확인할 부분** 열에는 확인이 필요한 항목 이름이 주황색으로 표시됩니다. 확인 항목이 없으면 회색 **없음**, 담당자가 승인하면 초록색 **승인 완료**가 표시됩니다. 확인이 필요한 민원은 **추가 확인 필요** 탭에서 모아 볼 수 있습니다. 값을 고치거나 상세 화면에서 **현재 값 확인**을 누릅니다. **없음**인 민원도 승인해야 최종 확정됩니다.
5. 상세 화면에서 **승인 · 다음**을 누르거나 목록에서 여러 건을 선택해 **선택 민원 최종 승인**을 누릅니다. 판단을 미루려면 **보류**, 확정값을 고치려면 **승인 취소 · 재검토**를 사용합니다. 재검토로 전환하면 다시 승인하기 전까지 부서별 확정 엑셀 대상에서 빠집니다.
6. **부서별 엑셀 및 전송**에서 부서별 승인 건수를 확인하고 **엑셀 열어보기** 또는 **엑셀 내려받기**를 선택합니다. **메일 작성하기**에서는 수신자, 제목, 본문과 첨부 엑셀을 확인하고 **발송 시연**을 할 수 있습니다. 현재 웹 화면의 발송은 시연이며 실제 메일을 보내지 않습니다. 수정·승인·보류·재검토 기록은 **처리 이력**에서 확인합니다.

## 엑셀 양식

파일 형식은 `.xlsx`, 크기는 파일당 최대 30MB입니다. 제공받은 VOC 양식에서 다음 두 시트를 유지합니다.

| 시트 | 필요한 내용 |
| --- | --- |
| `시스템 양식` | 첫 행에 머리글을 둡니다. 필수 열은 `접수번호`, `접수일`, `제목`, `질문`입니다. |
| `분석 항목(수기)` | 제공받은 분류표의 항목명과 선택값을 유지합니다. 서버는 [현재 분류 기준](config/voc_catalog.json)과 대조합니다. |

접수일을 읽을 수 없거나 질문이 비어 있는 행은 입력 오류로 기록되며 정상 행은 계속 처리합니다. 같은 등록 작업에서 접수번호와 내용이 같은 민원은 한 번만 분석합니다. 접수번호가 같고 내용이 다르면 충돌로 표시합니다.

과거 배정 자료는 **새 민원 분석 → 참고 자료·검토자 연결 설정 → 참고 자료 추가**에서 등록합니다. 이 경로로 추가한 엑셀은 유사 사례의 참고 자료로 쓰이며 검토함 접수 건수에 포함되지 않습니다. 같은 설정에 있는 **파일 등록 시 과거 배정을 참고 자료로 준비**를 끄면 새로 올리는 파일의 과거 배정을 참고 자료로 함께 저장하지 않습니다.

## 통계 및 월간 보고서

**민원 분석** 화면에는 한국시간 기준 최근 4개 완료 연도의 민원 추이, 유형별 건수와 비중, 전년 대비 증감, 반복 시기가 표시됩니다. 가장 가까운 반복 시기의 **대비할 일 보기**가 화면을 열 때 자동으로 표시됩니다. **이번 시기 알림 그만 보기**를 선택한 경우에는 배너의 버튼으로 다시 열 수 있습니다. 이 화면은 등록 자료와 참고 자료를 활용한 시연용 집계입니다. **엑셀로 내려받기**는 현재 조회 연도의 통계를 저장합니다.

월간 보고서는 **통계·보고서 → 보고서 만들기 →**에서 엽니다.

- **기준 기간**은 기본적으로 직전 완료 월입니다. **비교 기간**은 전년 같은 달, 전월, 직접 선택한 과거 월, 또는 비교 없음 중에서 선택합니다. 진행 중인 달은 한국시간 집계 시점까지 잠정 집계하며 비교 월도 같은 시점까지 비교합니다.
- **집계 자료**에서 등록 민원만 보거나 과거 참고 자료를 포함한 시연 결과를 볼 수 있습니다. 보고서의 접수 건수에는 등록과 참고 자료의 내역이 나뉘어 표시됩니다. **1차 원인별·처리부서별 건수는 승인된 민원만** 집계합니다. 비교 자료가 없으면 증감률을 표시하지 않습니다.
- **들어갈 항목**에서 요약, 민원 주제별 증감, 1차 원인, 처리부서, 반복 민원과 제안을 고를 수 있습니다. 보고서가 열리면 서버가 수치와 표를 먼저 채우고, Qwen3가 자동으로 강조할 집계 사실과 점검 제안을 고릅니다. 기간이나 집계 자료를 바꾸면 자동으로 다시 작성합니다. 모델 초안을 불러오지 못해도 집계와 기본 요약은 볼 수 있습니다.
- **Excel로 저장**은 보고서를 엑셀 파일로 내려받습니다. **PDF로 만들기**는 미리보기 본문을 브라우저 인쇄 화면으로 보냅니다. 인쇄 대상에서 **PDF로 저장**을 선택합니다.

## Ubuntu 실행

현재 로컬 체크아웃의 경로는 `~/KORAIL_VOC`입니다. 아래 명령은 저장소 루트에서 실행합니다. 개발 환경은 Python 3.11 이상, Node.js 20.19 이상(20 계열) 또는 22.12 이상을 사용합니다. 아래 vLLM 실행 설정은 CUDA를 사용할 수 있는 NVIDIA GPU 환경 기준입니다.

### 처음 설치

Miniforge 또는 Conda를 사용할 수 있는 환경에서 실행합니다. 기존 `voc-ai` 환경이 있으면 생성 단계를 건너뜁니다.

```bash
conda create -n voc-ai python=3.11 -y
conda activate voc-ai
python -m pip install -e '.[models,test]'
npm ci
python masking/setup_weights.py
python masking/setup_weights.py --check-only
```

vLLM은 별도 가상환경을 사용합니다. 아래 버전은 이 프로젝트의 실행 환경에서 확인한 조합입니다.

```bash
python -m venv ~/.venvs/voc-vllm
~/.venvs/voc-vllm/bin/python -m pip install --upgrade pip
~/.venvs/voc-vllm/bin/python -m pip install 'vllm==0.18.1' 'transformers==4.57.6'
```

첫 구동 때 모델을 받아야 한다면 아래 명령에서 `HF_HUB_OFFLINE=1`을 생략합니다. 마스킹 가중치 설치와 장치 설정은 [마스킹 연동 안내](masking/INTEGRATION.md)를 참고합니다.

### 서버 실행

**터미널 1 · Qwen3-8B 추론 서버**

```bash
HF_HUB_OFFLINE=1 ~/.venvs/voc-vllm/bin/python -m vllm.entrypoints.openai.api_server \
  --model Qwen/Qwen3-8B --host 127.0.0.1 --port 8001 --dtype bfloat16 \
  --gpu-memory-utilization 0.80 --max-model-len 8192 --max-num-seqs 8 \
  --max-num-batched-tokens 8192 --enable-prefix-caching \
  --generation-config vllm --structured-outputs-config '{"backend":"xgrammar"}'
```

모델을 불러온 뒤 `curl -fsS http://127.0.0.1:8001/v1/models`에서 `Qwen/Qwen3-8B`를 확인합니다.

**터미널 2 · FastAPI 서버**

```bash
source ~/miniforge3/etc/profile.d/conda.sh
conda activate voc-ai
export VOC_DATA_DIR="$PWD/var/beta-experiment-reset"
export QWEN_BASE_URL=http://127.0.0.1:8001/v1
export HF_HUB_OFFLINE=1
export VOC_ANALYSIS_CONCURRENCY=4
export VOC_ENABLE_MAIL=0
python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

`source` 경로는 Conda 설치 위치에 맞춥니다. 기존 로컬 시연 자료는 `var/beta-experiment-reset`에 있습니다. 빈 데이터로 시험하려면 `VOC_DATA_DIR`를 `"$PWD/var/first-run"`처럼 별도 경로로 바꿉니다. API는 단일 worker로 실행합니다.

**터미널 3 · 웹 화면**

```bash
npm run dev -- --host 127.0.0.1 --port 5173 --strictPort
```

| 주소 | 용도 |
| --- | --- |
| [http://localhost:5173](http://localhost:5173) | 웹 화면. Vite가 `/api` 요청을 FastAPI로 전달합니다. |
| [http://localhost:5173/api/health](http://localhost:5173/api/health) | 웹을 통한 API 연결과 모델 설정을 확인합니다. |
| [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs) | FastAPI의 자동 생성 API 문서입니다. |
| [http://127.0.0.1:8001/v1/models](http://127.0.0.1:8001/v1/models) | vLLM이 로드한 모델 목록입니다. |

UI와 API를 함께 쓰려면 위 웹 주소로 접속합니다. `index.html`을 직접 열거나 HTML 빌드 결과만 배포하면 연결할 API가 별도로 필요합니다.

## 데이터와 설정

- **저장 위치** · `VOC_DATA_DIR` 아래 `uploads/`에는 업로드 원본, `voc.sqlite3`에는 원본 인덱스·분석 회차·참고 사례, `review.sqlite3`에는 검토값·승인 확정본·처리 이력을 보관합니다. `var/`는 Git에서 제외됩니다.
- **개인정보 처리** · 로컬 마스킹 모델이 제목·질문·답변 등의 저장용 화면 값을 가립니다. 원본 엑셀은 보관하며, 민원 분석의 원본 제목·질문은 설정된 Qwen 추론 서버에 들어갑니다. 월간 보고서의 Qwen 요청에는 서버에서 집계한 사실만 전달합니다.
- **분석과 승인** · Qwen3는 요약과 고객 여정 단계·구분·1차 원인·2차 원인·발생 장소 1·발생 장소 2·비고의 초안을 만들고 처리부서를 제안합니다. 다국어 MiniLM의 과거 유사 사례는 처리부서 검토 사유에 쓰입니다. 최종값은 담당자 승인으로 확정합니다. 재분석은 새 회차로 저장되며, 사람이 이미 검토한 민원은 상세의 **새 분석 회차 적용**을 사용할 수 있습니다.
- **검토함 초기화** · 현재 데이터 폴더의 등록·분석·검토·승인·발송 이력과 업로드 원본을 삭제합니다. 엑셀에서 등록한 참고 사례는 유지됩니다. 기존 이력을 보존할 시험은 별도 데이터 폴더에서 진행합니다.

| 환경 변수 | 용도 |
| --- | --- |
| `VOC_DATA_DIR` | 데이터 폴더. 지정하지 않으면 저장소의 `var/`를 씁니다. |
| `QWEN_BASE_URL`, `QWEN_MODEL` | 추론 서버 주소와 모델 ID. 로컬 기본 모델은 `Qwen/Qwen3-8B`입니다. |
| `VOC_ANALYSIS_CONCURRENCY` | 한 배치에서 동시에 처리하는 민원 수입니다. |
| `VOC_MASKING_MODE`, `VOC_MASKING_DEVICE` | 기본 마스킹 모드는 `local`입니다. 장치는 필요시 `cpu` 또는 `cuda:0`처럼 지정합니다. `rules`는 규칙 기반 개발·테스트 모드입니다. |
| `MINILM_MODEL` | 유사 사례 검색 모델. 기본값은 `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2`입니다. |
| `VOC_API_TARGET` | Vite가 요청을 보낼 API 주소. 기본값은 `http://127.0.0.1:8000`입니다. |
| `VOC_REVIEW_TOKEN` | 설정하면 보호된 API에 `X-Review-Token`이 필요합니다. 화면에서는 **참고 자료·검토자 연결 설정**에 토큰을 입력하고 **연결 확인**을 누릅니다. |
| `VOC_ENABLE_MAIL` | `1`일 때 별도의 SMTP 발송 API를 사용할 수 있습니다. 기본값과 위 실행 예시는 비활성 상태이며, 웹의 **발송 시연**은 실제 전송과 연결되지 않습니다. |

## 문제 해결

| 증상 | 확인할 내용 |
| --- | --- |
| 화면이 API에 연결되지 않음 | `5173/api/health`와 FastAPI의 `8000` 포트를 확인합니다. 원격이라면 VS Code의 포트 전달 설정도 확인합니다. |
| 분석이나 월간 보고서 초안이 실패함 | vLLM의 `8001/v1/models`에 `Qwen/Qwen3-8B`가 표시되는지 확인합니다. |
| 엑셀을 등록할 수 없음 | 필수 시트와 머리글, 수기 분류표를 확인합니다. 마스킹 오류라면 `python masking/setup_weights.py --check-only`를 실행합니다. |
| 부서별 엑셀에 민원이 없음 | 검토함에서 **승인 완료** 여부와 최종 처리부서를 확인합니다. |
| 월간 보고서에 비교값이 없음 | 선택한 비교 월과 집계 자료의 범위를 확인합니다. 원인·부서 표에는 해당 월의 승인 민원이 필요합니다. |

## 개발 및 검증

| 영역 | 시작 파일 |
| --- | --- |
| 화면·라우팅 | [src/App.tsx](src/App.tsx), [src/pages/](src/pages/) |
| 엑셀 입력과 검토 API | [backend/main.py](backend/main.py), [backend/excel.py](backend/excel.py), [backend/review/service.py](backend/review/service.py) |
| 민원 분석·마스킹·유사 사례 | [backend/analysis.py](backend/analysis.py), [backend/masking.py](backend/masking.py), [backend/similarity.py](backend/similarity.py) |
| 통계와 월간 보고서 | [backend/stats.py](backend/stats.py), [backend/monthly_report.py](backend/monthly_report.py), [src/pages/MonthlyReportPage.tsx](src/pages/MonthlyReportPage.tsx) |
| 분류표·엑셀 출력 | [config/voc_catalog.json](config/voc_catalog.json), [src/lib/excel.ts](src/lib/excel.ts), [src/lib/monthlyReport.ts](src/lib/monthlyReport.ts) |

주요 API는 `/api/batches`(파일 등록·목록), `/api/batches/{batch_id}/analyze`(분석 요청), `/api/review/inbox`(검토 목록), `/api/review/approve`(승인), `/api/review/departments/{dept}/records`(부서별 확정값), `/api/stats/seasonal`(민원 분석), `/api/stats/monthly-report`(월간 집계), `/api/stats/monthly-report/draft`(Qwen3 보고서 초안)입니다. 메서드와 전체 요청 형식은 API 문서에서 볼 수 있습니다.

```bash
VOC_DATA_DIR="$(mktemp -d)" VOC_MASKING_MODE=rules python -m pytest -q
npm run build
npm run lint
```

`npm run build`는 `dist/`, `npm run build:single`은 공유용 단일 HTML인 `dist-single/index.html`을 생성합니다.
