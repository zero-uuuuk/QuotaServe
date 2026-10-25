# QuotaServe: 세션 수요 기반 다중 애플리케이션 KV 캐시 관리

QuotaServe: KV Cache Management Based on Session Demand for Shared LLM Serving

## 요 약

동일한 대규모 언어 모델(LLM)을 공유하는 Chat·Agent 앱에서 전역 LRU 정책은 요청 간격이 긴 앱의 키-값(KV) 캐시를 먼저 회수해 후속 요청의 재계산을 늘릴 수 있다. 본 연구는 후속 요청을 기다리는 세션도 수요에 포함하는 QuotaServe를 제안한다. QuotaServe는 세션별 KV 캐시 사용량을 합산해 앱별 소프트 할당량을 계산하고, 관측한 요청 간격을 반영해 회수 대상을 선택한다. vLLM에서 180개 세션의 1,800개 요청을 재생한 결과, 전역 LRU 대비 Chat 캐시 적중률은 9.75%p 증가하고 전체 평균 첫 토큰 응답 시간(TTFT)은 5.25% 감소하였다.

## 1. 서론

대규모 언어 모델(LLM)은 사용자와 대화하는 Chat과 도구를 호출하며 작업을 수행하는 Agent 등의 방식으로 활용된다. 동일한 모델을 사용하는 앱들은 서빙 인스턴스를 공유하여 요청을 함께 처리할 수 있다[1]. 두 방식 모두 이전 이력을 후속 요청에 포함하므로, 접두부의 키-값(KV) 캐시를 재사용하면 첫 토큰 응답 시간(TTFT)을 줄일 수 있다[2].

Chat 중심 앱이 사용자의 입력을 기다리는 동안, 도구 실행 시간이 짧은 Agent 중심 앱은 요청을 반복한다[3]. 이때 새 KV 캐시를 할당할 공간이 부족하면 전역 LRU(least recently used) 정책은 오래 사용되지 않은 Chat 중심 앱의 캐시를 먼저 회수할 수 있다. 해당 앱의 후속 요청을 처리할 때 회수된 접두부를 다시 계산해야 하므로 TTFT가 증가한다.

같은 세션의 후속 요청은 이전 이력을 다시 사용하므로, 대기 시간이 긴 세션의 KV 캐시도 보존할 필요가 있다. 따라서 대기 중인 세션까지 최근 캐시 사용량을 합산해 앱별 수요를 추정하고, 이를 캐시 보존량에 반영한다.

본 연구는 추정한 앱별 수요로 소프트 할당량(soft quota)을 계산하고 KV 캐시 회수를 조정하는 QuotaServe를 제안한다. vLLM[4]에 구현하여 180개 세션의 1,800개 요청을 재생한 결과, 전역 LRU 대비 Chat 중심 앱의 캐시 적중률은 9.75%p 증가하고 전체 평균 TTFT는 5.25% 감소하였다.

## 2. 배경 및 관련 연구

접두부 캐싱(prefix caching)은 이전 요청에서 계산한 KV 캐시를 보존하고, 새 요청의 입력 접두부가 일치하면 이를 재사용해 재계산을 줄인다[2]. 요청이 완료된 뒤에도 캐시를 보존할 수 있지만, 새 요청에 필요한 공간이 부족하면 사용 중이지 않은 캐시를 회수해야 한다. vLLM의 기본 LRU 정책은 이 중 오래 사용되지 않은 캐시부터 회수한다[5].

Memshare[6]는 DRAM key-value 캐시에서 앱별 예약 공간을 보장하고, 캐시 공간 증가에 따른 적중률 개선을 추정해 나머지 공간을 배분한다. QuotaServe는 대기 중인 세션을 포함한 최근 KV 사용량으로 앱별 수요를 추정해 소프트 할당량을 계산한다.

UniCache[7]는 요청 간격, 접두부 내 토큰 위치, 점유 용량 대비 적중 기여를 바탕으로 LLM 접두부 캐시의 회수 우선순위를 정한다. QuotaServe는 세션 수요로 계산한 앱별 소프트 할당량을 기준으로, 이를 초과해 점유한 앱의 캐시를 우선 회수한다.

한편, Pensieve[8]와 CachedAttention[9]은 메모리·저장장치 계층에 KV 캐시를 보존하고, 후속 요청에서 이를 재사용해 재계산을 줄인다.

## 3. QuotaServe

