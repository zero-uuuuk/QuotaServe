# 002. GPU 서빙 실험

ShareGPT 대화와 Terminal-Bench 작업 이력을 여러 세션으로 재생하여 LRU·LFU·FIFO·UniCache·QuotaServe를 비교하고 QuotaServe의 구성 요소별 영향을 확인한다. 요청별 TTFT와 접두부 캐시 적중률, 세션 중첩, 블록 회수량을 수집한다. 정책 구현은 형제 저장소 `vllm/`에 둔다.

## 파일 구조

```text
002_serving_experiments/
├── README.md                         # GPU 조건과 공용 실행 방법
├── runner.py                         # 모든 작업의 실행 진입점
├── configs/
│   └── gpu_quotaserve.json           # 모델, KV 용량, 동시 실행 한도
├── scripts/
│   ├── prepare_sessions.py           # 원본 데이터 선택·토큰화·세션 도착 시각 생성
│   ├── workload_dataset.py          # ShareGPT·Terminal-Bench 세션 정규화
│   ├── run.py                        # 정책별 서버 실행과 측정 명세 저장
│   ├── server.py                     # 서버 시작·예열·캐시 초기화·종료
│   ├── replay.py                     # 세션 간 병렬 전송과 세션 내 순차 전송
│   ├── client.py                     # 스트리밍 TTFT, 토큰 수와 정책 비교
│   ├── metrics.py                    # 서버 지표와 회수량 수집
│   ├── overlap.py                    # 실행·대기·think time 중인 세션 수 집계
│   ├── analyze.py                    # 입력·측정값 검증과 결과 재집계
│   └── plot.py                       # GPU 결과 그림 생성
├── tests/
│   ├── test_analysis.py              # 결과 통합과 자원 조건 검사
│   ├── test_client.py                # 스트리밍 응답과 TTFT 측정 검사
│   ├── test_comparison.py            # 정책별 비교 지표 검사
│   ├── test_prepare_sessions.py      # 세션 도착 시각과 원본 문맥 검사
│   └── test_server.py                # 서버 설정·예열·초기화 검사
├── workloads/
│   ├── gpu_180sessions_10turns.json   # 측정한 180세션·1,800요청
│   ├── *.selection.json              # 원본 데이터 버전, 선택·도착 조건
│   └── SHA256SUMS.json               # 고정 입력 해시
└── results/
    ├── gpu_baselines/                # LRU·LFU·FIFO 원자료
    ├── gpu_extensions/               # UniCache·KSC QuotaServe 원자료
    ├── gpu_no_retired_ablation/      # KSC ablation 두 구성의 원자료
    └── *_setup/                      # GPU·모델·패키지 검증과 실행 이력
```

각 측정 결과 폴더에는 `manifest.json`, 고정 입력 `trace.json`, 선택 명세 `trace_selection.json`, 해시 목록 `SHA256SUMS.json`이 있다. `rN_<policy>/`에는 요청별 `requests.jsonl`, 서버 지표, 로그와 `summary.json`을 저장한다. 실행은 `scripts/`와 형제 `vllm/` 저장소를 사용한다. 측정 당시 소스의 파일 해시는 명세에 기록하며, 코드 사본은 저장하지 않는다.

새 측정의 `policy_settings`는 시작한 vLLM의 `GET /kv_cache_policy` 응답을 기록한다.
조회에는 dev mode가 필요하다. 예열 전에 실제 정책 이름과 prefix caching을 확인하고, 같은 정책을 반복할 때 설정이 달라지면 재생을 중단한다.

QuotaServe 값을 바꾸려면 `--config`로 전달하는 JSON의 최상위에 `quotaserve` 객체를 추가한다.
아래는 기존 설정 파일에 추가할 항목이다.

```json
{
  "quotaserve": {
    "ewma_alpha": 0.35,
    "min_idle_timeout_s": 8
  }
}
```

엔진은 생략한 값에 기본값을 사용한다. `session_idle_prior_s`를 생략하면 기존
`QUOTASERVE_SESSION_IDLE_TTL_S` 설정을 적용한다. 지정한 값과 엔진 응답이 다르면 예열 전에 실행을 중단한다.

## 측정 조건

| 항목 | 설정 |
| --- | --- |
| 하드웨어 | AWS g5.xlarge, NVIDIA A10G 24 GB 1장, Ubuntu |
| 모델 | Llama-3.2-3B-Instruct, BF16 |
| 모델 버전 | `0cb88a4f764b7a12671c53f0838cd831a0843b95` |
| KV 메모리 | 13,713,014,784 bytes; 사용 가능 7,472블록 × 16토큰 = 119,552토큰 |
| 서버 한도 | 실행 요청 64개, 배치 토큰 4,096개, 요청 문맥 16,384토큰 |
| 워크로드 | Chat 60세션·600요청, Agent 120세션·1,200요청 |
| 세션 도착 | 평균 초당 1세션의 지수분포 간격을 고정 입력에 기록 |
| 세션 내 요청 | 직전 응답 완료 후 Chat 20초·Agent 1초 대기 |
| 입력·출력 | 원본 대화·작업 이력; 원본 응답의 토큰 수만큼 생성 |
| 측정 횟수 | LRU·LFU·FIFO·UniCache·QuotaServe 및 Ablation 두 구성 각 1회 |

세션은 서로 병렬로 진행하고 각 세션의 턴은 순서대로 보낸다. 생성한 응답은 다음 요청의 입력에 넣지 않는다. 모든 정책은 동일한 토큰화 입력, 출력 길이, 도착 시각, KV 용량과 서버 한도를 사용한다. 생성된 토큰 ID가 정책마다 완전히 같지는 않으며 분석 결과에 불일치 수를 기록한다.

