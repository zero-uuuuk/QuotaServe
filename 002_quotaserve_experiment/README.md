# QuotaServe 8개 혼합 워크로드 실험

Chat과 Agent가 같은 vLLM 인스턴스를 사용하는 상황에서 global LRU와 QuotaServe를 비교한다. 요청 분포 2종과 앱별 prefix 재사용 조합 4종으로 **8개 워크로드**를 만들고, 두 정책에서 같은 파일을 사용한다.

## 디렉터리 구조

Ubuntu EC2에서 두 저장소가 `/home/ubuntu` 아래에 나란히 있는 구조다. 아래의 `<case>.jsonl`은 `--prepare` 후, 새 결과 디렉터리는 실험 후 생성된다.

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
│       │   ├── summary.py
│       │   └── metrics.py
│       ├── workloads/
│       │   └── <case>.jsonl
│       └── results/
│           ├── lru/
│           │   └── <case>/<UTC 시각>/
│           └── quotaserve/
│               └── <case>/<UTC 시각>/
└── vllm/
    └── .venv/
```

`<case>`는 아래 표의 `balanced_hh`부터 `agent_heavy_ll`까지의 이름이다. 각 실행 결과 디렉터리에는 `manifest.json`, `requests.jsonl`, `summary.json`이 들어간다.

## 실험 조건

| 케이스 | Chat / Agent 요청 수 | Chat / Agent 목표 QPS | Chat 재사용 | Agent 재사용 |
| --- | --- | --- | --- | --- |
| `balanced_hh` | 1,000 / 1,000 | 5 / 5 | 높음 | 높음 |
| `balanced_hl` | 1,000 / 1,000 | 5 / 5 | 높음 | 낮음 |
| `balanced_lh` | 1,000 / 1,000 | 5 / 5 | 낮음 | 높음 |
| `balanced_ll` | 1,000 / 1,000 | 5 / 5 | 낮음 | 낮음 |
| `agent_heavy_hh` | 610 / 1,390 | 3.05 / 6.95 | 높음 | 높음 |
| `agent_heavy_hl` | 610 / 1,390 | 3.05 / 6.95 | 높음 | 낮음 |
| `agent_heavy_lh` | 610 / 1,390 | 3.05 / 6.95 | 낮음 | 높음 |
| `agent_heavy_ll` | 610 / 1,390 | 3.05 / 6.95 | 낮음 | 낮음 |

모든 케이스에서 응답 완료 후 같은 세션의 다음 요청까지 **Chat 3초, Agent 1초** 기다린다. 세션 시작은 앱별 Poisson 도착이다. QPS는 목표 도착률이며 실제 처리량은 결과에서 확인한다.

## Prefix 재사용 조절과 워크로드 준비

`--prepare`는 원본 ShareGPT·Terminal-Bench를 한 번 로드하고 001의 로직으로 세션별 요청을 정규화한다. 현재 필터를 만족하는 Chat 1,000건과 Agent 1,390건을 만든 뒤, 각 요청의 첫 메시지 앞에 8자리 실험 문구를 넣는다. **높음**은 해당 앱의 모든 요청에 같은 문구를 사용하고, **낮음**은 세션별로 문구를 2턴마다 교체한다. 이후 토큰화하고, 같은 요청의 높음·낮음 변형이 같은 입력 토큰 길이인지 검증한다. 원본 답변의 출력 길이는 유지한다.

결과는 `workloads/<케이스>.jsonl` 8개 파일이다. 001의 결과 파일은 읽지 않는다. 낮음의 실제 cache hit 비율은 고정된 숫자가 아니므로 예비 실행으로 확인해야 한다. LRU와 QuotaServe는 **동일한 케이스 파일**을 사용한다. `vllm_xargs.application_id`는 `chat` 또는 `agent`이고, 클라이언트는 `cache_salt`를 보내지 않는다. 서버가 앱별 salt를 유도한다.

각 요청은 원본 `output_token_len`을 `max_tokens`로 사용하고 `ignore_eos=true`로 해당 길이까지 생성한다. 다음 단계의 문맥은 생성된 답변 대신 원본 trajectory에 저장된 문맥을 사용한다.

## 실행 방법

### 1. JJ 클라이언트 환경 준비

EC2에 `ubuntu` 사용자로 접속한 뒤 JJ 저장소에서 가상환경을 만든다. 원본 데이터와 모델 토크나이저에 접근하려면 Hugging Face 인증이 필요하다.

```bash
cd /home/ubuntu/JJ-distributed-LLM-inference
uv venv --python 3.12 .venv
source .venv/bin/activate
uv pip install -r requirements.txt
hf auth login
hf auth whoami
```

### 2. 워크로드 생성 및 스케줄 확인

JJ 저장소로 돌아와 **한 번만** 워크로드를 준비한다. `--dry-run`은 서버 없이 8개 케이스의 요청 수와 세션 시작 스케줄을 확인한다.

```bash
cd /home/ubuntu/JJ-distributed-LLM-inference
source .venv/bin/activate
./002_quotaserve_experiment/run.sh --prepare
./002_quotaserve_experiment/run.sh --dry-run
```

### 3. vLLM 서버 실행

먼저 vLLM 저장소에서 LRU 서버를 직접 실행한다. `VLLM_SERVER_DEV_MODE=1`은 케이스 사이에 prefix cache를 초기화하는 엔드포인트를 활성화한다.

```bash
cd /home/ubuntu/vllm
source .venv/bin/activate
VLLM_SERVER_DEV_MODE=1 EVICTION_POLICY=lru \
vllm serve meta-llama/Llama-3.2-3B-Instruct \
  --host 127.0.0.1 \
  --port 8000 \
  --enable-prefix-caching \
  --enable-prompt-tokens-details \
  --max-model-len 8192 \
  --max-num-seqs 32 \
  --gpu-memory-utilization 0.6
