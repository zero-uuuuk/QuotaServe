# 현재 QuotaServe 기준의 두 ablation GPU 평가

측정일: 2026-10-25 (한국 시간). 제출 원고는 수정하지 않고 구현·원자료와 별도 평가만 정리한다.

## 기준과 제거 조건

기준 QuotaServe는 연결 제거 블록의 우선 회수가 없는 `quotaserve_no_retired`이다. 보존된 기존 1회 측정값을 재사용하고, 이 기준에서 아래 두 요소를 각각 하나씩 제거한 구성만 새로 측정했다.

| 구성 | 유휴 세션 수요 포함 | 요청 간격 guard | 우선 회수 |
| --- | --- | --- | --- |
| QuotaServe (기준) | O | O | X |
| 유휴 세션 수요 제외 | X | O | X |
| 요청 간격 guard 제외 | O | X | X |

- **유휴 세션 수요 제외**: `quotaserve_no_retired_active_only`. 후속 요청을 기다리는 세션만 수요 합산에서 제외한다. 요청이 대기·실행 중인 세션, 세션 수명·블록 연결·요청 간격 관측과 앱별 대체 수요는 유지한다.
- **요청 간격 guard 제외**: `quotaserve_no_retired_no_reuse`. quota 초과 후보의 요청 간격 검사만 제외한다. 유휴 수요·quota 계산·요청 간격 관측·만료와 pressure fallback은 유지한다.

## 실험 조건

- 개인 AWS 서울 `ap-northeast-2`의 온디맨드 `g5.xlarge`, NVIDIA A10G 24 GB, driver 595.91.07. 기존 인스턴스와 모델 캐시를 사용했다.
- Llama-3.2-3B-Instruct BF16, revision `0cb88a4f764b7a12671c53f0838cd831a0843b95`. 기존 환경의 모델 파일 8개 해시와 일치한다.
- KV 13,713,014,784 bytes, 7,472블록 × 16토큰, 동시 실행 64개, 문맥 길이 16,384토큰, batch token 한도 4,096.
- 같은 180세션·1,800요청 입력과 시작 일정을 사용한다. Chat 60세션·600요청, Agent 120세션·1,200요청이며 세션당 10턴이다. 응답 완료 후 Chat 20초·Agent 1초를 기다린다.
- 앱 간 캐시는 분리하고 동일 앱의 세션 간 공유를 허용한다. 두 구성은 새 서버에서 각각 3회 예열 후 캐시·정책 상태를 초기화하고 각 1회 측정했다. 새 요청은 총 3,600개이며, 비교에 쓰는 보존 기준 요청은 1,800개다.
- 실행 엔진: `d9c9edd1438f9af0a82c693ec07ceb1cb69604e0`. 실행 하네스: `459acaf439f8bd4cd22b9357f2b0e73627657a58`. 설치된 vLLM 패키지 버전 문자열 대신 runtime의 Git revision과 manifest의 소스 해시로 실행 코드를 식별한다.

## 전체 결과

| 구성 | 평균 TTFT (ms) | p95 TTFT (ms) | 적중률 (%) |
| --- | ---: | ---: | ---: |
| QuotaServe (기준) | 402.35 | 1,772.83 | 66.519 |
| 유휴 세션 수요 제외 | 418.62 | 1,510.22 | 64.773 |
| 요청 간격 guard 제외 | 684.45 | 2,607.27 | 53.388 |

## 앱별 결과

| 앱 | 구성 | 평균 TTFT (ms) | p95 TTFT (ms) | 적중률 (%) |
| --- | --- | ---: | ---: | ---: |
| Chat | QuotaServe (기준) | 533.47 | 2,143.84 | 26.539 |
| Chat | 유휴 세션 수요 제외 | 554.06 | 2,250.40 | 16.823 |
| Chat | 요청 간격 guard 제외 | 875.32 | 3,251.69 | 26.654 |
| Agent | QuotaServe (기준) | 336.79 | 953.91 | 75.166 |
| Agent | 유휴 세션 수요 제외 | 350.90 | 1,003.61 | 75.144 |
| Agent | 요청 간격 guard 제외 | 589.02 | 2,335.58 | 59.171 |