## 평가 결과 재집계

[003 비교군 평가](../003_baseline_comparison/README.md#재집계)와 [004 Ablation Study](../004_ablation_study/README.md#재집계)에 각각 재집계·그림 생성 명령이 있다.

`analyze`와 `plot`의 기본 입력은 KSC 표 1에 쓰인 `gpu_baselines`와 `gpu_extensions`다. 다른 결과는 `--runs <폴더> [<폴더> ...]`로 지정한다. 입력과 자원 조건, 원자료 해시를 검증한 뒤 정책별 실제 반복 횟수를 표시하고 요청별 기록에서 p95를 계산한다. 두 명령에 `--policies`를 지정하면 필요한 정책만 집계 결과 또는 그림에 포함한다. 그림 생성에는 Matplotlib이 필요하다.

## 새 GPU 실험 실행

현재 실행에서 QuotaServe는 `quotaserve`, 두 ablation은 `quotaserve_active_only`와 `quotaserve_no_reuse`다. 보존된 KSC 원자료에는 측정 당시의 ID인 `quotaserve_no_retired`, `quotaserve_no_retired_active_only`, `quotaserve_no_retired_no_reuse`가 기록되어 있다. 우선 회수를 구현하던 당시 코드와 결과는 연구 저장소 `f4c3bdd`와 vLLM `540d9ada3`에서 확인할 수 있다.

서울 리전의 **온디맨드 g5.xlarge**와 Ubuntu 24.04 GPU AMI에서 실행한다.
[ec2_bootstrap.sh](scripts/ec2_bootstrap.sh)는
[이전 user data](https://github.com/zero-uuuuk/QuotaServe/blob/e2fbcb0425ca2ba432b87b819d9e0b6594932cba/docs/AWS_USER_GUIDE.md)를
바탕으로 두 저장소와 Python 3.12.3 환경을 준비한다. 개인 저장소 접근에는
로컬에서 생성한 Git bundle을 `/home/ubuntu/quotaserve-research.bundle`과
`/home/ubuntu/quotaserve-vllm.bundle`로 SSH 전송한다. 두 bundle이 업로드될
때까지 user data가 기다리며 GitHub 인증 정보는 서버에 복사하지 않는다.
업로드 중인 파일은 `.part` 이름으로 두고 전송 완료 후 최종 이름으로 바꾼다.
로컬의 각 저장소에서 `git bundle create /path/to/bundle experiment/unicache-ablation`로 생성한다.
실행할 두 commit을
`ENGINE_REF`·`RESEARCH_REF`로 지정할 수 있다. Torch 2.11.0과 Transformers
4.57.6을 고정하고, 기존 소스의 upstream 공통 조상 `4d51588`의 CUDA 13
precompiled wheel을 사용한다. 설정 실패 시 로그는
`/var/log/quotaserve-bootstrap.log`에 남는다. 3시간 후 자동 정지하므로
중단되어도 결과를 회수할 수 있다. 이번 실행에서는 결과 회수 후 사용자 요청으로
자동 정지 예약을 취소하고 인스턴스를 실행 상태로 유지했다.

Hugging Face 인증은 SSH로 별도 전달하고 user data나 저장소에 넣지 않는다.
서버 준비가 끝나면 `/home/ubuntu/quotaserve-setup-ready`가 생성된다.
연구 저장소 루트에서 실행한다. 수정 vLLM은 형제 디렉토리의 `../vllm/.venv`에 설치하고 모델은 `../.models/Llama-3.2-3B-Instruct`에 준비한다. 서버 옵션은 [gpu_quotaserve.json](configs/gpu_quotaserve.json)에서 관리한다.

```sh
# GPU·모델·라이브러리 버전 확인
../vllm/.venv/bin/python 002_serving_experiments/scripts/prepare_gpu.py

# 실행 경로와 측정 코드 검사
.venv/bin/python 002_serving_experiments/runner.py test

# 새 GPU 측정. 정책당 1회, 총 9,000요청
../vllm/.venv/bin/python 002_serving_experiments/runner.py run \
  --output 002_serving_experiments/results/gpu_comparison_new \
  --policies lru lfu fifo unicache quotaserve --repeats 1

# 새 Ablation 측정. 기준을 포함해 정책당 1회, 총 5,400요청
../vllm/.venv/bin/python 002_serving_experiments/runner.py run \
  --output 002_serving_experiments/results/gpu_ablation_new \
  --policies quotaserve quotaserve_active_only quotaserve_no_reuse --repeats 1
```

`run`의 기본 입력은 180세션 trace이다. `--config`, `--trace`, `--limit`, `--repeats`, `--policies`로 조건을 지정한다. 출력 경로는 존재하지 않아야 한다. `--turns N`은 세션별 앞 N턴을 선택한다. 정책 실행 순서는 반복마다 반전하며 각 실행의 서버를 새로 시작하고 예열 후 캐시를 초기화한다. 새 manifest에는 정책별 설정과 실행 소스의 해시를 기록한다.

## 입력 준비

새 표본은 Chat 60세션과 Agent 120세션을 기준으로 준비한다.

```sh
../vllm/.venv/bin/python 002_serving_experiments/runner.py prepare-sessions \
  --model ../.models/Llama-3.2-3B-Instruct \
  --chat-sessions 60 --agent-sessions 120 --turns 10 --session-rate 1 \
  --output 002_serving_experiments/workloads/gpu_new.json

```

원본 데이터 버전과 선택 내역은 입력 옆의 `.selection.json`에 기록한다. 보존한 입력과 측정값은 덮어쓰지 않는다.
