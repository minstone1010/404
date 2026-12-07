# KORAIL VOC 업무 자동화 시스템

민원 엑셀을 등록하면 로컬 AI가 고객 요청을 요약하고 분류와 처리부서를 제안합니다. 담당자는 검토함에서 제안값을 확인하고 최종 승인합니다. 승인된 민원은 부서별 확정 엑셀로 내려받을 수 있고, 통계·보고서에서 민원 추이와 월간 비교 보고서를 확인할 수 있습니다.

[사용 방법](#사용-방법) · [엑셀 양식](#엑셀-양식) · [통계 및 월간 보고서](#통계-및-월간-보고서) · [Ubuntu 실행](#ubuntu-실행) · [VM 외부 접속](#vm-외부-접속) · [여러 사용자 사용](#여러-사용자-사용) · [데이터와 설정](#데이터와-설정) · [문제 해결](#문제-해결) · [개발 및 검증](#개발-및-검증)

## 사용 방법

서버가 실행 중이면 [기본 화면](http://localhost:5173/)을 엽니다. 원격 Ubuntu에 VS Code로 연결한 경우 **포트** 탭에서 `5173`을 전달한 뒤 브라우저에서 엽니다.

VM의 웹 공개 기능을 사용하는 경우 [VM 외부 접속](#vm-외부-접속) 절차에 따라 접속합니다. 현재 앱에는 계정별 로그인과 데이터 분리가 없으며, 같은 앱에 접속한 사용자는 자료를 공유합니다.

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

월간 보고서는 **통계·보고서 → 보고서 만들기**에서 엽니다.

- **기준 기간**은 기본적으로 직전 완료 월입니다. **비교 기간**은 전년 같은 달, 전월, 직접 선택한 과거 월, 또는 비교 없음 중에서 선택합니다. 진행 중인 달은 한국시간 집계 시점까지 잠정 집계하며 비교 월도 같은 시점까지 비교합니다.
- **집계 자료**에서 등록 민원만 보거나 과거 참고 자료를 포함한 시연 결과를 볼 수 있습니다. 보고서의 접수 건수에는 등록과 참고 자료의 내역이 나뉘어 표시됩니다. **1차 원인별·처리부서별 건수는 승인된 민원만** 집계합니다. 비교 자료가 없으면 증감률을 표시하지 않습니다.
- **들어갈 항목**에서 요약, 민원 주제별 증감, 1차 원인, 처리부서, 반복 민원과 제안을 고를 수 있습니다. 보고서가 열리면 서버가 수치와 표를 먼저 채우고, Qwen3가 자동으로 강조할 집계 사실과 점검 제안을 고릅니다. 기간이나 집계 자료를 바꾸면 자동으로 다시 작성합니다. 모델 초안을 불러오지 못해도 집계와 기본 요약은 볼 수 있습니다.
- **Excel로 저장**은 보고서를 엑셀 파일로 내려받습니다. **PDF로 만들기**는 미리보기 본문을 브라우저 인쇄 화면으로 보냅니다. 인쇄 대상에서 **PDF로 저장**을 선택합니다.

## Ubuntu 실행

현재 로컬 체크아웃의 경로는 `~/KORAIL_VOC`입니다. 아래 명령은 저장소 루트에서 실행합니다. 개발 환경은 Python 3.11 이상, Node.js 20.19 이상(20 계열) 또는 22.12 이상을 사용합니다. 아래 vLLM 실행 설정은 CUDA를 사용할 수 있는 NVIDIA GPU 환경 기준입니다.

```bash
cd ~/KORAIL_VOC
```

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

로컬 접속 또는 VS Code 포트 전달용으로 실행합니다.

```bash
npm run dev -- --host 127.0.0.1 --port 5173 --strictPort
```

이 명령은 수신 주소를 VM 내부로 제한하고 포트를 `5173`으로 고정합니다. 외부 주소로 접속하려면 [VM 외부 접속](#vm-외부-접속)의 명령으로 실행합니다.

| 주소 | 용도 |
| --- | --- |
| [http://localhost:5173](http://localhost:5173) | 웹 화면. Vite가 `/api` 요청을 FastAPI로 전달합니다. |
| [http://localhost:5173/api/health](http://localhost:5173/api/health) | 웹을 통한 API 연결과 모델 설정을 확인합니다. |
| [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs) | FastAPI의 자동 생성 API 문서입니다. |
| [http://127.0.0.1:8001/v1/models](http://127.0.0.1:8001/v1/models) | vLLM이 로드한 모델 목록입니다. |

UI와 API를 함께 쓰려면 위 웹 주소로 접속합니다. `index.html`을 직접 열거나 HTML 빌드 결과만 배포하면 연결할 API가 별도로 필요합니다.

## VM 외부 접속

아래 절차는 제공된 VM 매뉴얼에 따라 Vite 개발 서버로 웹 배포를 테스트하는 방법입니다. 현재 설정된 외부 주소는 [https://lim-bmw55368.apps.dauai.org/](https://lim-bmw55368.apps.dauai.org/)입니다. VM의 웹 프록시가 서버의 `5173` 포트로 요청을 전달하고, Vite가 `/api` 요청을 같은 VM의 FastAPI로 전달합니다.

| 구성 | 수신 주소 | 역할 |
| --- | --- | --- |
| 웹 화면 · Vite | `0.0.0.0:5173` | VM 웹 프록시가 연결하는 포트 |
| 업무 API · FastAPI | `127.0.0.1:8000` | Vite가 `/api` 요청을 전달하는 대상 |
| AI 추론 · vLLM | `127.0.0.1:8001` | FastAPI가 분석을 요청하는 모델 서버 |

1. [서버 실행](#서버-실행)의 Qwen3 추론 서버와 FastAPI를 실행합니다. 업무 자료에 접근을 제한하려면 아래의 공통 검토자 토큰을 설정합니다.
2. 기존 웹 서버가 실행 중이면 해당 서버를 종료합니다. 같은 포트로 중복 실행하지 않습니다.
3. 저장소 루트에서 웹 화면을 실행합니다.

   ```bash
   __VITE_ADDITIONAL_SERVER_ALLOWED_HOSTS=lim-bmw55368.apps.dauai.org \
     npm run dev -- --host 0.0.0.0 --port 5173 --strictPort
   ```

4. VM 상세보기의 **앱 → 웹 → 포트**에 `5173`을 입력하고 저장합니다. 매뉴얼의 `8000`은 파이썬 예제 서버의 포트이며, 이 프로젝트에서 웹 화면을 공개할 포트는 `5173`입니다.
5. 브라우저에서 외부 주소를 엽니다. 아래 명령에서 웹이 `200`을 반환하고 `/api/health` 응답의 `status`가 `ok`이면 외부 웹에서 FastAPI까지 연결된 상태입니다. 토큰 설정 여부는 같은 응답의 `authentication`으로 확인합니다.

   ```bash
   curl -I https://lim-bmw55368.apps.dauai.org/
   curl -fsS https://lim-bmw55368.apps.dauai.org/api/health
   ```

실행 명령의 환경 변수는 Vite에 외부 호스트를 허용합니다. 다른 VM에서 실행할 때는 해당 VM의 호스트 이름으로 바꿉니다. [vite.config.ts](vite.config.ts)에 같은 수신 주소·포트·허용 호스트를 이미 설정한 VM에서는 `npm run dev`로도 실행할 수 있습니다.

### 백그라운드 실행과 재시작

웹 서버가 실행 중이지 않은 상태에서 저장소 루트에서 실행합니다.

```bash
export __VITE_ADDITIONAL_SERVER_ALLOWED_HOSTS=lim-bmw55368.apps.dauai.org
nohup npm run dev -- --host 0.0.0.0 --port 5173 --strictPort > ~/korail-vite.log 2>&1 &
```

로그와 포트 사용 상태를 확인합니다.

```bash
tail -n 50 ~/korail-vite.log
ss -ltnp 'sport = :5173'
```

`Port 5173 is already in use`가 나오면 위 명령에 표시된 PID와 실행 프로그램을 확인합니다. 기존 KORAIL VOC의 Vite가 실행 중이면 그 프로세스에 `SIGTERM`을 보내 정상 종료한 뒤 다시 실행합니다. 터미널에서 직접 실행 중인 서버는 해당 터미널에서 `Ctrl+C`로 종료합니다. `python3 -m http.server 5173`을 추가로 실행하면 같은 포트를 두고 충돌하며, 이 프로젝트의 API 프록시도 제공하지 않습니다.

`nohup`은 터미널 연결 종료 후 실행을 유지하기 위한 설정입니다. VM 재부팅 시 자동 시작과 장애 시 자동 재시작은 별도 서비스 관리 설정이 필요합니다. FastAPI와 vLLM의 실행 상태도 각각 유지해야 합니다.

### 공통 검토자 토큰

`VOC_REVIEW_TOKEN`을 설정하면 자료 조회·등록·수정 등 보호된 API에 공통 토큰이 필요합니다. API를 실행할 터미널에서 충분히 긴 임의의 비밀값을 입력하고, [FastAPI 실행 명령](#서버-실행)으로 API를 시작합니다. 이미 실행 중이면 기존 API를 정상 종료한 뒤 같은 데이터·모델 설정으로 다시 실행해야 합니다.

```bash
read -rsp '사용할 검토자 토큰: ' VOC_REVIEW_TOKEN
export VOC_REVIEW_TOKEN
```

각 사용자는 웹 화면의 **새 민원 분석 → 참고 자료·검토자 연결 설정 → 검토자 토큰**에 같은 값을 입력하고 **연결 확인**을 누릅니다. 토큰은 브라우저 탭의 `sessionStorage`에 저장됩니다.

`/api/health`의 `authentication` 값이 `token`이면 토큰 인증이 설정된 상태입니다. `local-only`이면 앱의 토큰 검사가 꺼진 상태이며, 이 이름이 외부 접속을 차단한다는 뜻은 아닙니다. 별도 플랫폼 접근 제한이 없다면 외부 접속자는 보호된 API도 토큰 없이 사용할 수 있습니다. 상태 확인 API와 분류표 API는 토큰 없이 응답합니다.

## 여러 사용자 사용

### 현재 동작

여러 사용자가 같은 주소에 접속할 수 있지만, 현재는 하나의 공용 작업 공간입니다. 계정별 로그인, 개인 저장 공간, 사용자별 권한은 구현되어 있지 않습니다.

| 항목 | 현재 동작 |
| --- | --- |
| 업로드·분석·검토 | 같은 `VOC_DATA_DIR`의 자료를 모든 사용자가 공유합니다. |
| 참고 자료·통계·내려받기 | 공용 저장소의 자료를 기준으로 처리합니다. |
| 수정·승인·초기화 | 다른 사용자에게도 영향을 줍니다. 초기화는 공용 검토함과 업로드 원본을 대상으로 합니다. |
| 동시 수정 | 검토 버전을 검사하고, 오래된 버전으로 수정하면 충돌을 반환합니다. 최신 자료를 다시 읽고 작업해야 합니다. |
| 분석 처리 | 파일별 분석 작업을 대기열에서 순서대로 실행합니다. 한 작업 안의 민원은 `VOC_ANALYSIS_CONCURRENCY`만큼 병렬 처리합니다. |
| 사용자 식별 | 공통 토큰 사용 시에도 같은 검토자로 기록합니다. 개인별 처리 이력을 구분하지 않습니다. |

실행 예시의 `VOC_ANALYSIS_CONCURRENCY=4`는 민원 4건을 병렬 처리하는 설정이며, 접속 가능한 사용자가 4명이라는 뜻은 아닙니다. 동시 사용 가능 인원은 별도 부하 시험으로 확인해야 합니다. 공통 토큰은 접근을 제한하는 기능이며, 사용자마다 자료를 분리하지 않습니다.

### 사용자별 독립 운영 시 필요한 변경

같은 VM에서 앱을 여러 개 실행하려면 인스턴스별로 웹·API 포트, `VOC_API_TARGET`, `VOC_DATA_DIR`, 토큰과 외부 접속 경로를 나누어야 합니다. AI 추론 서버는 공유할 수 있지만 GPU 자원과 처리 성능은 함께 사용합니다. VM 매뉴얼에서는 웹 포트 하나를 연결하는 화면만 확인되므로, 추가 주소나 포트 연결 지원 여부는 플랫폼에서 확인해야 합니다.

하나의 주소와 현재 포트 구성을 유지하면서 사용자별로 독립적으로 사용하려면 다음 변경이 필요합니다. 아래 항목은 향후 구현 범위입니다.

- 계정 인증, 로그인 유지와 로그아웃을 추가합니다.
- 인증된 사용자에 따라 파일·DB·검색 자료를 분리하고, 모든 API에서 접근 권한을 검사합니다.
- 백그라운드 분석 작업과 중단 요청도 해당 사용자의 저장소와 작업에 연결합니다.
- 검토·승인·참고 자료·통계·내려받기·초기화를 사용자 범위로 제한합니다.
- 기존 공용 자료의 소유자를 정하고, 다른 계정의 자료에 접근할 수 없는지 검증합니다.

현재 `VOC_DATA_DIR`는 앱 시작 시 정하는 공용 경로입니다. 로그인 화면을 추가하거나 실행 중 이 환경 변수만 바꾸어서는 사용자별로 분리되지 않습니다. 계정별 저장소를 선택하는 백엔드 구조 변경이 필요합니다.

## 데이터와 설정

- **저장 위치** · `VOC_DATA_DIR` 아래 `uploads/`에는 업로드 원본, `voc.sqlite3`에는 원본 인덱스·분석 회차·참고 사례, `review.sqlite3`에는 검토값·승인 확정본·처리 이력을 보관합니다. `var/`는 Git에서 제외됩니다.
- **개인정보 처리** · 로컬 마스킹 모델이 제목·질문·답변 등의 저장용 화면 값을 가립니다. 원본 엑셀은 보관하며, 민원 분석의 원본 제목·질문은 설정된 Qwen 추론 서버에 들어갑니다. 월간 보고서의 Qwen 요청에는 서버에서 집계한 사실만 전달합니다.
- **분석과 승인** · Qwen3는 요약과 고객 여정 단계·구분·1차 원인·2차 원인·발생 장소 1·발생 장소 2·비고의 초안을 만들고 처리부서를 제안합니다. 다국어 MiniLM의 과거 유사 사례는 처리부서 검토 사유에 쓰입니다. 최종값은 담당자 승인으로 확정합니다. 재분석은 새 회차로 저장되며, 사람이 이미 검토한 민원은 상세의 **새 분석 회차 적용**을 사용할 수 있습니다.
- **검토함 초기화** · 현재 데이터 폴더의 등록·분석·검토·승인·발송 이력과 업로드 원본을 삭제합니다. 엑셀에서 등록한 참고 사례는 유지됩니다. 기존 이력을 보존할 시험은 별도 데이터 폴더에서 진행합니다.

| 환경 변수 | 용도 |
| --- | --- |
| `VOC_DATA_DIR` | 앱 인스턴스의 공용 데이터 폴더. 지정하지 않으면 저장소의 `var/`를 씁니다. 시작 시 적용하며 사용자별로 자동 분리하지 않습니다. |
| `QWEN_BASE_URL`, `QWEN_MODEL` | 추론 서버 주소와 모델 ID. 로컬 기본 모델은 `Qwen/Qwen3-8B`입니다. |
| `VOC_ANALYSIS_CONCURRENCY` | 한 배치에서 동시에 처리하는 민원 수입니다. 범위는 1~16이며 접속 사용자 수 제한이 아닙니다. |
| `VOC_MASKING_MODE`, `VOC_MASKING_DEVICE` | 기본 마스킹 모드는 `local`입니다. 장치는 필요시 `cpu` 또는 `cuda:0`처럼 지정합니다. `rules`는 규칙 기반 개발·테스트 모드입니다. |
| `MINILM_MODEL` | 유사 사례 검색 모델. 기본값은 `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2`입니다. |
| `VOC_API_TARGET` | Vite가 요청을 보낼 API 주소. 기본값은 `http://127.0.0.1:8000`입니다. |
| `VOC_REVIEW_TOKEN` | 공통 검토자 토큰. 설정하면 보호된 API에 `X-Review-Token`이 필요합니다. 화면에서는 **참고 자료·검토자 연결 설정**에 토큰을 입력하고 **연결 확인**을 누릅니다. 개인 계정이나 데이터 분리 기능은 아닙니다. |
| `VOC_ENABLE_MAIL` | `1`일 때 별도의 SMTP 발송 API를 사용할 수 있습니다. 기본값과 위 실행 예시는 비활성 상태이며, 웹의 **발송 시연**은 실제 전송과 연결되지 않습니다. |

## 문제 해결

| 증상 | 확인할 내용 |
| --- | --- |
| `Port 5173 is already in use` | `ss -ltnp 'sport = :5173'`로 기존 서버를 확인합니다. 해당 프로젝트의 Vite를 정상 종료하고 재실행합니다. VM 연결 포트와 맞춰야 하므로 임의의 다른 포트로 바꾸지 않습니다. |
| 외부 주소에서 `503` 또는 `the machine behind this app is not reachable` | VM의 연결 포트가 `5173`인지, Vite가 `0.0.0.0:5173`에서 실행 중인지 확인합니다. 내부 웹이 정상이어도 계속 실패하면 플랫폼의 VM 연결 상태를 확인합니다. |
| `Blocked request. This host ... is not allowed` | 외부 접속 명령의 `__VITE_ADDITIONAL_SERVER_ALLOWED_HOSTS`가 접속 주소의 호스트 이름과 일치하는지 확인합니다. |
| 외부 웹은 열리지만 `/api/health`에서 `502`·`503`·`504` 응답 | FastAPI가 `127.0.0.1:8000`에서 실행 중인지, Vite의 `VOC_API_TARGET`이 올바른지 확인합니다. |
| `401` 또는 검토자 토큰 오류 | 화면에 입력한 토큰과 API의 `VOC_REVIEW_TOKEN`이 일치하는지 확인하고 **연결 확인**을 누릅니다. |
| 다른 사용자가 올린 파일도 보임 | 현재 공용 저장소를 사용하는 정상 동작입니다. 사용자별 독립 운영에는 계정 인증과 데이터 분리가 필요합니다. |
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
