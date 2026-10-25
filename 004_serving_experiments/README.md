# 004. GPU 서빙 실험

ShareGPT 대화와 Terminal-Bench 작업 이력을 여러 세션으로 재생하여 LRU·LFU·FIFO·QuotaServe를 비교한다. 요청별 TTFT와 접두부 캐시 적중률, 세션 중첩, 블록 회수량을 수집한다. 정책 구현은 형제 저장소 `vllm/`에 둔다.

## 파일 구조

```text
004_serving_experiments/
├── README.md                         # GPU 조건, 결과와 실행 방법
├── runner.py                         # 모든 작업의 실행 진입점
├── configs/
│   └── gpu_quotaserve.json           # 모델, KV 용량, 동시 실행 한도
├── scripts/
│   ├── prepare_sessions.py           # 원본 데이터 선택·토큰화·세션 도착 시각 생성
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
    ├── gpu_setup/                    # GPU·패키지·모델 검증과 KV 용량 산정
    ├── gpu_baselines/                # LRU·LFU·FIFO 각 1회
    ├── gpu_quotaserve/               # QuotaServe 1회
    ├── gpu_comparison.json           # 전체·앱별 지표와 정책별 결과
    └── gpu_comparison.md             # 측정 조건과 최종 결과 요약
```

GPU 비교 그림(PNG·SVG)은 [`../docs/figures/`](../docs/figures/)에 저장한다.

각 결과 폴더에는 `manifest.json`, 고정 입력 `trace.json`, 선택 명세 `trace_selection.json`, 해시 목록 `SHA256SUMS.json`이 있다. `rN_<policy>/`에는 요청별 `requests.jsonl`, 서버 지표, 로그와 `summary.json`을 저장한다. 실행은 `scripts/`와 형제 `vllm/` 저장소를 사용한다. 측정 당시 소스의 파일 해시는 명세에 기록하며, 코드 사본은 저장하지 않는다.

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
| 측정 횟수 | LRU·LFU·FIFO·QuotaServe 각 1회 |

세션은 서로 병렬로 진행하고 각 세션의 턴은 순서대로 보낸다. 생성한 응답은 다음 요청의 입력에 넣지 않는다. 모든 정책은 동일한 토큰화 입력, 출력 길이, 도착 시각, KV 용량과 서버 한도를 사용한다. 생성된 토큰 ID가 정책마다 완전히 같지는 않으며 분석 결과에 불일치 수를 기록한다.

[최종 결과](results/gpu_comparison.md): 전체 평균 TTFT는 LRU 424.64ms, QuotaServe 413.73ms이고 캐시 적중률은 각각 64.638%, 66.098%이다. 앱별 개선 여부와 p95는 결과표를 함께 확인한다. 이 입력으로 QuotaServe를 조정한 뒤 재측정했으므로 독립 검증 표본에 대한 결과는 아니다.

## 최종 정책

1. 세션별 최근 완료 요청의 KV footprint와 이미 도착한 요청의 입력 블록 수를 반영하여 앱별 quota를 계산한다.
2. 만료 세션과 최신 완료 문맥에서 빠진 블록 중 다른 세션이 보존하지 않고 요청 참조가 없는 캐시를 먼저 회수한다.
3. quota 초과 앱에서 LRU 후보를 선택하되, 해당 블록이 해제된 지 관측된 재사용 간격보다 짧으면 global LRU를 적용한다. 이 간격은 앱별 think time의 EWMA 평균과 표준편차 두 배의 합이며 idle timeout 이내로 제한한다.
4. 회수 가능한 quota 초과 후보가 없을 때에도 global LRU로 요청 처리를 계속한다.

최종 구현 커밋은 `a0a2aa1a3dfeed30f0b93f3d963128a2cb14a747`이다. 앱 이름별 고정 보호 시간을 사용하지 않는다. LRU·LFU·FIFO의 회수 알고리즘은 변경하지 않았다.

## 실행

