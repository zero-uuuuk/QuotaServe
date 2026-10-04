# 004. 서빙 실험

여러 Chat·Agent 세션을 실제 vLLM 서버에 병렬로 재생하여 LRU·LFU·FIFO·QuotaServe를 비교한다. 같은 세션에서는 응답 완료 후 정해진 대기 시간(think time)이 지난 뒤 다음 요청을 보낸다. 선택한 정책들은 동일한 원본 문맥, 세션 시작 시각, 출력 목표 길이를 사용한다.

## 보존한 검증

| 항목 | 설정 |
| --- | --- |
| 모델·환경 | SmolLM2-135M-Instruct, macOS arm64 CPU, FP32, OpenMP 4개 스레드 |
| 세션 | Chat 20개, Agent 40개; 세션당 5턴 |
| 시작 시각 | 첫 20초의 균등분포에서 추출한 고정 시각 |
| 후속 요청 대기 시간 | 응답 완료 후 Chat 20초, Agent 1초 |
| 서버 실행 한도 | 16개 요청 |
| KV 용량 | 사용 가능 1,728블록 × 16토큰; null 포함 1,729블록 |
| 출력 | 원본 응답을 모델 토크나이저로 변환한 길이까지 생성 |
| 반복 | 동일한 60세션을 정책별 3회; 총 1,800요청 |
| 주요 결과 | 전체 평균 TTFT 10.61% 감소, 캐시 적중률 13.14%p 증가 |

QPS는 고정하지 않는다. 응답 시간 차이에 따라 후속 요청 시각은 달라진다. 다음 턴에는 원본 이력을 사용하며 생성된 응답을 다시 입력하지 않는다. 서버에는 마지막 턴이라는 정보를 전달하지 않는다.

## 파일 구조

```text
004_serving_experiments/
├── README.md                    # CPU 검증 조건, 재현 방법과 GPU 이전 안내
├── runner.py                    # run / prepare / prepare-sessions / analyze / plot / test
├── scripts/
│   ├── run.py                   # 정책 교대 실행과 설정·소스·결과 기록
│   ├── replay.py                # 여러 세션의 병렬 전송과 세션별 대기 시간
│   ├── client.py                # HTTP 스트리밍과 첫 토큰 도착 시간 측정
│   ├── server.py                # 서버 실행, 예열, 캐시 초기화와 종료
│   ├── metrics.py               # 캐시 회수 카운터 수집
│   ├── prepare_trace.py         # 고정한 검증 대화를 모델별로 재토큰화
│   ├── prepare_sessions.py      # 원본에서 고유 세션 선택·토큰화·도착 시각 생성
│   ├── analyze.py               # 원자료·소스 해시 검증과 성능 재집계
│   ├── overlap.py               # 실행 및 대기 세션의 중첩 분석
│   ├── plot.py                  # 보존한 CPU 검증 결과의 논문 그림 생성
│   ├── test_comparison.py       # 정책 조합별 집계와 기준 정책 비교 검사
│   ├── test_client.py           # 스트리밍 측정과 요청 메타데이터 검사
│   ├── test_prepare_sessions.py # 세션 도착과 원본 Agent 이력 보존 검사
│   └── test_server.py           # CPU 실행·예열·초기화 설정 검사
├── configs/
│   ├── cpu_validation.json      # CPU 모델, 서버 옵션과 환경 변수
│   ├── cpu_policy_pressure.json # 추가 비교용 576블록 KV 풀 설정
│   ├── gpu_validation.json      # A10G에서 프로파일링한 Llama 3.2 3B 설정
│   └── selection.json           # 고정한 검증 세션과 선택 근거
├── workloads/                  # GPU용 trace와 원본 선택 기록(prepare-sessions 생성)
└── results/
    ├── cpu_validation/          # 기존 LRU·QuotaServe 다중 세션 CPU 검증
    ├── cpu_policy_check/        # 기존 KV 용량에서 네 정책의 동작 확인
    └── cpu_policy_pressure/     # 576블록 KV 풀에서 네 정책의 추가 비교
```