QuotaServe는 세션 수요 추적, 할당량 계산, 캐시 회수로 구성된다(그림 1). 세션별 KV 캐시 수요를 앱별로 합산해 소프트 할당량을 계산하고, 캐시 공간이 부족하면 이 할당량을 기준으로 회수 대상을 선택한다. 할당량 계산과 회수 절차는 부록의 알고리즘으로 제시한다.

![QuotaServe의 개요](figures/quotaserve_submission_overview_draft.svg)

**그림 1. QuotaServe의 개요.** 유휴 세션을 포함한 KV 캐시 수요로 앱별 소프트 할당량을 계산하고, 할당량과 관측한 요청 간격을 바탕으로 회수 대상을 선택한다.

### 3.1 세션 수요 추적

세션 수요 추적기는 요청이 대기하거나 실행 중인 세션뿐 아니라, 후속 요청을 기다리는 유휴 세션도 수요 계산에 포함한다. 세션별 수요는 최근 정상 완료 요청의 KV 캐시 사용량을 기준으로 한다. 새 요청의 프롬프트 처리에 필요한 캐시 용량이 최근 사용량보다 크면, 세션 수요를 해당 용량으로 설정한다. 요청이 정상 완료되면 해당 요청의 사용량으로 갱신한다.

추적기는 같은 세션의 직전 응답 완료부터 다음 요청 도착까지의 시간을 요청 간격으로 관측한다. 앱별 KV 캐시 사용량 평균과 요청 간격의 평균·분산은 지수 가중 이동 평균(exponentially weighted moving average, EWMA)으로 갱신한다. 이 중 평균 요청 간격의 일정 배수를 기준으로 유휴 만료 시간을 정한다. 응답 완료 후 이 시간 동안 후속 요청이 없는 세션은 수요 계산에서 제외한다.

### 3.2 할당량 계산

할당량 계산기는 추적 중인 세션의 수요를 앱별로 합산한다. 앱별 수요의 합이 전체 KV 캐시 용량 이내이면 앱별 수요를 그대로 소프트 할당량으로 설정한다. 용량을 초과하면 앱별 수요에 비례해 할당량을 축소하여 전체 합이 캐시 용량을 넘지 않도록 한다.

최근 사용량과 프롬프트 추정치가 모두 없는 세션에는 해당 앱의 평균 KV 캐시 사용량을 적용한다. 해당 앱의 관측값도 없으면 다른 앱의 평균을, 모든 앱에 관측값이 없으면 전체 KV 캐시 용량을 앱 수로 나눈 값을 사용한다. 추적 중인 세션이 없는 앱에도 같은 기준으로 세션 하나에 해당하는 수요를 적용한다.

### 3.3 캐시 회수

캐시 회수 제어기는 추적 중인 세션별로 최근 정상 완료 요청이 사용한 캐시를 기록한다. 새 KV 캐시를 위한 공간이 필요하면 빈 공간을 먼저 사용한다.

빈 공간이 없으면 할당량을 초과한 앱에서 가장 오래 사용되지 않은 캐시를 회수 후보로 선택한다. 다만 후보가 마지막으로 사용된 뒤, 해당 앱의 요청 간격을 바탕으로 정한 시간이 아직 지나지 않았다면 전역 LRU로 회수 대상을 다시 선택한다. 후보가 없는 경우에도 전역 LRU를 적용한다.

모든 단계에서 요청이 사용 중이지 않은 캐시만 회수한다. 전역 LRU 적용 시에는 할당량 이내인 앱의 캐시도 회수할 수 있다.

## 4. 평가

### 4.1 실험 설정

vLLM V1에서 NVIDIA A10G 24 GB GPU 한 장으로 Llama-3.2-3B-Instruct를 BF16으로 서빙한다. KV 캐시는 16토큰 크기의 블록 7,472개(약 12.77 GiB)이며, 동시 실행 요청은 최대 64개, 문맥 길이는 최대 16,384토큰이다.

QuotaServe의 EWMA 갱신 계수는 0.2, 초기·최소 유휴 만료 시간은 각각 60초와 5초, 평균 요청 간격에 대한 만료 시간 배율은 3이다.

ShareGPT[10]의 Chat 세션 60개와 Terminal-Bench[11] 실행 이력의 Agent 세션 120개에서 세션마다 10턴씩, 총 1,800개 요청을 재생한다. 사용자 입력과 도구 실행에 따른 요청 간격 차이[7]를 모사하기 위해, 응답 완료 후 다음 요청까지 Chat은 20초, Agent는 1초의 고정 대기 시간을 둔다.

