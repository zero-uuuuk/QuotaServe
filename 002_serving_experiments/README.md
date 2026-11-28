# 002. 공용 vLLM 재생 도구

003의 정책 비교와 004의 Ablation은 002의 코드로 같은 세션을 재생한다. 세션은 병렬로 실행한다. 한 세션에서는 직전 응답이 끝난 뒤 Chat은 20초, Agent는 1초를 기다렸다가 다음 요청을 보낸다. 다음 턴의 입력은 원본 대화·작업 이력으로 구성한다. 모든 정책에 같은 세션 시작 시각, 입력 토큰, 출력 길이를 적용한다.

| 파일 | 역할 |
| --- | --- |
| [a10g_vllm.yaml](configs/a10g_vllm.yaml) | NVIDIA A10G용 vLLM 실행 옵션, QuotaServe 파라미터, 모델 리비전과 파일 해시 |
| [replay_sampling.yaml](configs/replay_sampling.yaml) | ShareGPT·Terminal-Bench 데이터셋 리비전, 표본 크기, 세션 도착률, 시드, 기본 재생 입력의 SHA-256 |
| [sharegpt_terminalbench_replay.json](workloads/sharegpt_terminalbench_replay.json) | 실제로 재생하는 요청 1,800개. Chat 60세션과 Agent 120세션에서 각 10턴을 포함한다. |

`scripts/runner.py`에서 각 단계를 실행한다. `scripts/prepare/`는 GPU 환경과 재생 입력을 준비하고, `scripts/replay/`는 vLLM에서 정책별로 측정하며, `scripts/analysis/`는 저장된 결과를 집계하고 그림을 만든다.

## GPU 환경 준비

기본 설정은 NVIDIA A10G 24 GB에서 Llama-3.2-3B-Instruct를 BF16으로 실행한다. KV 캐시 용량은 13,713,014,784바이트이며 한 블록은 16토큰이다. 서버 한도는 동시 시퀀스 64개, 배치당 4,096토큰, 시퀀스당 문맥 16,384토큰이다.

Ubuntu 24.04 GPU AMI를 쓸 때는 `scripts/prepare/ec2_bootstrap.sh`를 EC2 user data로 실행한다. 두 저장소의 `research/QuotaServe` 브랜치를 Git bundle로 만든다. QuotaServe bundle은 `/home/ubuntu/quotaserve-research.bundle`에, vLLM bundle은 `/home/ubuntu/quotaserve-vllm.bundle`에 업로드한다. 전송 중에는 파일명에 `.part`를 붙이고 끝나면 뗀다. bundle 안의 다른 리비전을 사용하려면 `RESEARCH_REF`와 `ENGINE_REF`를 지정한다.

부트스트랩은 vLLM을 설치하고 정책 테스트를 실행한다. 로그는 `/var/log/quotaserve-bootstrap.log`에 저장한다. 테스트가 통과하면 `/home/ubuntu/quotaserve-setup-ready`를 만든다. 스크립트 시작 3시간 뒤 인스턴스가 정지하도록 예약한다.

모델 접근 권한이 있는 Hugging Face 계정으로 인증한 뒤 QuotaServe 루트에서 실행한다. `prepare-gpu`는 GPU와 패키지 버전을 확인하고, 모델을 받아 파일 해시를 검증한 뒤 `../.models/Llama-3.2-3B-Instruct`에 연결한다.

```sh
../vllm/.venv/bin/python 002_serving_experiments/scripts/runner.py prepare-gpu
```

## 재생 입력 생성

기본 `run`은 저장된 입력의 SHA-256을 검증한 뒤 사용한다. 표본을 다시 생성하려면 모델을 준비한 뒤 다음 명령을 실행한다.

```sh
../vllm/.venv/bin/python 002_serving_experiments/scripts/runner.py prepare-sessions \
  --output 002_serving_experiments/workloads/regenerated.json
```

`prepare-sessions`는 각 원본 세션에서 앞 10턴을 사용한다. 각 턴의 입력 토큰 수와 참조 응답 토큰 수의 합이 문맥 한도를 넘으면 해당 세션을 제외한다. 세션 시작 시각은 평균 초당 1세션의 도착률과 고정 시드로 정한다. 표본 조건은 `prepare-sessions --config`로, 실행할 입력 파일은 `run --trace`로 지정한다.

## 정책별 재생

003·004의 `scripts/runner.py run`이 측정할 정책과 반복 횟수를 지정한다. 002는 정책마다 별도 vLLM 서버를 시작한다. 엔진에 적용된 정책과 설정을 확인하고, 서버를 예열한 뒤 접두 캐시를 비운다. [003 정책 비교 실행 방법](../003_baseline_comparison/README.md) · [004 Ablation 실행 방법](../004_ablation_study/README.md)

| 측정 파일 | 내용 |
| --- | --- |
| `<정책>.requests.jsonl` | 요청별 첫 토큰까지 걸린 시간(TTFT), 토큰 수, 캐시 적중 기록 |
| `<정책>.metrics.jsonl` | 재생 중 채집한 서버 지표와 세션 상태 |
| `run_metrics.jsonl` | 정책별 경과 시간, 블록 회수량, 블록 크기와 확인된 vLLM 커밋. 새 측정에는 엔진·서버 설정, 입력 해시, Git 작업 트리 변경 여부도 기록한다. |

반복 측정은 파일명에 `r0_`, `r1_`처럼 반복 번호를 붙인다. 별도 입력 파일이나 턴 수 제한을 쓰면 실제 재생한 입력도 `trace.json`에 저장한다. 같은 엔진 리비전으로 측정하려면 부트스트랩의 `ENGINE_REF`에 기록된 vLLM 커밋을 지정한다.

블록 통계에는 `--block-size`로 지정한 값을 사용한다. 옵션을 생략하면 vLLM 메트릭의 블록 크기를 읽는다. 블록 크기 정보가 없는 결과는 기본값인 16토큰으로 집계한다.

## 저장된 결과 재집계

`analyze`는 요청 기록을 재생 입력과 대조하고, 전체 및 앱별 TTFT·적중률과 세션 중첩을 계산한다. 기준 정책 대비 차이는 집계 JSON의 `versus_baseline`에 기록한다.

`--runs`에 결과 디렉토리를 지정한다. 비교할 정책을 제한하려면 `--policies`와 `--baseline`을 지정한다.

```sh
case_dir=003_baseline_comparison/results/a10g_policy_measurements
.venv/bin/python 002_serving_experiments/scripts/runner.py analyze --runs "$case_dir"
```

그림은 각 평가의 실행 명령으로 생성해 해당 결과 폴더에 저장한다. [003 정책 비교](../003_baseline_comparison/README.md#저장된-측정과-재집계) · [004 Ablation](../004_ablation_study/README.md#저장된-측정과-재집계)