## 결과 파일

`results/cpu_validation/`에는 기존 CPU 검증을 보존하고, 추가 비교는 `results/cpu_policy_check/`와 `results/cpu_policy_pressure/`에 저장한다.

```text
results/cpu_validation/
├── trace.json                 # 300개 요청의 입력·출력 길이·세션 시작 시각
├── validation_plan.json       # 측정 전에 고정한 검증 계획
├── manifest.json              # 당시 실행 명세·소스 해시·정책별 집계
├── comparison.json            # 당시 전체 결과와 세션 중첩 집계
├── runtime.json               # CPU 실행 환경 정보
├── SHA256SUMS.json             # 원자료 파일의 이동 전후 무결성 검사
├── sources/                   # 측정 당시 코드 사본
└── r{0,1,2}_{lru,quotaserve}/
    ├── requests.jsonl         # 요청별 입력·출력 토큰, 적중량과 지연
    ├── metrics.jsonl          # 시간별 서버 지표
    ├── summary.json           # 해당 반복·정책의 집계값과 실행 명령
    └── server.log             # vLLM 실행 로그와 QuotaServe 상태
```

측정 당시 명세와 소스는 원본 그대로 보존하므로 당시의 경로 문자열도 포함한다. 현재 실행은 이 README와 `configs/cpu_validation.json`을 따른다. 원본 manifest의 `plan`에는 입력 생성 단계의 설정이 함께 들어 있으므로, 최종 세션 수와 도착 조건은 `workload`, `sessions`, `max_num_seqs`와 `trace.json`을 기준으로 읽는다. 재집계는 과거 절대 경로 대신 보존 폴더 안의 소스 사본과 해시를 검사한다.

## CPU 재현

아래 명령은 연구 저장소 `JJ-distributed-LLM-inference/`에서 실행한다. `../vllm/.venv`에 수정 vLLM이 설치되어 있고 `../.models/SmolLM2-135M-Instruct`가 준비되어 있어야 한다.

### 저장 결과 검증 — 서버 실행 없음

```sh
../vllm/.venv/bin/python 004_serving_experiments/runner.py analyze
../vllm/.venv/bin/python 004_serving_experiments/runner.py test
```

`analyze.py`는 900개 대응 요청의 길이, 대기 시간, 생성 토큰 및 측정 당시 소스를 확인하고, 기존 집계와 성능·세션 중첩 수치가 일치하는지 검사한다. `--output /tmp/quotaserve-analysis.json`으로 재집계 결과를 별도로 저장할 수 있다.

### 새 측정

```sh
../vllm/.venv/bin/python 004_serving_experiments/runner.py run \
  --policies lru quotaserve --output /tmp/quotaserve-cpu-rerun --repeats 3
```

출력 경로는 존재하지 않아야 한다. 기본 입력은 보존한 `trace.json`이며, 설정은 `configs/cpu_validation.json`이다. `--config`, `--trace`, `--limit`로 실행 조건을 지정할 수 있다. `--policies`는 기본적으로 `lru lfu fifo quotaserve`이며 원하는 조합과 실행 순서를 지정할 수 있다. 반복마다 순서를 반전한다. `--turns N`은 모든 세션의 앞 N턴만 선택하며 세션 시작 시각과 대기 시간은 유지한다. 현재 작업 중인 vLLM 소스를 실행하고 해당 소스를 새 결과에 기록한다.

```sh
../vllm/.venv/bin/python 004_serving_experiments/runner.py analyze \
  --runs /tmp/quotaserve-cpu-rerun --output /tmp/quotaserve-cpu-rerun-analysis.json
.venv/bin/python 004_serving_experiments/runner.py plot
```

`runner.py plot`은 기존 Figure 6을 생성한다. `--runs <결과 폴더> --name <그림 이름>`을 지정하면 manifest에 기록된 정책들을 함께 비교한다. 분석기는 LRU를 기준으로 비교하며, LRU가 없는 조합은 첫 번째 정책을 기준으로 삼는다.

## GPU 평가로 이어가기