### UniCache 및 ablation 추가 측정

최종 결과와 해석은 [별도 평가 보고서](../docs/UNICACHE_ABLATION_EVALUATION.md)에 있다.

기존 LRU·LFU·FIFO·전체 QuotaServe 결과를 재사용하고 다음 네 정책만 추가
측정한다. 입력 1,800건, Chat 20초·Agent 1초, 모델 revision, KV 용량과
동시 실행 한도 및 지표 정의는 기존 설정과 같다. 정책당 1회 실행하며
별도 표본이나 파라미터 탐색은 추가하지 않는다.

| 정책 | 정의 |
| --- | --- |
| `unicache` | 공식 SimpleHYBRID의 Chat·Agent 경로를 V1으로 이식; 기본 CDF·온라인 가중치 사용 |
| `quotaserve_active_only` | 대기 중 세션을 수요 합산에서만 제외 |
| `quotaserve_no_retired` | 연결 제거 블록의 우선 회수만 제외 |
| `quotaserve_no_reuse` | quota 후보에 대한 요청 간격 검사만 제외 |

세 ablation 모두 세션 수명·관측과 안전한 할당 fallback은 유지한다.

제출 원고의 기준 구성은 `quotaserve_no_retired`이다. 이 기준에서 유휴 수요만
제외하는 `quotaserve_no_retired_active_only`와 요청 간격 guard만 제외하는
`quotaserve_no_retired_no_reuse`를 비교한다. 세 구성 모두 우선 회수를 끈다.
기존 정책 이름은 과거 측정을 재현하도록 동작을 유지한다.

```sh
../vllm/.venv/bin/python 004_serving_experiments/runner.py run \
  --output 004_serving_experiments/results/gpu_no_retired_ablation \
  --repeats 1 \
  --policies quotaserve_no_retired_active_only quotaserve_no_retired_no_reuse
```

기준 구성은 `gpu_extensions`에 보존된 `quotaserve_no_retired` 1회 측정값을 사용한다.
새 기준 실행 없이 두 ablation만 측정하며, 집계할 때 `--baseline quotaserve_no_retired`를
지정한다. 정책별 측정 횟수는 합산하거나 늘리지 않는다.

```sh
../vllm/.venv/bin/python 004_serving_experiments/runner.py analyze \
  --runs 004_serving_experiments/results/gpu_extensions \
         004_serving_experiments/results/gpu_no_retired_ablation \
  --baseline quotaserve_no_retired \
  --output 004_serving_experiments/results/gpu_no_retired_ablation_comparison.json
.venv/bin/python 004_serving_experiments/runner.py plot \
  --runs 004_serving_experiments/results/gpu_extensions \
         004_serving_experiments/results/gpu_no_retired_ablation \
  --baseline quotaserve_no_retired \
  --policies quotaserve_no_retired quotaserve_no_retired_active_only quotaserve_no_retired_no_reuse \
  --name gpu_no_retired_ablation
```

