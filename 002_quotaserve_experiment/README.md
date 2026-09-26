# QuotaServe 혼합 워크로드 실험

Chat과 Agent 요청을 같은 vLLM 인스턴스에 함께 보내고 애플리케이션별 prefix cache hit, TTFT, 처리량을 측정한다. 1차 실험은 **혼합 시나리오**에서 global LRU와 QuotaServe를 비교한다.

## 디렉터리 구조

아래 명령은 Ubuntu EC2에 `ubuntu` 사용자로 접속했고, 두 저장소가 `/home/ubuntu` 아래에 나란히 있다고 가정한다. `workloads/`는 `--prepare` 이후, `results/`는 실험 실행 이후에 생성된다. 결과 파일은 실험이 완료된 상태를 나타낸다.

```text
/home/ubuntu/
├── JJ-distributed-LLM-inference/
│   ├── 001_workload_analysis/
│   └── 002_quotaserve_experiment/
│       ├── README.md
│       ├── config.yaml
│       ├── run.sh
│       ├── runner.py
│       ├── scripts/
│       │   ├── workload.py
│       │   ├── benchmark.py
│       │   └── summary.py
│       ├── workloads/
│       │   └── tokenized_workloads.jsonl
│       └── results/
│           ├── lru/
│           │   └── chat_agent/
│           │       └── <UTC 실행 시각>/
│           │           ├── manifest.json
│           │           ├── requests.jsonl
│           │           └── summary.json
│           └── quotaserve/
│               └── chat_agent/
│                   └── <UTC 실행 시각>/
│                       ├── manifest.json
│                       ├── requests.jsonl
│                       └── summary.json
└── vllm/
```

## 실행 단계

1. `scripts/workload.py`: 원본 ShareGPT·Terminal-Bench를 로드하고 001의 정규화·토큰화 로직으로 **002 전용** 워크로드를 생성한다.
2. `scripts/benchmark.py`: 세션 도착 시각을 만들고 vLLM에 요청을 보낸다.
3. `scripts/summary.py`: 요청별 측정값을 전체 및 앱별로 집계한다.
4. `runner.py`: 위 단계를 실행하고 결과 파일을 저장한다. `run.sh`는 실행 진입점이다.

001의 `tokenized_workloads.jsonl`은 읽지 않는다. `--prepare`는 원본 데이터에서 002의 `workloads/tokenized_workloads.jsonl`을 새로 만든다. **두 정책을 비교할 때는 `--prepare`를 한 번만 실행**하고 같은 파일을 사용한다. 출력 파일과 실험 결과는 저장소 루트의 `.gitignore`에서 제외한다.

## 워크로드 및 측정 기준

[`config.yaml`](config.yaml)은 001과 같은 샘플링 조건을 사용한다. Chat 1,000개와 Agent 1,000개 요청을 각각 100개 세션으로 만든다. Chat·Agent 세션 시작은 독립적인 Poisson 도착이며 앱별 명목 부하는 2.5 QPS, 합계는 5 QPS다. 같은 세션의 다음 요청은 이전 응답 완료 후 Chat 20초, Agent 1초 뒤에 전송한다.

각 요청의 `max_tokens`는 원본 답변의 `output_token_len`을 사용하고 `ignore_eos=true`로 해당 길이만큼 생성하도록 요청한다. 다음 단계의 문맥은 생성된 답변이 아니라 원본 trajectory에 저장된 문맥이다. `vllm_xargs.application_id`는 `chat` 또는 `agent`이며, vLLM 서버가 앱별 `cache_salt`를 유도한다. 002 클라이언트는 `cache_salt`를 보내지 않는다.

`requests.jsonl`에는 요청별 성공 상태, prompt·completion·cached token 수, 첫 출력 토큰까지의 시간(TTFT), 전체 응답 시간(E2E), 동시성 대기 시간과 전송·완료 시각을 기록한다. `summary.json`에는 앱별 성공·실패 수, 처리량, token 가중 cache hit rate(`Σcached / Σprompt`), 요청별 hit rate·TTFT·E2E의 평균과 p50/p95/p99를 기록한다. 001의 첫 SSE 청크 기준 TTFT와는 측정 기준이 다르다.

같은 워크로드 파일과 시드를 사용하면 세션 시작 시각은 정책 간 동일하다. 다음 단계는 앞선 응답 완료 후 전송하므로 실제 전송 시각과 전체 처리량은 정책 성능에 따라 달라질 수 있다. `manifest.json`의 워크로드 SHA-256으로 두 실행의 입력이 같은지 확인한다.

## 실행 방법

### 1. 클라이언트 환경 준비

JJ 저장소에서 의존성을 설치한다. 원본 데이터 로드와 모델 토크나이저에 Hugging Face 접속이 필요하다.

```bash
cd /home/ubuntu/JJ-distributed-LLM-inference
uv venv --python 3.12 .venv
source .venv/bin/activate
uv pip install -r requirements.txt
```