세션 전송과 측정 코드는 공통으로 사용한다. GPU 모델의 토크나이저가 다르면 원본 메시지와 응답을 다시 변환한다. 세션과 시작 시각은 유지하며, 문맥 한도를 넘으면 임의로 자르지 않고 오류를 낸다.

```sh
../vllm/.venv/bin/python 004_serving_experiments/runner.py prepare \
  --model /path/to/local-gpu-model --max-model-len 8192 \
  --output /tmp/quotaserve-gpu-trace.json
```

GPU 환경에서 확인한 모델·Python 경로, 자료형(dtype), KV 용량과 실행 한도로 별도 설정 JSON을 작성한다. CPU 전용 환경 변수와 CPU의 블록 수 강제 지정은 그대로 복사하지 않는다. 모델 가중치 해시는 실제 파일에 맞추며, 분할 가중치 모델은 현재 단일 파일 검사인 `model_sha256`을 생략하고 모델 버전과 가중치 검증 정보를 별도로 기록한다. 서버 옵션에는 접두부 캐싱, 프롬프트 토큰 상세 정보, 캐시 초기화에 필요한 설정을 유지한다.

준비한 GPU 설정과 trace를 `runner.py run --config ... --trace ... --output ...`으로 넘긴다.

### 원본 세션 규모 확대

```sh
.venv/bin/python 004_serving_experiments/runner.py prepare-sessions \
  --model ../.models/Llama-3.2-3B-Instruct \
  --chat-sessions 200 --agent-sessions 400 --turns 10 \
  --session-rate 1.0 --seed 20261004 \
  --output 004_serving_experiments/workloads/gpu_600sessions_10turns.json

../vllm/.venv/bin/python 004_serving_experiments/runner.py run \
  --config 004_serving_experiments/configs/gpu_validation.json \
  --trace 004_serving_experiments/workloads/gpu_600sessions_10turns.json \
  --policies lru lfu fifo quotaserve --repeats 1 \
  --output 004_serving_experiments/results/gpu_600sessions
```

원본 데이터셋의 버전을 고정하고 중복 없는 Chat 200세션·Agent 400세션을 선택한다. 각 세션의 첫 10턴을 사용하며, 입력과 원본 출력 길이를 합하여 16,384토큰을 넘는 세션은 제외한다. 문맥과 출력 길이는 자르지 않는다. Agent는 실제 도구 호출과 관측 이력을 누적하며, 긴 작업은 완료 전의 첫 10턴도 사용할 수 있다. 선택한 원본 행, 중복 검사 해시, 제외 사유와 길이 통계는 trace 옆의 `.selection.json`에 기록한다.

`--session-rate`는 초당 **새 세션** 도착률이다. 도착 간격은 지수분포로 생성하여 trace에 고정한다. 후속 요청은 이전 응답 완료 후 Chat 20초·Agent 1초를 기다리므로 전체 요청 QPS는 고정하지 않는다. 원본 파일은 정책별로 동일하며 생성된 답변은 다음 입력에 넣지 않는다.

`gpu_validation.json`은 A10G에서 Llama-3.2-3B-Instruct(BF16)를 로딩한 뒤 GPU 메모리 90% 예산으로 프로파일링한 KV 용량 13,713,014,784바이트를 고정한다. 이는 16토큰 블록 7,473개(null 블록 포함)이며, 사용 가능한 블록은 7,472개이다. CUDA graph와 chunked prefill을 사용하고 동시 실행 한도는 64개이다. 다른 GPU·모델·서버 설정에서는 KV 용량을 다시 프로파일링해야 한다. 부하 조건은 예비 측정의 대기열·선점·세션 중첩을 확인한 뒤 결정한다.

### 약 1시간 예산의 GPU 비교

준비한 600세션 중 동일한 선택 순서의 Chat 60세션·Agent 120세션을 사용한다. 세션당 10턴, 원본 출력 길이, 도착률과 KV 용량을 유지하고 정책당 1,800요청을 1회 측정한다. 준비·예비 측정을 포함한 시간 예산에 맞춘 구성으로, 실행을 강제 종료하는 하드 타임아웃은 설정하지 않는다. 확대용 6,000요청 trace도 보존한다.