그림 생성에는 Matplotlib이 설치된 Python 환경을 사용한다. 현재 기준의 결과와
해석은 [두 ablation 평가](../docs/NO_RETIRED_ABLATION_EVALUATION.md)에 정리한다.
UniCache는 [공식 revision bc51340](https://github.com/xsyslab/UniCache/tree/bc51340e3d8a623ecdfc6372ed8b64ec978f1b15)을
기준으로 하며, 단일 턴이나 OPT를 평가하는 실험은 아니다.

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
EC2의 `/home/ubuntu/QuotaServe`에서 실행한다.

```sh
../vllm/.venv/bin/python 004_serving_experiments/scripts/prepare_gpu.py
../vllm/.venv/bin/python 004_serving_experiments/runner.py run \
  --output 004_serving_experiments/results/gpu_extensions \
  --policies unicache quotaserve_active_only quotaserve_no_retired quotaserve_no_reuse
../vllm/.venv/bin/python 004_serving_experiments/runner.py analyze \
  --runs 004_serving_experiments/results/gpu_baselines \
         004_serving_experiments/results/gpu_quotaserve \
         004_serving_experiments/results/gpu_extensions \
  --output 004_serving_experiments/results/gpu_extensions_comparison.json
../vllm/.venv/bin/python 004_serving_experiments/runner.py plot \
  --runs 004_serving_experiments/results/gpu_baselines \
         004_serving_experiments/results/gpu_quotaserve \
         004_serving_experiments/results/gpu_extensions \
  --policies lru unicache quotaserve --name gpu_unicache_comparison
../vllm/.venv/bin/python 004_serving_experiments/runner.py plot \
  --runs 004_serving_experiments/results/gpu_quotaserve \
         004_serving_experiments/results/gpu_extensions \
  --policies quotaserve quotaserve_active_only quotaserve_no_retired quotaserve_no_reuse \
  --name gpu_quotaserve_ablation
```

`prepare_gpu.py`는 A10G와 라이브러리 버전을 확인하고 모델 파일의 해시를
이전 측정과 대조한다. 실제 GPU·driver·라이브러리·소스 revision도 저장한다.
새 manifest에는 정책별 설정과 변경 소스 해시를 기록한다. 이전 결과의
메타데이터 해시 정비 이력은 [METADATA_PROVENANCE.md](results/METADATA_PROVENANCE.md)에 있다.

### 기존 실행 명령

연구 저장소 루트에서 실행한다. 수정 vLLM은 형제 디렉토리의 `../vllm/.venv`에 설치하고 모델은 `../.models/Llama-3.2-3B-Instruct`에 준비한다. 서버 옵션은 [gpu_quotaserve.json](configs/gpu_quotaserve.json)에서 관리한다.

```sh
# 저장된 GPU 결과 검증·재집계: 서버를 시작하지 않는다.
../vllm/.venv/bin/python 004_serving_experiments/runner.py analyze \
  --output 004_serving_experiments/results/gpu_comparison.json

# 결과 그림은 docs/figures/에 저장한다.
.venv/bin/python 004_serving_experiments/runner.py plot

# 실행 경로와 측정 코드 검사
../vllm/.venv/bin/python 004_serving_experiments/runner.py test

# 새 GPU 측정: 정책당 1회, 총 7,200요청
../vllm/.venv/bin/python 004_serving_experiments/runner.py run \
  --output 004_serving_experiments/results/gpu_new \
  --policies lru lfu fifo quotaserve --repeats 1
```

`run`의 기본 입력은 180세션 trace이다. `--config`, `--trace`, `--limit`, `--repeats`, `--policies`로 조건을 지정한다. 출력 경로는 존재하지 않아야 한다. `--turns N`은 세션별 앞 N턴을 선택한다. 정책 실행 순서는 반복마다 반전하며 각 실행의 서버를 새로 시작하고 예열 후 캐시를 초기화한다.

다른 결과를 분석하려면 `analyze --runs <폴더> [<폴더> ...]`를 사용한다. 여러 폴더를 합칠 때 입력과 자원 조건이 같은지 검사하고 정책별 실제 반복 횟수를 표시한다. p95는 요청 원자료를 합쳐 다시 계산한다. `plot`도 같은 `--runs`를 받으며 `--output-dir`로 저장 위치를 바꿀 수 있다.

## 입력 준비

새 표본은 Chat 60세션과 Agent 120세션을 기준으로 준비한다.

```sh
../vllm/.venv/bin/python 004_serving_experiments/runner.py prepare-sessions \
  --model ../.models/Llama-3.2-3B-Instruct \
  --chat-sessions 60 --agent-sessions 120 --turns 10 --session-rate 1 \
  --output 004_serving_experiments/workloads/gpu_new.json

```

원본 데이터 버전과 선택 내역은 입력 옆의 `.selection.json`에 기록한다. 보존한 입력과 측정값은 덮어쓰지 않는다.