새 터미널에서 명령을 실행할 때도 해당 저장소의 `.venv`를 활성화한다. `run.sh`는 JJ의 `.venv`를 직접 활성화한다.

`meta-llama/Llama-3.2-3B-Instruct`에 접근 권한이 있는 Hugging Face 계정으로 인증한다. 모델 페이지에서 접근 요청이 아직 승인되지 않았다면 먼저 완료해야 한다.

```bash
hf auth login
hf auth whoami
```

### 2. 워크로드 생성

```bash
cd /home/ubuntu/JJ-distributed-LLM-inference
source .venv/bin/activate
python 002_quotaserve_experiment/runner.py --prepare
python 002_quotaserve_experiment/runner.py --scenario chat_agent --policy lru --dry-run
```

`--prepare`는 원본 데이터 로드 → 정규화 → 토큰화 → 002의 워크로드 파일 저장 순서로 실행하며, 기존 002 워크로드가 있으면 새 생성이 끝난 뒤 교체한다. `--dry-run`은 세션 수와 스케줄만 확인하고 서버 요청이나 결과 파일을 만들지 않는다.

### 3. vLLM 서버 시작

별도 터미널에서 **형제 디렉터리**의 vLLM을 실행한다. 서버 실행 옵션은 아래 명령에서 관리한다.

```bash
cd /home/ubuntu/vllm
source .venv/bin/activate
EVICTION_POLICY=lru vllm serve meta-llama/Llama-3.2-3B-Instruct \
  --host 127.0.0.1 \
  --port 8000 \
  --enable-prefix-caching \
  --enable-prompt-tokens-details \
  --max-model-len 8192 \
  --max-num-seqs 32 \
  --gpu-memory-utilization 0.6
```

`config.yaml`은 워크로드와 클라이언트 요청 설정만 담는다. 서버 모델은 `tokenizer.name`과, 주소·포트는 `client.url`과 맞춰야 한다. `--enable-prompt-tokens-details`가 빠지면 cached token이 0으로 기록될 수 있어 cache hit 결과를 해석할 수 없다. 정책 조건 사이에는 서버를 재시작해 prefix cache를 비운다.

### 4. LRU 측정

JJ 클라이언트 터미널에서 현재 서버가 global LRU로 동작함을 확인하고 실행한다.

```bash
cd /home/ubuntu/JJ-distributed-LLM-inference
source .venv/bin/activate
./002_quotaserve_experiment/run.sh \
  --scenario chat_agent \
  --policy lru \
  --server-revision "$(git -C ../vllm rev-parse HEAD)"
```

### 5. QuotaServe 측정

3절의 서버를 종료하고, **같은 서버 명령의 `EVICTION_POLICY=lru`를 `EVICTION_POLICY=quotaserve`로 바꿔** 다시 시작한다. 모델과 나머지 서버 옵션은 LRU 조건과 같게 유지한다.

```bash
cd /home/ubuntu/JJ-distributed-LLM-inference
source .venv/bin/activate
./002_quotaserve_experiment/run.sh \
  --scenario chat_agent \
  --policy quotaserve \
  --server-revision "$(git -C ../vllm rev-parse HEAD)"
```

`--policy`는 결과 디렉터리와 manifest에 쓰는 **라벨**이며 서버 정책을 바꾸지 않는다. 실제 회수 정책은 서버의 `EVICTION_POLICY`로 선택한다.

## 결과 확인

결과는 `002_quotaserve_experiment/results/<policy>/chat_agent/<UTC 실행 시각>/` 아래에 저장된다. `requests.jsonl`은 요청이 끝날 때마다 기록된다. `run.sh`는 실험이 끝나면 서버의 `/metrics`를 읽어 선택 경로별 누적 회수 횟수를 `summary.json`의 `cached_block_evictions`에 저장한다. 기본 LRU와 QuotaServe의 global LRU fallback은 `lru`, QuotaServe의 quota 선택은 `quotaserve`로 기록된다. 다른 정책의 이름도 같은 방식으로 저장된다. 빈 uncached block 할당과 외부 KV connector의 강제 삭제는 세지 않는다. 서버를 재사용하면 카운터에 이전 실행도 포함되므로 실험마다 서버를 재시작한다. 모든 요청이 성공하면 `manifest.json`의 `status`는 `complete`, 요청 실패가 있으면 `complete_with_errors`이며 종료 코드는 1이다. 중단된 실행은 요청별 파일만 남을 수 있다.

두 결과의 `manifest.json`에서 `workload_sha256`, `config`, `server_revision`, 완료 상태를 확인한다. `summary.json`의 `by_workload.chat`과 `by_workload.agent`에서 `token_weighted_cache_hit_rate`, `ttft_ms.p95`, `e2e_ms.p95`, `throughput_requests_per_second`, `failed`를 비교한다. 설정 QPS는 세션 시작률로 환산한 명목값이며 실제 처리량은 summary에 기록된다.