다음 명령은 해당 부분 표본을 원본 데이터에서 직접 재생성한다. 파일이 이미 있으면 준비 단계를 생략한다.

```sh
.venv/bin/python 004_serving_experiments/runner.py prepare-sessions \
  --model ../.models/Llama-3.2-3B-Instruct \
  --chat-sessions 60 --agent-sessions 120 --turns 10 \
  --session-rate 1.0 --seed 20261004 \
  --output 004_serving_experiments/workloads/gpu_180sessions_10turns.json

../vllm/.venv/bin/python 004_serving_experiments/runner.py run \
  --config 004_serving_experiments/configs/gpu_validation.json \
  --trace 004_serving_experiments/workloads/gpu_180sessions_10turns.json \
  --policies lru lfu fifo quotaserve --repeats 1 \
  --output 004_serving_experiments/results/gpu_validation
```

## LFU·FIFO 추가 비교

```sh
../vllm/.venv/bin/python 004_serving_experiments/runner.py run \
  --config 004_serving_experiments/configs/cpu_policy_pressure.json \
  --policies lru lfu fifo quotaserve --turns 2 --repeats 1 \
  --output /tmp/quotaserve-four-policies
../vllm/.venv/bin/python 004_serving_experiments/runner.py analyze \
  --runs /tmp/quotaserve-four-policies --output /tmp/quotaserve-four-policies-analysis.json
```

> [!TIP]
> CPU 추가 비교는 기존 60개 세션의 앞 2턴을 정책별 1회 실행한다(정책당 120요청). 기존 1,728블록 조건과 576블록의 압박 조건을 각각 확인하며, 같은 조건에서는 네 정책에 동일한 자원을 적용한다. 모델·동시 실행 한도·대기 시간은 기존 설정을 유지한다. 짧은 실행의 결과는 GPU 평가 전 구현과 측정 경로를 확인하는 용도로 사용한다.

정책 구현은 `vllm/vllm/v1/core/eviction_policy.py`의 연결점을 사용한다. FIFO는 최초 캐시 등록 순서, LFU는 캐시 등록 이후의 참조 횟수와 마지막 참조 순서를 사용한다. LFU의 빈도는 1부터 시작하고 회수 시 초기화하며 감쇠는 적용하지 않는다. 이미 사용 중인 블록의 추가 참조도 세며, 사용 중인 블록은 회수하지 않는다. 새 정책을 추가할 때에는 vLLM 정책 등록과 `scripts/replay.py`의 선택 목록을 확장한다. 실행·분석·추가 비교 그림은 선택한 정책 목록을 사용한다.

### 관측 결과

576블록 조건의 전체 요청 집계는 다음과 같다.

| 정책 | 평균 TTFT (초) | 캐시 적중률 (%) | 블록 회수 횟수 |
| --- | ---: | ---: | ---: |
| LRU | 5.427 | 19.155 | 1,421 |
| LFU | 5.602 | 18.791 | 1,406 |
| FIFO | 5.532 | 18.687 | 1,408 |
| QuotaServe | 5.584 | 18.114 | 1,419 |

기존 용량에서는 네 정책 모두 회수가 0회이고 적중률이 41.538%였다. 576블록 조건에서는 QuotaServe의 우위가 관측되지 않았다. 두 조건 모두 정책 간 입력·출력 길이와 생성 토큰 ID가 일치하였고, 관측한 선점 횟수는 0이었다. 기존 5턴·3회 반복 실험은 변경하지 않았다.

[기존 용량 실행 명세](results/cpu_policy_check/manifest.json), [압박 조건 실행 명세](results/cpu_policy_pressure/manifest.json)에 결과와 실행 조건을 기록하였다.

논문 Figure 6에는 기존 LRU·QuotaServe CPU 결과와 네 정책의 GPU 비교 계획을 유지한다. 위 축소 실행 결과는 구현 확인 기록으로 보존한다.