세션 시작 일정은 고정된 난수 시드와 평균이 1초인 지수분포에서 추출한 도착 간격으로 생성하여 모든 정책에 동일하게 적용한다. 각 턴의 입력은 원본 이력으로 고정하고, 출력 토큰 수는 원본 응답의 토큰 수에 맞춘다. 요청 간격 설정과 마지막 턴 여부는 QuotaServe에 전달하지 않는다.

QuotaServe를 전역 LRU, LFU(least frequently used), FIFO(first in, first out), UniCache[7]와 비교한다. 모든 정책에서 앱 간 캐시를 분리하고, 동일 앱의 세션 간 접두부 공유를 허용한다. 예열 후 캐시와 정책 상태를 초기화하고 각 정책을 실행한다.

TTFT는 요청 전송부터 첫 출력 토큰 수신까지의 시간으로 측정한다. 캐시 적중률은 전체 입력 토큰 중 재사용된 토큰의 비율로 계산하며, 캐시가 없는 초기 요청도 포함한다.

### 4.2 결과

표 1과 같이 QuotaServe는 전역 LRU 대비 전체 평균 TTFT를 5.25% 줄이고, 캐시 적중률을 1.88%p 높였다.

**표 1. 정책별 성능(각 1회 실행).** Chat 요청 600개와 Agent 요청 1,200개를 포함한다. 평균과 p95(95번째 백분위수)는 TTFT를 나타내며, 각 대상에서 지표별 최선값을 굵게 표시하였다.

| 대상 | 정책 | 평균(ms) | p95(ms) | 적중률(%) |
| --- | --- | ---: | ---: | ---: |
| 전체 | LRU | 424.64 | **1,632.36** | 64.638 |
| 전체 | LFU | 1,763.01 | 6,526.52 | 34.205 |
| 전체 | FIFO | 1,189.33 | 4,749.14 | 41.553 |
| 전체 | UniCache | 460.86 | 1,739.69 | 63.108 |
| 전체 | QuotaServe | **402.35** | 1,772.83 | **66.519** |
| Chat | LRU | 557.68 | **2,118.73** | 16.793 |
| Chat | UniCache | 628.77 | 2,604.00 | 5.252 |
| Chat | QuotaServe | **533.47** | 2,143.84 | **26.539** |
| Agent | LRU | 358.12 | 1,099.49 | 74.987 |
| Agent | UniCache | 376.91 | 992.93 | **75.622** |
| Agent | QuotaServe | **336.79** | **953.91** | 75.166 |

Chat 캐시 적중률은 9.75%p 높아지고 평균 TTFT는 4.34% 감소했으며, p95 TTFT는 1.19% 증가하였다. Agent 평균 TTFT는 5.95% 감소하고, 캐시 적중률은 0.18%p 높아졌으며 p95 TTFT는 13.24% 감소하였다. 본 실험은 고정된 요청 간격을 사용했으므로, 다양한 요청 간격에서 추가 검증이 필요하다.

### 4.3 Ablation Study

두 설계 요소의 영향을 확인하기 위해, 유휴 세션을 수요 합산에서 제외한 구성(*w/o idle demand*)과 요청 간격 조건에 따른 전역 LRU 재선택을 생략한 구성(*w/o reuse guard*)을 QuotaServe와 비교하였다. 나머지 동작과 실험 조건은 동일하게 유지하였다.

![설계 요소 제거 실험 결과](figures/gpu_no_retired_ablation.svg)

**그림 2. 유휴 세션 수요 반영과 요청 간격 기반 회수 조정에 대한 ablation 결과.**

그림 2와 같이 유휴 세션 수요를 제외하면 Chat 캐시 적중률은 9.72%p 감소하고 전체 평균 TTFT는 4.04% 증가하였다. 요청 간격 기반 회수 조정을 제외하면 Agent 캐시 적중률은 16.00%p 감소하고 전체 평균 TTFT는 70.11% 증가하였다.

## 5. 결론

본 연구는 요청 간격이 다른 Chat·Agent 앱이 KV 캐시를 공유할 때 대기 중인 세션의 캐시가 우선 회수되는 문제를 다루었다. QuotaServe는 후속 요청을 기다리는 세션까지 수요에 포함해 앱별 소프트 할당량을 계산하고, 이를 관측한 요청 간격과 함께 회수 기준으로 사용한다. vLLM에서 Chat·Agent 요청을 함께 재생한 결과, 전역 LRU 대비 Chat 캐시 적중률을 9.75%p 높이고 전체 평균 TTFT를 5.25% 줄였다.

## 참고문헌