```

### 4. 8개 케이스 전송

다른 터미널에서 현재 서버의 정책과 같은 이름을 `--policy`에 지정한다.

```bash
cd /home/ubuntu/JJ-distributed-LLM-inference
source .venv/bin/activate
./002_quotaserve_experiment/run.sh --policy lru
```

`run.sh`는 `runner.py`를 실행해 이미 실행 중인 서버에 8개 케이스를 순차적으로 전송한다. 각 케이스의 메트릭을 저장한 뒤 `POST /reset_prefix_cache`를 호출하며, 서버를 시작하거나 종료하지 않는다. 초기화와 `manifest.json` 완료 기록까지 끝나면 `completed <policy>/<case> (<순서>/8)`을 출력한다.

LRU 8개가 끝나면 vLLM 터미널에서 서버를 종료하고 QuotaServe 서버를 직접 실행한다.

```bash
cd /home/ubuntu/vllm
source .venv/bin/activate
VLLM_SERVER_DEV_MODE=1 EVICTION_POLICY=quotaserve \
vllm serve meta-llama/Llama-3.2-3B-Instruct \
  --host 127.0.0.1 \
  --port 8000 \
  --enable-prefix-caching \
  --enable-prompt-tokens-details \
  --max-model-len 8192 \
  --max-num-seqs 32 \
  --gpu-memory-utilization 0.6
```

서버가 준비되면 JJ 터미널에서 같은 8개를 전송한다.

```bash
cd /home/ubuntu/JJ-distributed-LLM-inference
source .venv/bin/activate
./002_quotaserve_experiment/run.sh --policy quotaserve
```

실행 순서는 다음과 같다.

1. 실행 중인 서버의 `/health`를 확인한다.
2. 설정 파일 순서대로 8개 케이스를 **순차 실행**한다. 매 케이스 직전과 직후 `/metrics`의 eviction 카운터를 읽어 증가분만 해당 `summary.json`에 저장한다.
3. 케이스 결과를 저장한 뒤 `POST /reset_prefix_cache`를 호출한다. 초기화에 실패하면 다음 케이스로 넘어가지 않고 실험을 중단한다.

요청 실패, 메트릭 수집 실패 또는 캐시 초기화 실패가 발생하면 실행을 중단한다. `--policy`는 결과 디렉터리와 메트릭 라벨에 사용되므로 실제 서버의 `EVICTION_POLICY`와 같아야 한다.

## 결과

각 결과는 `results/<policy>/<case>/<UTC 시각>/`에 저장된다. `requests.jsonl`은 요청별 성공 상태·토큰 수·cached token 수·TTFT·E2E·대기 시간을, `summary.json`은 전체 및 앱별 처리량과 cache hit, 지연 통계를 담는다. `cached_block_evictions`는 서버 시작 이후 누적 카운터가 아니라 **해당 케이스 동안 증가한 횟수**다. `manifest.json`에는 케이스, 워크로드 SHA-256, 설정, vLLM revision과 완료 상태를 기록한다.

`summary.json`의 앱별 `token_weighted_cache_hit_rate`, `ttft_ms.p95`, `e2e_ms.p95`, `throughput_requests_per_second`와 `cached_block_evictions`를 비교한다. 같은 케이스의 두 정책 결과는 `workload_sha256`이 일치해야 한다.