## 관측과 해석

유휴 수요 제외의 전체 평균 TTFT는 기준보다 4.04% 높았다. Chat 적중률은 26.539%에서 16.823%로 변했다. 반면 전체 p95 TTFT는 기준보다 낮아, 모든 지표가 같은 방향으로 변한 것은 아니다.

guard 제외의 전체 평균 TTFT는 기준보다 70.11% 높았다. Agent 적중률은 75.166%에서 59.171%로 변했다. 상세 지연과 적중률은 위 표의 앱별 결과를 함께 본다.

![현재 QuotaServe 기준의 두 ablation](figures/gpu_no_retired_ablation.png)

## 회수 경로와 검증

| 구성 | retired 우선 | 요청 간격 guard | quota 후보 | pressure fallback | 총 회수 |
| --- | ---: | ---: | ---: | ---: | ---: |
| QuotaServe (기준) | 0 | 24,867 | 24,483 | 6,203 | 55,553 |
| 유휴 세션 수요 제외 | 0 | 33,120 | 23,764 | 1,360 | 58,244 |
| 요청 간격 guard 제외 | 0 | 0 | 57,822 | 17,497 | 75,319 |

- 두 새 구성의 retired 회수는 모두 0이며, guard 제외 구성의 `quotaserve_reuse`도 0이다. 카운터는 선택 경로이며 그 자체가 성능 기여를 뜻하지 않는다.
- GPU 정책·원본 대조·scheduler admission 회귀 테스트 68개 통과. 실험 하네스 테스트 10개 통과. 비교 기준 선택과 잘못된 기준 거부도 로컬 하네스 테스트에서 검증했다.
- archive와 파일별 SHA-256, 실행 소스 15개, 모델 파일 8개를 검증했다. 요청별 입력·출력 길이와 저장 요약 지표를 재계산해 대조했다.
- 사용자 요청으로 기준 재측정은 완료 전에 중단했다. `gpu_no_retired_ablation_setup/cancelled_reference/`와 취소 이유를 보존하며, 이 부분 실행은 집계에 포함하지 않는다. 기존 기준 측정의 값을 그대로 사용한다.

## 해석의 한계

정책별 1회 측정이며 기준은 이전 실행을 재사용한다. 모든 구성을 같은 시점에 반복·교차 측정한 결과가 아니므로, 실행 변동성과 통계적 유의성을 확정하지 않는다. 고정 요청 간격과 기존 평가 입력에 대한 관측이며 별도의 일반화 검증은 하지 않았다. 생성 출력은 다음 턴 입력에 넣지 않고 입력과 원본 출력 길이를 고정한다.

## 자료

- [새 두 구성 실행 명세](../004_serving_experiments/results/gpu_no_retired_ablation/manifest.json)
- [재집계와 명시적 기준](../004_serving_experiments/results/gpu_no_retired_ablation_comparison.json)
- [검증 결과](../004_serving_experiments/results/gpu_no_retired_ablation_validation.json)
- [GPU·모델·패키지·소스 환경](../004_serving_experiments/results/gpu_no_retired_ablation_setup/runtime.json)
- [배포·기준 재사용·중단 이력](../004_serving_experiments/results/gpu_no_retired_ablation_setup/deployment.json)
- [GPU 테스트 로그](../004_serving_experiments/results/gpu_no_retired_ablation_setup/policy-tests.log)
- [보존 기준값의 원자료](../004_serving_experiments/results/gpu_extensions/r0_quotaserve_no_retired/summary.json)
- [실행·집계·그림 생성 방법](../004_serving_experiments/README.md)

사용자 지시에 따라 인스턴스와 접속 리소스는 유지하며 자동 정지를 예약하지 않는다.
