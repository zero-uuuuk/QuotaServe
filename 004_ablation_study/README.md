# 004. A10G QuotaServe Ablation

QuotaServe에서 유휴 세션 수요와 요청 간격 검사를 하나씩 빼고 성능을 비교한다. 각 구성은 같은 요청 1,800개를 한 번씩 재생한 결과다. 기준값은 003의 QuotaServe 측정에서 가져온다. [003 정책 비교](../003_baseline_comparison/README.md) · [KSC 논문 4.3절](../docs/01_ksc/paper/KSC2026_246_장영욱_정유진_출판용.md#43-ablation-study)

| 정책 ID | QuotaServe에서 바꾼 동작 |
| --- | --- |
| `quotaserve` | 기준 구성 |
| `quotaserve_active_only` | 대기 중이거나 실행 중인 요청이 있는 세션의 수요만 quota 계산에 포함한다. |
| `quotaserve_no_reuse` | quota를 초과한 앱의 회수 후보를 요청 간격에 따라 전역 LRU 후보로 바꾸는 검사를 생략한다. |

TTFT와 캐시 적중률은 003과 같은 방식으로 집계한다. [지표 정의](../003_baseline_comparison/README.md)

## 전체 결과

| 구성 | 평균 TTFT (ms) | p95 TTFT (ms) | 적중률 (%) |
| --- | ---: | ---: | ---: |
| QuotaServe (기준) | 402.35 | 1,772.83 | 66.519 |
| 유휴 세션 수요 제외 | 418.62 | 1,510.22 | 64.773 |
| 요청 간격 검사 제외 | 684.45 | 2,607.27 | 53.388 |

## 앱별 결과

| 앱 | 구성 | 평균 TTFT (ms) | p95 TTFT (ms) | 적중률 (%) |
| --- | --- | ---: | ---: | ---: |
| Chat | QuotaServe (기준) | 533.47 | 2,143.84 | 26.539 |
| Chat | 유휴 세션 수요 제외 | 554.06 | 2,250.40 | 16.823 |
| Chat | 요청 간격 검사 제외 | 875.32 | 3,251.69 | 26.654 |
| Agent | QuotaServe (기준) | 336.79 | 953.91 | 75.166 |
| Agent | 유휴 세션 수요 제외 | 350.90 | 1,003.61 | 75.144 |
| Agent | 요청 간격 검사 제외 | 589.02 | 2,335.58 | 59.171 |

## 저장된 측정과 재집계

`results/a10g_ablation_measurements/`에는 두 변형의 요청 기록과 서버 지표가 있다. 블록 회수량, 블록 크기, vLLM 커밋은 `run_metrics.jsonl`에 기록한다. `analyze`와 `plot`은 이 기록을 003의 QuotaServe 기준 측정과 비교한다.

QuotaServe 루트에서 다음 명령을 실행한다.

```sh
.venv/bin/python 004_ablation_study/scripts/runner.py analyze
.venv/bin/python 004_ablation_study/scripts/runner.py plot
```

`results/ablation_report/`에 집계 `ablation_comparison.json`과 그림 `a10g_quotaserve_ablation.{png,svg}`를 저장한다.

## GPU 측정

A10G와 모델을 준비한 뒤 다음 명령을 실행한다. `run`은 `replay_policies.yaml`에 지정된 기준 구성과 두 변형을 같은 입력으로 측정한다. `--output`에는 새 디렉토리 경로를 지정한다. [GPU 실험 준비](../002_serving_experiments/README.md#gpu-환경-준비) · [replay_policies.yaml](configs/replay_policies.yaml)

```sh
../vllm/.venv/bin/python 004_ablation_study/scripts/runner.py run \
  --output 004_ablation_study/results/a10g_ablation_measurements_new
```