[1] C. Lin et al., “[Parrot: Efficient Serving of LLM-based Applications with Semantic Variable](https://www.usenix.org/conference/osdi24/presentation/lin-chaofan),” *Proc. USENIX OSDI*, pp. 929–945, 2024.

[2] L. Zheng et al., “[SGLang: Efficient Execution of Structured Language Model Programs](https://proceedings.neurips.cc/paper_files/paper/2024/hash/724be4472168f31ba1c9ac630f15dec8-Abstract-Conference.html),” *Advances in Neural Information Processing Systems*, vol. 37, 2024.

[3] Anthropic, “[Optimizing for cost and intelligence](https://platform.claude.com/docs/en/about-claude/models/optimizing-for-cost-and-intelligence),” *Claude Platform Documentation*, accessed Oct. 25, 2026.

[4] W. Kwon et al., “[Efficient Memory Management for Large Language Model Serving with PagedAttention](https://doi.org/10.1145/3600006.3613165),” *Proc. SOSP*, pp. 611–626, 2023.

[5] vLLM, “[Automatic Prefix Caching](https://docs.vllm.ai/en/latest/design/prefix_caching/),” *vLLM Documentation*, accessed Oct. 25, 2026.

[6] A. Cidon et al., “Memshare: a Dynamic Multi-tenant Key-value Cache,” *Proc. USENIX ATC*, pp. 321–334, 2017.

[7] B. Ouyang, Y. Qiao, and J. Xing, “UniCache: Unifying Prefix Cache Eviction for Heterogeneous LLM Serving Workloads,” *Proc. ACM Meas. Anal. Comput. Syst.*, vol. 10, no. 2, Article 54, pp. 1–27, 2026.

[8] L. Yu, J. Lin, and J. Li, “Stateful Large Language Model Serving with Pensieve,” *Proc. EuroSys*, pp. 144–158, 2025.

[9] B. Gao et al., “Cost-Efficient Large Language Model Serving for Multi-turn Conversations with CachedAttention,” *Proc. USENIX ATC*, pp. 111–126, 2024.

[10] ShareGPT, “[ShareGPT](https://sharegpt.com/),” accessed Oct. 25, 2026.

[11] M. A. Merrill et al., “[Terminal-Bench: Benchmarking Agents on Hard, Realistic Tasks in Command Line Interfaces](https://arxiv.org/abs/2601.11868),” *arXiv preprint arXiv:2601.11868*, 2026.

## 부록

QuotaServe는 vLLM V1에서 요청 도착·완료 시 앱·세션 상태를 갱신한다. 세션이 사용한 캐시는 (블록 ID, 해시)로 식별하고, 회수 가능한 캐시는 앱별 LRU 목록으로 관리한다.

`C`와 `Q[a]`는 각각 전체 KV 캐시 용량과 앱별 할당량이며, 사용량과 할당량의 단위는 블록이다. `Last(s)`와 `Prompt(s)`는 각각 최근 정상 완료 요청의 사용량과 새 프롬프트의 추정 사용량이며, 관측값이 없으면 0이다. `Fallback(a)`는 3.2절에 따른 대체값이다. `LargestRemainder`는 정수 부분을 배분한 뒤 소수 부분이 큰 앱부터 남은 블록을 배분한다.

빈 블록이 없으면 요청 참조 수가 0인 캐시에서 회수 대상을 선택한다. `ReuseWindow(a)`는 `min(유휴 만료 시간, 평균 요청 간격 + 2 × 표준편차)`이며, 앱 `a`의 요청 간격 관측값이 없으면 0이다. `ReleasedAt(b)`는 캐시 `b`의 마지막 요청 참조 해제 시각이다.

**알고리즘: 수요·할당량 계산 및 회수 대상 선택**

```text
function ComputeDemand(a):
    total ← 0
    for s in Sessions(a):
        d ← max(Last(s), Prompt(s))
        total ← total + (d if d > 0 else Fallback(a))
    return total if Sessions(a) ≠ ∅ else Fallback(a)

function UpdateQuotas():
    for a in Apps: Q[a] ← ceil(ComputeDemand(a))
    if sum(Q) > C: Q ← Q × C / sum(Q)
    Q ← LargestRemainder(Q)

function SelectVictim(a, t):  // LRU(∅) = ∅
    b ← LRU(OverQuota(a))  // 새 할당을 반영한 초과 앱
    if b ≠ ∅:
        age ← t − ReleasedAt(b)
        if age ≥ ReuseWindow(Owner(b)): return b
    return LRU(Unreferenced)  // 요청 참조 수 0
```
