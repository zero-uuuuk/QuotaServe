# QuotaServe:

## Abstract


---

## 1. Introduction

### 1.1 Mixed-Application LLM Serving

범용 대규모 언어 모델(large language model, LLM)은 입력 지시와 도구 구성을 달리하여 대화 응답, 코드 작성, 도구를 이용한 작업 수행 등 여러 용도로 활용할 수 있다 [6]. 동일한 모델을 사용하는 애플리케이션들이 서빙 인스턴스를 공유하면, 가중치의 중복 적재를 줄이고 요청을 함께 배치하여 연산 자원을 활용할 수 있다 [1]. 또한 애플리케이션을 별도로 운영하더라도, 부하 편차에 따른 자원 활용 저하를 줄이기 위해 서빙 인스턴스 풀을 공유하면 서로 다른 애플리케이션의 요청이 동일한 인스턴스로 라우팅될 수 있다 [10, 23]. 본 연구는 동일한 모델을 사용하는 대화형 애플리케이션(Chat)과 에이전트 애플리케이션(Agent)이 하나의 서빙 인스턴스를 공유하는 환경을 대상으로 한다.

Chat과 Agent는 이전 대화나 작업 이력을 후속 요청에 포함한다. key-value(KV) 캐시에 이전 요청의 상태를 보관하면, 동일한 입력 접두부(prefix)의 KV 상태를 재사용하여 입력 처리(prefill)의 중복 계산을 줄일 수 있다 [1, 7, 8]. 그러나 공유 KV 메모리 풀에서는 한 애플리케이션의 공간 수요가 증가할 때 다른 애플리케이션의 캐시가 회수될 수 있다. 따라서 접두부의 재사용을 위해서는 후속 요청이 도착할 때까지 해당 상태를 보존해야 한다.

### 1.2 Cross-Application KV Cache Interference

Chat과 Agent는 응답 완료부터 같은 세션의 다음 요청까지의 대기 시간이 다를 수 있다. Chat은 사용자가 응답을 읽고 후속 입력을 작성하는 동안 기다리지만, Agent는 모델이 생성한 도구 호출을 실행하고 그 결과를 문맥에 추가하여 다음 요청을 생성한다 [5]. 이러한 자동 실행 구간에서는 도구 처리가 끝나면 모델을 다시 호출할 수 있으므로, 파일 조회나 짧은 명령 실행처럼 도구 실행 시간이 짧은 작업에서는 Agent의 후속 요청 대기 시간이 Chat보다 짧아질 수 있다.

Global least recently used(LRU) 정책은 애플리케이션 구분 없이 회수 가능한 KV 블록 중 가장 오래 사용되지 않은 블록을 우선 회수한다 [2]. Figure 1은 이때 발생할 수 있는 애플리케이션 간 KV 캐시 간섭을 보여 준다. Chat이 후속 입력을 기다리는 동안 Agent는 기존 접두부를 재사용하면서 도구 실행 결과와 생성 출력을 문맥에 추가한다. 공간이 부족해지면 Agent의 추가 블록을 할당하기 위해 Chat의 캐시가 회수될 수 있다. 이후 Chat의 후속 요청은 회수된 접두부를 다시 계산해야 하므로, 첫 토큰 응답 시간(time to first token, TTFT)이 증가할 수 있다.

![Global LRU에서 발생하는 애플리케이션 간 KV 캐시 간섭](figures/001_cross_application_cache_interference.png)

*Figure 1. Global LRU에서의 애플리케이션 간 KV 캐시 간섭 예시. (a) Chat이 응답 완료 후 20초 동안 후속 입력을 기다리는 사이, Agent는 도구 실행을 포함해 1초를 기다린 뒤 다음 요청을 생성한다. (b) 점선은 각 이벤트와 해당 시점의 캐시 상태를 연결한다. 6개 블록의 공유 캐시에서 Agent 세션 B는 B1–B2를 재사용하고 B3–B4를 추가한다. 이때 가장 오래 사용되지 않은 Chat의 C1–C2가 회수되어, Chat의 후속 요청에는 해당 접두부의 재계산이 필요하다. A와 B는 서로 다른 Agent 세션이며, 블록 배치는 LRU 순서를 나타내지 않는다. 요청 처리 시간은 생략하였고, 세로 간격은 실제 시간에 비례하지 않는다.*

### 1.3 QuotaServe Overview

본 연구는 공유 KV 캐시의 회수 기준을 애플리케이션별로 조정하는 QuotaServe를 제안한다. Quota는 각 앱의 점유량과 비교하여 회수 후보를 정하는 기준 블록 수다. 고정된 quota는 KV 사용량과 세션 수의 변화를 반영하기 어렵고, 요청 빈도에 비례한 배분은 후속 요청을 오래 기다리는 앱에 작은 quota를 부여할 수 있다. QuotaServe는 세션별 최근 KV 블록 사용량과 새 요청의 입력 토큰 수로 필요한 블록 수를 추정하고, 이를 앱별로 합산하여 quota를 계산한다.

후속 입력이나 도구 실행 결과를 기다리는 세션도 다음 요청에서 캐시를 재사용할 수 있으므로 합산에 포함한다. 이러한 세션을 quota 계산에 포함하는 기간은 idle timeout으로 정하며, 관측한 후속 요청 대기 시간에 따라 갱신한다.

빈 블록이 없으면 회수 가능한 캐시 중 추적 중인 세션과 연결되지 않은 블록을 우선 회수한다. 이후 quota 초과 앱에서 LRU 후보를 선택하고, 관측한 후속 요청 대기 시간에 따라 global LRU로 전환한다. Quota는 이 과정에서 사용하는 조건부 기준(soft quota)이며, 앱의 블록 할당량을 제한하지 않는다. 구체적인 회수 조건은 §3.4에서 설명한다.

QuotaServe를 vLLM에 구현하고 ShareGPT·Terminal-Bench의 180개 세션을 GPU에서 재생하여 네 정책을 비교하였다. QuotaServe는 global LRU 대비 전체 평균 TTFT가 2.57% 감소하고 캐시 적중률은 1.46%p 증가하였다. 특히 Chat의 적중률은 9.80%p 증가했으며, Agent의 적중률과 p95 TTFT는 소폭 악화되었다.

본 연구의 기여는 다음과 같다.

1. **세션별 KV 사용량과 입력 토큰 수에 기반한 동적 quota 계산.** 후속 요청을 기다리는 세션까지 포함하여 필요한 KV 블록 수와 세션 수를 배분에 반영한다.
2. **세션 상태와 후속 요청 대기 시간을 반영한 KV 캐시 회수 정책.** 세션과 캐시의 연결 관계, quota 초과 여부와 관측한 대기 시간을 함께 고려하여 회수 대상을 선택한다.
3. **여러 세션이 동시에 진행되는 혼합 서빙 환경에서의 평가.** Chat과 Agent가 모두 접두부를 재사용하는 조건에서 LRU·LFU·FIFO와 비교하고, 앱별 TTFT·캐시 적중률과 블록 회수를 분석하였다.

---

## 2. Background and Motivation

### 2.1 Prefix Caching and KV Cache Eviction

자기회귀 LLM의 KV 상태는 해당 토큰까지의 입력 문맥에 의존한다. 동일한 모델과 실행 조건에서 입력 접두부가 일치하면, 이전 요청의 KV 상태를 재사용하여 prefill의 중복 계산을 줄일 수 있다 [1, 7, 8, 22]. 블록 단위로 KV 메모리를 관리하는 vLLM에서는 하나의 블록이 정해진 수의 토큰에 대응하며, 이 토큰 수를 채운 블록을 접두부 재사용 대상으로 등록한다 [1, 2]. 요청이 완료되어 참조가 해제된 뒤에도 블록을 캐시에 보관할 수 있지만, 다른 요청에 공간이 필요하면 회수 대상이 된다. 실행 중인 요청이 참조하는 블록은 회수할 수 없다 [2].

캐시 회수 정책은 공간이 부족할 때 제거할 항목을 결정한다. FIFO(first-in, first-out)는 삽입된 지 가장 오래된 항목을, LRU(least recently used)는 마지막 접근 이후 가장 오래 지난 항목을 우선 회수한다 [9]. LRU는 vLLM의 자동 접두부 캐싱과 SGLang의 RadixAttention 등 대표적인 LLM 서빙 시스템에서 접두부 캐시(prefix cache)의 회수 정책으로 사용된다 [2, 8].

### 2.2 LLM-based Application

LLM 애플리케이션의 대표적인 활용 형태에는 사용자와 대화를 이어가는 Chat, 여러 처리 단계를 연결하는 Workflow, 도구를 활용하여 작업을 수행하는 Agent가 있다 [8, 17]. Chat은 사용자의 입력에 응답하고 후속 입력을 기다리는 대화 구조를 갖는다. Anthropic은 LLM과 도구를 사전에 정의된 코드 경로로 연결하는 Workflow와, 모델이 실행 과정과 도구 사용을 동적으로 결정하는 Agent를 구분한다 [17]. 이러한 구성은 애플리케이션의 목적에 따라 결합될 수 있다.

Agent는 대화 형태의 모델 호출에 도구 실행을 결합하여, 작업을 계획하고 실행 결과를 바탕으로 다음 행동을 결정하는 과정을 반복한다. ReAct는 추론과 행동, 외부 환경의 관측을 연결하는 대표적인 접근이다 [5]. Chat과 Agent는 주로 여러 턴에 걸쳐 상호작용하며, 각각 이전 대화와 작업 이력을 후속 요청의 입력에 포함한다. 이러한 멀티턴 구조에서는 공통 접두부의 KV 상태를 재사용하여 높은 캐시 적중률을 기대할 수 있다 [8]. 그러나 Chat은 사용자의 후속 입력을 기다리는 반면, Agent는 도구 실행 결과에 따라 다음 호출을 진행하므로 접두부를 재사용하는 간격은 서로 다를 수 있다. Figure 2는 사용자 입력과 도구 실행이라는 서로 다른 대기 원인의 시간 규모를 보여 준다 [19, 20].

![Chat의 후속 요청 대기 시간과 Agent의 도구 실행 시간](figures/002_waiting_time.png)

*Figure 2. Chat과 Agent의 후속 호출에 영향을 주는 대기 시간. Chat은 BurstGPT의 동일 세션·동일 모델에서 연속된 성공 요청 171,431쌍에 대해 응답 완료부터 다음 요청까지의 간격을 집계하였다 [19]. Agent는 TraceLab의 개별 도구 실행 시간 집계값을 사용하였다 [20, Table 7]. 원과 마름모는 각각 중앙값과 p90이며, 가로축은 로그 척도다.*

Figure 3은 ShareGPT 대화와 Terminal-Bench 작업 이력에 대한 기존 워크로드 특성 분석을 보여 준다. 분석 표본에서 두 워크로드는 비슷한 규모의 입력 토큰 수를 보였으며, 요청별 평균 캐시 적중률은 각각 70.7%와 75.8%로 나타났다. 이처럼 두 워크로드 모두 접두부 재사용의 여지가 크므로, 혼합 서빙에서는 후속 요청이 도착할 때까지 캐시를 보존하는 것이 중요하다. 여러 세션이 함께 진행되면 응답을 기다리는 요청과 다음 입력을 기다리는 세션이 공존한다. 따라서 실행 중인 요청 수만으로 보존할 문맥의 수요를 판단하기 어렵다.

![ShareGPT와 Terminal-Bench의 입력 토큰 수와 평균 KV 캐시 적중률](figures/003_workload_characteristics.png)

*Figure 3. ShareGPT와 Terminal-Bench의 워크로드 특성. 각 워크로드의 성공 요청 1,000건에 대한 입력 토큰 수의 히스토그램(왼쪽)과 요청별 KV 캐시 적중률의 산술평균(오른쪽).*

### 2.3 Instance Sharing in LLM Serving

인스턴스별로 KV 캐시를 보관하는 환경에서는 후속 요청을 기존 접두부가 남아 있는 인스턴스로 보내면 재계산을 줄일 수 있다. 그러나 캐시 적중만을 우선하면 일부 인스턴스에 부하가 집중되므로, 요청 배치에는 캐시 재사용과 부하 분산을 함께 고려해야 한다 [10, 18, 21]. 마찬가지로, 동일 모델을 사용하는 애플리케이션별로 인스턴스 풀을 분리하면 캐시를 독립적으로 보존할 수 있지만, 애플리케이션 간 부하 차이에 따라 일부 풀에 대기가 집중되고 다른 풀의 자원은 유휴 상태로 남을 수 있다. 따라서 자원을 효율적으로 활용하기 위해 애플리케이션들이 인스턴스 풀을 공유하면, 하나의 인스턴스가 여러 애플리케이션의 요청을 함께 처리하게 된다.

Figure 4는 Mooncake의 Conversation과 Tool & Agent 트레이스를 혼합하여 8개 인스턴스에서 재생한 시뮬레이션 결과다 [11]. 이 조건에서 캐시 우선 정책은 부하 우선 정책보다 적중률과 부하 편차가 모두 높았으며, 두 요소를 함께 고려한 정책은 그 사이의 절충을 보였다. 상세 조건은 Appendix B에 제시한다.

![KV 캐시 재사용과 인스턴스 간 부하 편차의 관계](figures/004_cache_load_tradeoff.png)

*Figure 4. 라우팅 정책에 따른 KV 캐시 재사용과 부하 편차. 적중률은 전체 입력 토큰 중 재사용된 토큰의 비율이다. 부하 편차는 요청 도착 시점별로 인스턴스의 미처리 작업 예상 소요 시간에 대한 변동계수(CV, 표준편차/평균)를 구한 뒤 평균한 값이다.*

이렇듯 캐시 적중률을 우선하는 요청 배치는 인스턴스 간 부하 편차를 높일 수 있으므로, 캐시 재사용과 부하 분산을 함께 고려해야 한다. 동일 모델을 사용하는 애플리케이션들이 인스턴스 풀을 공유하는 환경에서는 이러한 배치 과정에서 서로 다른 애플리케이션의 요청이 같은 인스턴스로 유입될 수 있다. 이때 요청 배치 이후에도 공유 KV 공간에서의 캐시 보존을 둘러싼 경쟁이 남는다. QuotaServe는 인스턴스 내부의 애플리케이션별 캐시 보존량을 제어하여 이러한 간섭을 완화한다.

---

## 3. QuotaServe Design

### 3.1 Design Overview

QuotaServe는 각 세션에 필요한 KV 블록 수를 추정하고, 이를 앱별로 합산하여 quota를 계산한다. KV 블록은 일정 수의 토큰에 대한 KV 상태를 저장하는 고정 크기의 메모리 단위다. 세션에 필요한 블록 수의 추정값을 **수요**라 한다. 앱별 **quota**는 캐시 회수 시 앱의 점유량에 적용하는 기준이며, **점유량**은 앱이 현재 보유한 물리 블록 수다. Quota 이내인 앱의 캐시도 global LRU를 적용하는 경우에는 회수할 수 있다(§3.4).

하나의 세션은 같은 대화나 작업을 이어가는 요청들로 구성된다. 예를 들어 “서울 여행 일정을 짜 줘”와 “둘째 날에 박물관을 추가해 줘”는 앞선 대화 문맥을 공유하는 한 세션의 요청이다. 본 연구는 각 세션이 응답을 받은 뒤 다음 요청을 보내며, 여러 세션이 병렬로 진행되는 환경을 다룬다.

요청이 도착하면 스케줄러 큐에서 대기(queued)한 뒤 모델에서 실행(running)된다. 응답이 완료되어 사용자의 입력이나 도구 실행 결과를 기다리는 세션의 상태를 **idle**이라 한다. 이때도 이전 문맥의 캐시는 다음 요청에서 필요할 수 있으므로, QuotaServe는 idle timeout이 지나기 전까지 해당 세션의 수요를 유지한다. Idle timeout이 지나 quota 계산에서 제외된 상태를 **세션 만료**라 한다.

QuotaServe는 Figure 5의 세 구성요소로 이루어진다.

1. **Demand Tracker는 세션 상태와 KV 사용량을 추적한다.** 입력 토큰 수, 완료된 요청이 사용한 KV 블록 수, 후속 요청까지의 대기 시간을 기록한다(§3.2).
2. **Quota Allocator는 앱별 quota를 계산한다.** 세션별로 추정한 KV 블록 수를 합산하고, 전체 수요가 공유 KV 풀의 용량을 넘으면 비례하여 줄인다(§3.3).
3. **Eviction Controller는 할당할 블록을 선택한다.** 빈 블록이 없으면 세션별로 기록한 블록 목록, 앱별 quota와 global LRU 전환 기준을 고려하여 캐시를 회수한다(§3.4).

![세션 수요 추적, quota 계산, 블록 회수로 구성된 QuotaServe](figures/005_quotaserve_overview.png)

*Figure 5. QuotaServe의 구성과 동작 흐름. 요청 도착·완료 시 세션 상태와 quota를 갱신하고, 블록 할당 시 회수할 KV 캐시를 선택한다. 하단의 블록 관리 계층은 실제 점유량, 요청 참조 수, 세션과 캐시 블록의 연결 관계를 관리한다.*

Table 1은 핵심 기호를 정리한다. 앱, 세션, 요청은 각각 $i$, $s$, $r$로 나타내며, 새 블록을 요청한 앱은 $a$로 나타낸다.

| 기호 | 의미 |
| --- | --- |
| $A$ | 서버 설정에서 quota 관리 대상으로 지정한 애플리케이션의 수 |
| $B$ | 공유 KV 풀의 총 물리 블록 수(null 블록 제외) |
| $S_i$ | 앱 $i$에서 quota 계산에 포함하는 세션 집합 |
| $H_i$ | $S_i$ 중 정상 완료 요청의 KV 블록 사용량 $d_s$를 관측한 세션 집합 |
| $K_i$ | $S_i$ 중 $d_s$ 또는 $p_s$가 있어 세션별로 필요한 블록 수를 추정할 수 있는 세션 집합 |
| $d_s$, $p_s$ | 세션 $s$의 최근 정상 완료 요청이 사용한 KV 블록 수와 새 요청의 입력 토큰 수로 추정한 KV 블록 수 |
| $D_i$, $\bar D_i$ | 앱 $i$의 요청당 평균 KV 블록 사용량과, $d_s$·$p_s$가 없을 때 적용할 평균 또는 초기값 |
| $\ell_s$, $g_s$ | 세션 $s$가 idle 상태로 전환된 시각과 그 시각부터 후속 요청 도착까지의 대기 시간 |
| $G_i$, $V_i$, $T_i$ | 앱 $i$에서 관측한 후속 요청 대기 시간의 EWMA 평균·분산과 idle timeout |
| $w_i$, $W$ | 앱 $i$에 필요한 KV 블록 수의 추정값과 모든 앱의 추정값 합 |
| $q_i$ | KV 캐시 회수 시 앱 $i$의 점유량에 적용하는 quota |
| $n_i$ | 앱 $i$가 실제로 점유한 물리 블록 수 |
| $F_i$ | 앱 $i$의 KV 캐시 중 요청 참조 수가 0인 회수 가능 블록 집합 |
| $Z$ | 추적 중인 세션과의 연결이 없어 우선 회수할 수 있는 KV 캐시 블록 집합 |
| $\mathcal E_a$ | 앱 $a$의 신규 할당을 고려할 때 quota를 초과하고, 회수 가능한 블록이 있는 앱 집합 |

*Table 1. QuotaServe의 핵심 기호. KV 블록 사용량, 수요, quota, 점유량의 단위는 KV 블록이다.*

Algorithm 1은 요청 도착·종료와 블록 할당에 따른 동작을 정리한다. ①·②·⑤는 이벤트의 진입점이며, ③·④는 요청 도착·종료 시 호출하는 공통 절차다. 아래 절에서는 같은 번호로 관측값, 계산식과 회수 조건을 설명한다.

**Algorithm 1. QuotaServe의 이벤트별 처리 절차.**

```text
① function OnRequestArrival(i, s, r, t):
    if s가 추적 중인 idle 세션:
        g_s ← t − ℓ_s
        g_s로 G_i, V_i, T_i 갱신
    ExpireSessions(t)                              // ③
    S_i ← S_i ∪ {s}; s를 요청 처리 상태로 전환
    p_s ← r의 입력 토큰 수로 추정한 KV 블록 수
    UpdateQuotas()                                 // ④

② function OnRequestFinish(i, s, r, t):
    if r이 정상 완료 and 사용한 KV 블록 수 > 0:
        d_s ← r이 사용한 고유 물리 KV 블록 수
        H_i ← H_i ∪ {s}; d_s로 D_i 갱신
        세션의 블록 연결을 갱신하고 우선 회수 조건에 따라 Z 갱신
    p_s 제거; s를 idle 상태로 전환; ℓ_s ← t
    ExpireSessions(t)                              // ③
    UpdateQuotas()                                 // ④

③ function ExpireSessions(t):
    for each 앱 i의 idle 세션 s ∈ S_i:
        if t − ℓ_s ≥ T_i:
            S_i ← S_i ∖ {s}; H_i ← H_i ∖ {s}
            d_s와 세션의 블록 연결 제거
            연결이 제거된 블록을 우선 회수 조건에 따라 Z에 등록

④ function UpdateQuotas():
    for each 보호 대상 앱 i:
        K_i ← d_s 또는 p_s가 있는 세션 집합
        D̄_i ← 앱별 평균 또는 초기값
        u_i ← max(1, |S_i|) − |K_i|
        w_i ← max(1, ceil(Σ_{s∈K_i} max(d_s, p_s) + u_i D̄_i))
    W ← Σ_i w_i
    for each 보호 대상 앱 i:
        q̂_i ← w_i · min(1, B / W)
    q̂_i를 정수화하여 q_i 갱신

⑤ function AllocateBlock(a, t) → block:
    if 캐시 내용이 없는 빈 블록이 있음:
        b ← 빈 블록 하나
    else if Z ≠ ∅:
        b ← Z에서 LRU 순서의 첫 블록
    else:
        E_a ← {i | n_i + 1[i = a] > q_i and F_i ≠ ∅}
        b ← 없음
        if E_a ≠ ∅:
            b ← E_a에 속한 앱들의 F_i 중 LRU 순서의 첫 블록
        if b가 없음 or t − b의 마지막 요청 참조 해제 시각 < 소유 앱의 전환 기준:
            b ← 전체 회수 가능 캐시에서 LRU 순서의 첫 블록
    if b가 없음:
        기존 엔진의 메모리 부족 처리 절차 수행
        return 할당 실패
    b에 캐시가 있으면 회수한 뒤 앱 a에 할당
    점유량과 회수 목록 갱신
    return b
```

<details>
<summary>유진 참고</summary>

```text
① 요청 도착 (앱 i, 세션 s, 시각 t)
    추적 중인 idle 세션의 후속 요청이면:
        g_s ← t − ℓ_s; 앱의 G_i, V_i, T_i 갱신
    ③ Timeout 처리(t)
    S_i에 s 등록; idle 상태 해제
    p_s ← 입력 토큰 수로 추정한 KV 블록 수
    ④ Quota 계산

② 요청 종료 (앱 i, 세션 s, 요청 r, 시각 t)
    정상 완료되었고 관측한 KV 블록 수가 0보다 크면:
        d_s ← r이 사용한 고유 물리 KV 블록 수
        H_i에 s 등록; 앱의 평균 D_i 갱신
        세션의 블록 연결을 갱신하고 우선 회수 조건에 따라 Z 갱신
    p_s 제거; s를 idle 상태로 전환; ℓ_s ← t
    ③ Timeout 처리(t)
    ④ Quota 계산

③ Timeout 처리 (현재 시각 t)
    각 idle 세션 s에 대해 t − ℓ_s ≥ T_i이면:
        s를 S_i와 H_i에서 제외; d_s와 세션의 블록 연결 제거
        연결이 제거된 블록을 우선 회수 조건에 따라 Z에 등록

④ Quota 계산
    각 세션에 max(d_s, p_s) 적용; 둘 다 없으면 평균값으로 보완
    세션별 추정값을 합산하여 앱별 w_i 계산
    추적 세션이 없는 앱에는 평균 요청 하나의 기본 수요 부여
    전체 합이 B를 넘으면 비례하여 축소; 정수화하여 q_i 갱신

⑤ 블록 할당 (요청한 앱 a)
    캐시 내용이 없는 빈 블록이 있으면 해당 블록 선택
    그렇지 않고 Z가 비어 있지 않으면 Z에서 LRU 블록 선택
    그렇지 않으면:
        b ← 없음
        E_a ← 할당 후 quota를 초과하고 회수 가능한 블록이 있는 앱들
        E_a가 비어 있지 않으면:
            b ← 해당 앱들의 회수 가능한 블록 중 LRU 후보
        후보 b가 있고 경과 시간이 소유 앱의 전환 기준 이상이면 b 선택
        그렇지 않으면 전체 회수 가능 캐시에서 LRU 블록 선택
    선택한 블록을 할당하고 점유량과 회수 목록 갱신
```

</details>

### 3.2 Demand Tracker

**① 요청 도착(`OnRequestArrival`): 입력 길이와 후속 요청 대기 시간을 반영한다.** 입력 토큰 수로 추정한 KV 블록 수 $p_s$는 요청 완료 전에 늘어난 입력 길이를 quota 계산에 반영한다. 세션 집합 $S_i$에는 큐에서 대기하거나 실행 중인 요청이 있는 세션과 timeout 전의 idle 세션을 포함하며, 도착한 요청의 세션은 식 (1)로 등록한다.

$$
S_i\leftarrow S_i\cup\{s\}.
\tag{1}
$$

추적 중인 idle 세션의 후속 요청이 도착하면, 직전 요청 종료 시각 $\ell_s$부터 도착 시각 $t$까지의 대기 시간 $g_s=t-\ell_s$를 관측한다. 앱별 평균 $G_i$와 분산 $V_i$는 각각 식 (2)와 식 (3)의 지수 가중 이동 평균(EWMA)으로 갱신한다.

$$
G_i\leftarrow
\begin{cases}
g_s,&\text{첫 관측},\\
(1-\alpha)G_i+\alpha g_s,&\text{이후 관측}.
\end{cases}
\tag{2}
$$

$$
V_i\leftarrow
\begin{cases}
0,&\text{첫 관측},\\
(1-\alpha)\left[V_i+\alpha\left(g_s-G_i^{\mathrm{old}}\right)^2\right],&\text{이후 관측}.
\end{cases}
\tag{3}
$$

$\alpha$는 새 관측값의 반영 비율이며, $G_i^{\mathrm{old}}$는 이번 관측을 반영하기 전의 평균이다. Idle timeout은 식 (4)로 정한다.

$$
T_i=
\begin{cases}
T_0,&\text{대기 시간 관측 전},\\
\max(T_{\min},\beta G_i),&\text{대기 시간 관측 후}.
\end{cases}
\tag{4}
$$

$T_0$는 초기 timeout, $T_{\min}$은 최소 timeout, $\beta$는 평균 대기 시간에 곱하는 계수다. 예를 들어 $T_{\min}=5$초, $\beta=3$이면 평균 대기 시간이 20초인 앱의 timeout은 60초, 1초인 앱은 5초가 된다. $G_i$와 $V_i$는 ⑤의 global LRU 전환 기준에도 사용한다.

**② 요청 종료(`OnRequestFinish`): 사용한 KV 블록 수를 기록하고 후속 요청을 기다린다.** $d_s$는 세션 $s$의 최근 정상 완료 요청이 사용한 고유 물리 KV 블록 수다. 재사용한 블록과 새 KV를 저장한 블록을 모두 포함하되, 같은 물리 블록은 한 번만 센다. 일부만 채워진 할당 블록도 한 블록으로 계산한다. 이 값을 관측한 세션의 집합을 $H_i\subseteq S_i$라 하며, 식 (5)로 갱신한다.

$$
H_i\leftarrow H_i\cup\{s\}.
\tag{5}
$$

앱별 요청당 평균 $D_i$에는 식 (6)에 따라 갱신된 $d_s$를 반영한다.

$$
D_i\leftarrow
\begin{cases}
d_s,&\text{첫 유효 관측},\\
(1-\alpha)D_i+\alpha d_s,&\text{이후 관측}.
\end{cases}
\tag{6}
$$

$d_s$는 세션의 최근 사용량이고, $D_i$는 앱에서 완료된 여러 요청의 사용량을 반영한 평균이다. 중단·오류 요청과 관측한 블록 수가 0인 요청은 두 값의 갱신에서 제외한다. 요청 종료 후에는 $p_s$를 제거하고 idle 상태로 전환하지만, $d_s$는 유지하여 후속 요청을 기다리는 세션도 quota 계산에 포함한다.

**③ Timeout 처리(`ExpireSessions`): 추적할 세션을 갱신한다.** 요청 도착·종료 시 $t-\ell_s\ge T_i$인 idle 세션을 $S_i$와 $H_i$에서 제외하고 관측값 $d_s$를 제거한다. 큐에서 대기하거나 실행 중인 요청이 있는 세션에는 이 조건을 적용하지 않는다. 이후 같은 세션의 요청이 도착하면 다시 등록한다. 세션 만료는 quota 계산과 블록 연결에 반영되며, 캐시는 ⑤에서 회수할 때까지 남아 있을 수 있다.

### 3.3 Quota Allocator

**④ Quota 계산(`UpdateQuotas`): 세션별 추정값을 합산하고 풀 용량에 맞춘다.** 세션마다 $d_s$와 $p_s$ 중 큰 값을 사용하며, 없는 값은 0으로 둔다. 두 값 중 하나 이상이 있는 세션 집합 $K_i$는 식 (7)로 정의한다.

$$
K_i=H_i\cup\{s\in S_i\mid p_s>0\}.
\tag{7}
$$

$K_i$에 속하지 않는 세션에는 앱별 평균 $D_i$를 적용한다. $D_i$가 없으면 관측된 앱별 평균들의 산술평균을, 어느 앱에도 관측값이 없으면 $B/A$를 사용한다. $A$는 서버 설정에서 quota 관리 대상으로 지정한 애플리케이션의 수다. 이 순서로 선택한 값을 $\bar D_i$라 한다.

추적 중인 세션이 없는 앱에도 $\bar D_i$만큼의 기본 수요를 부여한다. 이를 반영한 평균값의 계수 $u_i$와 앱별 필요 블록 수 $w_i$는 각각 식 (8)과 식 (9)로 계산한다.

$$
u_i=\max(1,|S_i|)-|K_i|,
\tag{8}
$$
$$
w_i=\max\!\left(1,\left\lceil\sum_{s\in K_i}\max(d_s,p_s)+u_i\bar D_i\right\rceil\right).
\tag{9}
$$

식 (9)의 합산식에서 첫 항은 $K_i$에 속한 세션들의 추정값이고, 두 번째 항은 평균값으로 보완한 부분이다. 예를 들어 다섯 세션 중 세 세션의 추정값이 8·10·16블록이고 나머지 두 세션에 $\bar D_i=10$을 적용하면, $w_i=8+10+16+2\times10=54$블록이다. 합산값은 블록 단위로 올림하고 최소 1블록으로 정한다.

앱별 필요 블록 수의 합을 $W=\sum_i w_i$라 하면, 정수화 전 quota는 식 (10)로 계산한다.

$$
\hat q_i=
\begin{cases}
w_i,& W\le B,\\
w_i\dfrac{B}{W},& W>B.
\end{cases}
\tag{10}
$$

$W\le B$이면 앱별 추정값을 그대로 사용하고, $W>B$이면 $B/W$에 비례하여 줄인다. 예를 들어 두 앱의 추정값이 50블록과 30블록이고 $B=64$이면 quota는 40블록과 24블록이다. 최종 $q_i$는 $\hat q_i$의 정수 부분으로 초기화하고, 합이 $\min(B,W)$가 될 때까지 소수 부분이 큰 앱부터 한 블록씩 추가한다. 동률이면 앱 식별자 순서를 따른다.

실제 점유량 $n_i$는 앱이 현재 보유한 물리 블록을 중복 없이 센 값이다. 여러 세션이 공유하는 블록은 $w_i$에 중복 반영될 수 있지만 $n_i$에는 한 번만 포함된다. Quota는 할당량의 상한이 아니므로 $n_i>q_i$도 허용한다. 세션 식별자가 없는 앱에는 기본 수요를 적용하며, 보호 대상으로 등록되지 않은 앱의 quota는 0이다.

### 3.4 Eviction Controller

**⑤ 블록 할당(`AllocateBlock`): 회수할 KV 캐시와 LRU의 적용 범위를 정한다.** 블록을 현재 사용하는 요청의 수를 요청 참조 수(reference count)라 한다. 앱 $i$에서 이 값이 0인 회수 가능한 캐시 블록 집합을 $F_i$라 한다.

**우선 회수 후보 $Z$.** ②에서는 세션의 블록 연결을 최근 완료 요청이 사용한 블록으로 갱신하고, ③에서는 만료된 세션의 연결을 제거한다. 이 과정에서 세션 연결과 요청 참조가 모두 없어지고, 기존 KV 캐시가 그대로 남아 있는 블록을 $Z$에 등록한다. 새 요청이 다시 사용하는 블록은 $Z$에서 제외한다.

**Quota 초과 후보 $\mathcal E_a$.** 식 (11)은 앱 $a$에 블록 하나를 할당한 뒤의 예상 점유량이 quota를 넘고, 회수 가능한 캐시가 있는 앱들을 나타낸다.

$$
\mathcal E_a=\{i\mid n_i+\mathbf 1[i=a]>q_i,\ F_i\ne\varnothing\}.
\tag{11}
$$

$\mathbf 1[i=a]$는 요청한 앱에만 1블록을 더한다. 따라서 현재 quota만큼 점유한 앱도 새 블록을 요청하면 자신의 캐시가 후보에 포함될 수 있다. 여러 앱이 조건을 만족하면 초과량과 관계없이 후보 블록 전체의 LRU 순서로 선택한다.

**Global LRU 전환 기준.** 후보 블록의 요청 참조 수가 마지막으로 0이 된 뒤 경과한 시간을, 소유 앱 $i$의 기준 $\min(T_i,G_i+2\sqrt{V_i})$와 비교한다. 이 기준은 관측한 대기 시간의 평균과 변동으로 계산한 정책 판단값이며, 대기 시간 관측 전에는 0으로 둔다.

⑤의 선택 순서는 다음과 같다. 블록이 결정되면 해당 단계에서 종료한다.

1. **빈 블록 확인:** 캐시 내용이 없는 빈 블록이 있으면 할당한다.
2. **우선 후보 확인:** 빈 블록이 없고 $Z$가 비어 있지 않으면, $Z$에서 LRU 순서로 회수한다.
3. **Quota 후보 선택:** $Z$도 비어 있으면 $\mathcal E_a$에 속한 앱들의 회수 가능한 블록 중 LRU 후보 하나를 고른다. 후보가 없으면 5단계로 이동한다.
4. **경과 시간 비교:** 후보 블록의 경과 시간이 전환 기준 이상이면 해당 후보를 회수하고, 기준보다 짧으면 5단계로 이동한다.
5. **Global LRU 적용:** 전체 회수 가능 캐시에서 LRU 순서로 회수한다. Quota 이내인 앱의 블록과 3단계의 후보도 대상에 포함된다.

이 기준은 quota 후보를 회수할지 전체 캐시에서 다시 선택할지를 정하므로, 특정 블록의 보존을 보장하지 않는다. 여러 블록을 할당할 때에는 점유량과 회수 목록을 갱신하며 ⑤를 반복한다.

### 3.5 Example Scenario

Chat 세션 5개와 Agent 세션 2개가 $B=80$블록의 풀을 공유한다고 하자. 모든 세션은 요청을 완료하여 timeout 전의 idle 상태이며, Chat은 세션당 $d_s=10$, Agent는 세션당 $d_s=15$이다. 세션 간 공유 블록 없이 캐시가 모두 남아 있다고 가정한다. Table 2는 Algorithm 1의 동작에 따른 quota와 점유량을 비교한다.

**(1) 요청 완료와 quota 계산(②→④).** 모든 세션에서 사용량을 관측했으므로 $H_i=K_i=S_i$, $u_i=0$이다. 앱별 추정값과 quota, 점유량은 모두 Chat 50블록, Agent 30블록이다.

**(2) 후속 입력 대기(② 이후).** 실행 중인 Chat 요청이 없어도 timeout 전까지 $d_s$를 유지하므로 Chat의 quota는 50블록으로 남는다.

**(3) 세션 만료와 quota 갱신(③→④).** 요청 이벤트에서 Agent 세션 하나의 만료를 확인하면 quota는 15블록으로 줄지만 점유량은 30블록을 유지한다. 해당 세션의 15블록은 $Z$에 등록된다.

**(4) 후속 요청과 블록 할당(①→④→⑤).** Timeout 전인 Chat 세션에 $p_s=11$인 후속 요청이 도착하면 $\max(d_s,p_s)=11$이므로 Chat의 quota는 51블록이 된다. 기존 10블록을 재사용하고 한 블록을 추가로 할당할 때, 빈 블록이 없으므로 $Z$에서 Agent 블록 하나를 회수한다. 점유량은 Chat 51블록, Agent 29블록이 되며 Agent의 quota는 15블록으로 유지된다.

| 단계 | Chat quota | Agent quota | Chat 점유량 | Agent 점유량 |
| --- | ---: | ---: | ---: | ---: |
| (1) KV 블록 사용량 관측 및 quota 계산 | 50 | 30 | 50 | 30 |
| (2) Chat의 후속 입력 대기 | 50 | 30 | 50 | 30 |
| (3) Agent 세션 하나의 만료 | 50 | 15 | 50 | 30 |
| (4) 입력 수요 갱신 및 블록 재할당 | 51 | 15 | 51 | 29 |

*Table 2. 세션 상태 변화와 블록 재할당에 따른 quota 및 실제 점유량. 단위는 KV 블록이다.*

---

## 4. Implementation

QuotaServe를 vLLM V1의 요청 스케줄러와 KV 블록 관리 경로에 구현하였다. 요청 등록·종료 이벤트에서 세션 상태와 quota를 갱신하고, 블록 할당 경로에서 회수 대상을 선택한다. 기존 요청 스케줄링 알고리즘과 모델 연산 커널은 유지한다.

### 4.1 Request Metadata and Session Tracking

서버는 요청의 추가 인자인 `application_id`와 `session_id`의 조합으로 세션을 식별한다. 스케줄러 큐에 요청을 등록할 때 세션 추적을 시작하고, 요청 종료 시 idle 상태로 전환한다. 세션 만료 여부는 quota를 갱신할 때 확인하며, 별도 타이머는 사용하지 않는다. 세션 식별자가 없으면 §3.3의 앱별 기본 수요를 사용한다.

모든 KV 그룹이 full attention으로 구성된 경우에는 입력 토큰 수를 각 그룹에 필요한 블록 수로 환산하고 이를 합산하여 $p_s$를 구한다. 다른 구성에서는 $p_s$를 기록하지 않고 §3.3의 관측값과 평균값을 이용한다. $d_s$는 정상 완료 요청의 블록 참조를 해제하기 직전에 측정한다. 이때 여러 KV 그룹에 걸쳐 같은 물리 블록은 한 번만 세고, null 블록은 제외한다. 중단된 요청은 세션 상태만 갱신한다.

앱 식별자는 클라이언트가 제공한 cache salt와 함께 KV 캐시 키에 반영하여 앱 간 캐시 항목을 분리한다. 세션 식별자는 캐시 키에 넣지 않으므로 같은 앱의 세션들은 접두부를 공유할 수 있다. 네 비교 정책 모두에 동일한 캐시 분리 조건을 적용한다.

### 4.2 Block Accounting and Eviction

블록 관리 계층은 요청 참조 수와 세션별 블록 연결을 관리한다. 요청 참조 수가 0인 캐시 블록만 회수 목록에 넣으며, 각 세션에는 최근 정상 완료 요청이 사용한 블록을 기록한다. 블록에 연결된 세션 수도 관리하여 마지막 연결이 제거되었는지 확인한다.

세션 연결은 물리 블록 식별자와 캐시 해시의 쌍으로 저장한다. 블록이 재할당되어 해시가 바뀌면 과거 연결을 새 캐시에 적용하지 않는다. 요청 및 캐시 이벤트별 갱신 내용은 Appendix C의 Table C1에 정리한다.

회수 가능한 KV 캐시는 앱별 LRU 목록으로 관리하고, quota 초과 앱들의 목록 선두를 비교하여 후보를 선택한다. 요청 참조 수가 마지막으로 0이 된 시각을 기록하여 §3.4의 global LRU 전환 여부를 판단한다. 우선 회수 후보 $Z$는 별도의 LRU 목록으로, 캐시 내용이 없는 빈 블록은 별도 목록으로 관리한다.

### 4.3 Configuration and Measurement

실행 옵션으로 LRU, LFU, FIFO, QuotaServe를 선택한다. QuotaServe에는 보호 대상 앱과 초기 idle timeout을 지정하며, 이후 timeout은 서버가 관측한 후속 요청 대기 시간으로 갱신한다. 클라이언트의 대기 시간 설정은 정책에 전달하지 않는다.

LRU는 vLLM의 기존 회수 경로를 사용한다. FIFO는 캐시 최초 등록 순서를 유지하며, 재사용해도 순서를 바꾸지 않는다. LFU는 등록 시 빈도를 1로 초기화하고 요청이 블록을 참조할 때마다 증가시킨다. 빈도가 같으면 마지막 참조가 오래된 블록을 먼저 회수한다. 두 정책 모두 빈 블록을 우선 사용하고 요청 참조 수가 0인 캐시만 회수하며, 캐시 내용이 제거되면 빈도와 순서 기록도 삭제한다.

정책 로그에는 세션 수, 추정 수요, quota, 대기 시간 통계와 timeout을 기록한다. 회수 횟수는 §3.4의 $Z$ 회수, quota 후보 회수, global LRU 회수로 구분한다. Global LRU 회수는 후보 블록의 경과 시간이 전환 기준보다 짧았던 경우와 quota 후보가 없었던 경우를 나누어 기록한다. 클라이언트는 요청 전송·완료 및 첫 토큰 수신 시각을 기록하고, 서버의 실행·큐 대기 요청 수를 주기적으로 수집한다.

구현 검증에서는 입력 길이로 추정한 KV 블록 수와 세션 상태 변화가 quota 계산에 반영되는지, timeout과 global LRU 전환 기준에 따라 올바른 블록이 선택되는지 확인하였다. 또한 사용 중인 블록이 회수되지 않는지, 공유 블록의 연결과 재할당된 블록의 기록이 올바르게 갱신되는지, 캐시 초기화 후 세션·블록 기록과 회수 목록이 올바르게 재구성되는지 검사하였다.

---

## 5. Evaluation

ShareGPT와 Terminal-Bench 기반의 혼합 워크로드를 vLLM GPU 서버에서 실행하여 QuotaServe와 global LRU, LFU, FIFO를 비교한다. 평균·p95 TTFT와 KV 캐시 적중률을 전체 및 앱별로 평가하고, 캐시 블록 회수 횟수를 분석한다.

### 5.1 Workload and Experimental Setup

**워크로드.** ShareGPT 대화와 Terminal-Bench 작업 이력에서 각각 Chat과 Agent 세션을 구성하였다. 원본 이력을 정규화하고 중복을 제거한 뒤, 첫 10턴을 재생할 수 있고 모델의 문맥 길이 제한을 충족하는 세션을 추렸다. 이 중에서 난수 시드를 고정하여 실험에 사용할 세션을 선택하였다. Chat 60개와 Agent 120개, 총 180개 세션으로 구성되며 정책별로 1,800개 요청을 처리한다.

각 요청은 원본 대화·작업 이력에 모델의 기본 chat template를 적용하여 구성한다. 출력은 원본 응답을 토큰화한 길이만큼 생성한다. 다음 요청도 원본 이력으로 구성하므로 생성된 출력이 달라져도 정책 간 입력 토큰열과 출력 길이는 동일하게 유지된다. 평균 입력 길이는 Chat 714.43토큰, Agent 1,651.47토큰이며, 평균 출력 길이는 각각 101.34토큰과 128.62토큰이다. 입력과 출력을 합한 최대 요청 길이는 14,242토큰이다.

**요청 전송.** 세션 도착 간격은 평균 1초의 지수분포에서 추출하고, 동일한 시작 일정을 모든 정책에 적용한다. 여러 세션은 병렬로 진행하되, 같은 세션에서는 응답 완료 후 Chat 20초, Agent 1초를 기다린 뒤 다음 요청을 보낸다. 따라서 초당 요청 수(QPS)는 고정되지 않으며, 응답 시간에 따라 후속 요청의 도착 시각도 달라진다. 첫 요청이 도착한 뒤 마지막 응답이 완료되지 않은 세션을 진행 중으로 집계하였다. QuotaServe 실행에서는 최대 112개 세션이 동시에 진행되었다. 후속 요청을 기다리는 세션은 시간 평균 26.91개였다.

**자원과 실행 조건.** 네 정책에 Table 4의 설정을 동일하게 적용하였다. 각 실행은 별도 서버에서 시작하여 예열 후 캐시와 정책 상태를 초기화한다. 첫 요청도 측정에 포함하며, 마지막 턴임을 알리는 정보는 서버에 전달하지 않는다. LRU·LFU·FIFO·QuotaServe 모두 각 1회 실행하였다. 이하의 결과는 정책별 1회 실행을 집계한 값이다.

| 항목 | 설정 |
| --- | --- |
| 실행 환경 | AWS g5.xlarge, Ubuntu, NVIDIA A10G 24 GB 1장, BF16 |
| 모델 | Llama-3.2-3B-Instruct |
| 클라이언트 세션 | Chat 60개, Agent 120개; 세션당 10턴 |
| 최대 동시 실행 요청 | 64개 |
| 최대 문맥 길이 / 스케줄링 토큰 예산 | 16,384 / 4,096토큰 |
| KV 풀 | 7,472블록 × 16토큰 = 119,552토큰 슬롯; 약 12.77 GiB |
| Prefix caching / 생성 설정 | 모든 정책 활성화 / Temperature 0, 원본 응답 길이까지 생성 |
| QuotaServe 매개변수 | $\alpha=0.2$, $T_0=60$초, $T_{\min}=5$초, $\beta=3$; global LRU 전환 기준에 더하는 여유 $2\sqrt{V_i}$ |
| 집계 대상 | 정책별 1회, 각 1,800개 요청 |

*Table 3. 실험 구성. KV 용량은 null 블록을 제외한 값이며, 실행 중인 요청과 접두부 캐시가 함께 사용한다.*

**평가 지표.** TTFT는 클라이언트가 요청을 전송한 시점부터 첫 출력 토큰을 수신할 때까지의 시간이다. KV 캐시 적중률은 재사용된 입력 토큰의 합을 전체 입력 토큰의 합으로 나누어 계산한다.

### 5.2 Application-Level Performance

Figure 6과 Table 5는 네 정책의 성능을 보여 준다. QuotaServe의 전체 평균 TTFT는 413.73ms로 LRU보다 2.57% 낮았으며, 캐시 적중률은 64.638%에서 66.098%로 1.46%p 증가하였다. 전체 p95 TTFT도 0.42% 감소하였다.

![애플리케이션별 성능과 정책별 KV 캐시 회수 횟수](figures/gpu_policy_comparison.png)

*Figure 6. 애플리케이션별 (a) 평균 TTFT, (b) p95 TTFT, (c) KV 캐시 적중률과 (d) 정책별 캐시 블록 회수 횟수. 각 정책의 1회 실행에서 처리한 1,800개 요청에 대한 결과이다.*

캐시 적중률 개선은 후속 요청 대기 시간이 긴 Chat에서 두드러졌다. Chat의 적중률은 16.793%에서 26.595%로 9.80%p 증가했고, 평균 TTFT는 0.47% 감소하였다. p95 TTFT도 2,118.73ms에서 2,056.87ms로 감소하였다.

Agent의 평균 TTFT는 4.20% 감소했으나, 캐시 적중률은 0.345%p 낮아졌다. p95 TTFT는 1,099.49ms에서 1,125.96ms로 2.41% 증가하였다. TTFT에는 캐시 재계산뿐 아니라 큐 대기와 함께 실행되는 요청의 영향도 반영된다.

| 대상 | 지표 | Global LRU | LFU | FIFO | QuotaServe |
| --- | --- | ---: | ---: | ---: | ---: |
| **Chat** | 평균 TTFT (ms) | 557.68 | 2,133.85 | 1,422.83 | **555.03** |
|  | p95 TTFT (ms) | 2,118.73 | 6,498.41 | 4,976.89 | **2,056.87** |
|  | KV 캐시 적중률 (%) | 16.793 | 5.703 | 14.482 | **26.595** |
| **Agent** | 평균 TTFT (ms) | 358.12 | 1,577.59 | 1,072.59 | **343.07** |
|  | p95 TTFT (ms) | **1,099.49** | 6,526.52 | 4,668.75 | 1,125.96 |
|  | KV 캐시 적중률 (%) | **74.987** | 40.370 | 47.408 | 74.642 |
| **전체** | 평균 TTFT (ms) | 424.64 | 1,763.01 | 1,189.33 | **413.73** |
|  | p95 TTFT (ms) | 1,632.36 | 6,526.52 | 4,749.14 | **1,625.53** |
|  | KV 캐시 적중률 (%) | 64.638 | 34.205 | 41.553 | **66.098** |

*Table 4. 네 KV 캐시 회수 정책의 애플리케이션별 성능. 정책당 Chat 600건과 Agent 1,200건을 포함한다. 전체 지표는 두 앱의 요청을 하나로 모아 계산한다. 굵은 값은 각 행의 최상위 성능이다.*

### 5.3 KV Cache Eviction

접두부 캐시로 등록된 블록을 회수할 때마다 1회로 집계하고, 빈 블록 할당은 제외한다. Figure 6(d)에서 QuotaServe의 회수 횟수는 56,152회로 LRU의 58,385회보다 3.82% 적었다.

우선 후보 집합 $Z$에서의 회수는 13,866회, quota 후보를 그대로 회수한 경우는 11,466회였다. Global LRU로 전환한 경우 중 후보 블록의 경과 시간이 전환 기준보다 짧았던 경우는 25,598회, quota 후보가 없었던 경우는 5,222회였다. 따라서 QuotaServe는 이 실험에서 LRU보다 적은 캐시 블록 회수로 더 높은 전체 캐시 적중률을 달성하였다.

### 5.4 Limitations

첫째, 한 모델과 단일 GPU에서 정책 조정에 사용한 워크로드로 최종 성능을 측정하였다. 결과의 재현성과 적용 범위를 확인하려면 각 정책을 같은 횟수로 반복 측정하고 독립 워크로드에서도 평가해야 한다. 여러 인스턴스에서는 라우팅에 따라 세션 수요와 캐시 재사용 기회가 달라지므로 분산 환경에 대한 평가도 필요하다.

둘째, EWMA 계수, timeout 계산에 사용하는 매개변수, global LRU 전환 기준에 사용하는 표준편차 배수와 앱별 후속 요청 대기 시간은 한 가지 설정으로 평가하였다. 이 설정과 세션 유입률에 따른 성능 변화, 각 구성요소의 기여, 세션 추적과 회수 후보 관리 비용은 추가로 측정해야 한다.

셋째, 현재 구현은 앱별로 KV 캐시 항목을 분리하므로 동일한 접두부가 앱 간에 중복 저장·계산될 수 있다. 앱 간 공유를 지원하려면 공유 블록의 비용을 점유량과 quota에 배분하고, 이를 재사용할 다른 앱의 수요도 회수 결정에 반영해야 한다.

---

## 6. Related Work

### 6.1 Prefix Reuse and Session State

PagedAttention은 블록 단위 KV 메모리 관리를, Prompt Cache와 SGLang은 공통 접두부의 KV 재사용을 지원한다 [1, 7, 8]. Pensieve는 다중 턴 대화의 상태를 GPU·CPU 메모리에 보관하고 비활성 시간과 재계산 비용에 따라 회수 대상을 정한다 [12]. CachedAttention은 멀티턴 대화의 KV 캐시를 메모리·저장장치 계층에 보관하고, 스케줄러 정보를 활용하여 캐시 로딩과 회수를 결정한다 [22]. QuotaServe는 세션의 최근 KV 사용량과 도착한 입력 길이를 공간 수요로 반영하고, 다음 요청을 기다리는 세션까지 합산하여 앱별 보호량을 계산한다.

### 6.2 Eviction for Heterogeneous Workloads

UniCache는 세션 내 재사용과 독립 요청 간의 구조적 재사용을 구분하고, 캐시 공간 대비 적중 기여를 고려하여 이질적인 워크로드의 회수 대상을 선택한다 [4]. KVFlow와 ScaleSim은 Agent의 향후 호출 정보를 회수와 사전 적재에 활용하며 [15, 16], S3-FIFO는 FIFO 큐로 재사용이 적은 항목을 걸러 낸다 [9]. QuotaServe는 관측한 세션 수요로 quota를 정하고, 최신 문맥과의 연결 및 후속 요청 대기 시간을 이용해 회수 우선순위와 LRU의 적용 범위를 조정한다.

### 6.3 Shared Cache Allocation

Memshare는 애플리케이션별 예약 공간과 동적 공유를 결합하고 [3], Cliffhanger는 용량에 따른 적중률 변화를 이용해 공간을 배분한다 [13]. FairRide는 여러 사용자가 공유하는 캐시 항목의 공정한 배분을 다룬다 [14]. QuotaServe는 후속 요청을 기다리는 세션의 KV 수요를 앱별 quota에 반영하되, 여유 공간의 차용과 조건부 회수를 허용한다.

### 6.4 Request Placement and KV Storage

Preble은 캐시 재사용과 연산 부하를 고려한 요청 배치를, Mooncake는 분산 KV 저장 공간을 활용한 서빙을 다룬다 [10, 11]. QuotaServe는 이러한 배치 이후 하나의 인스턴스에 도착한 여러 앱의 요청이 KV 풀을 공유할 때 캐시 회수를 제어한다. 현재 평가는 단일 인스턴스를 대상으로 하며, 분산 배치 정책과의 결합 효과는 후속 과제이다.

---

## 7. Conclusion

본 연구는 재사용 간격과 공간 수요가 다른 애플리케이션들이 KV 캐시를 공유할 때 발생하는 캐시 간섭을 완화하기 위해 QuotaServe를 제안하였다. QuotaServe는 완료된 요청의 footprint와 도착한 입력 길이로 세션별 필요 공간을 추정하고, 후속 요청을 기다리는 세션까지 합산하여 앱별 quota를 계산한다. 세션이 만료되거나 최신 문맥에서 제외된 캐시를 우선 회수하며, 이후 quota 초과 여부와 관측한 재사용 간격에 따라 회수 범위를 정한다.

ShareGPT와 Terminal-Bench의 180개 세션을 vLLM GPU 서버에서 재생하여 평가하였다. QuotaServe의 두 실행 중 전체 평균 TTFT가 낮은 실행을 기준으로, global LRU 대비 전체 평균 TTFT는 2.57% 감소하고 캐시 적중률은 1.46%p 증가하였다. 특히 재사용 간격이 긴 Chat의 캐시 적중률은 16.79%에서 26.60%로 9.80%p 증가하여, 애플리케이션별 캐시 보존을 조정하는 이점이 두드러졌다. Agent에서는 캐시 적중률이 0.35%p 낮아지고 p95 TTFT가 2.41% 증가하는 소폭의 성능 저하가 관측되었다. QuotaServe는 세션의 문맥 크기와 재사용 간격을 바탕으로 애플리케이션별 캐시 보존량과 회수 대상을 조정하는 방법을 제시한다.

---

## References

[1] Kwon et al. *Efficient Memory Management for Large Language Model Serving with PagedAttention*. SOSP 2023. https://arxiv.org/abs/2309.06180

[2] vLLM. *Automatic Prefix Caching*. https://docs.vllm.ai/en/latest/design/prefix_caching/

[3] Cidon et al. *Memshare: a Dynamic Multi-tenant Key-value Cache*. USENIX ATC 2017. https://www.usenix.org/conference/atc17/technical-sessions/presentation/cidon

[4] Ouyang, Qiao, and Xing. *UniCache: Unifying Prefix Cache Eviction for Heterogeneous LLM Serving Workloads*. Proceedings of the ACM on Measurement and Analysis of Computing Systems 10(2), Article 54, 2026; SIGMETRICS 2026. https://doi.org/10.1145/3805652. 저자 공개본: https://jxing.me/pdf/unicache-sigmetrics26.pdf

[5] Yao et al. *ReAct: Synergizing Reasoning and Acting in Language Models*. ICLR 2023. https://arxiv.org/abs/2210.03629

[6] OpenRouter. *State of AI: An Empirical 100 Trillion Token Study with OpenRouter*. 2025. https://openrouter.ai/state-of-ai

[7] Gim et al. *Prompt Cache: Modular Attention Reuse for Low-Latency Inference*. MLSys 2024. https://proceedings.mlsys.org/paper_files/paper/2024/hash/a66caa1703fe34705a4368c3014c1966-Abstract-Conference.html

[8] Zheng et al. *SGLang: Efficient Execution of Structured Language Model Programs*. NeurIPS 2024. https://proceedings.neurips.cc/paper_files/paper/2024/hash/724be4472168f31ba1c9ac630f15dec8-Abstract-Conference.html

[9] Yang et al. *FIFO Queues are All You Need for Cache Eviction*. SOSP 2023. https://doi.org/10.1145/3600006.3613147

[10] Srivatsa et al. *Preble: Efficient Distributed Prompt Scheduling for LLM Serving*. ICLR 2025. https://proceedings.iclr.cc/paper_files/paper/2025/hash/5bc342f48de8264779952fac378f96dc-Abstract-Conference.html

[11] Qin et al. *Mooncake: Trading More Storage for Less Computation — A KVCache-centric Architecture for Serving LLM Chatbot*. FAST 2025. https://www.usenix.org/conference/fast25/presentation/qin. 공개 트레이스: https://github.com/kvcache-ai/Mooncake/tree/main/FAST25-release/traces.

[12] Yu, Lin, and Li. *Stateful Large Language Model Serving with Pensieve*. EuroSys 2025. https://doi.org/10.1145/3689031.3696086

[13] Cidon et al. *Cliffhanger: Scaling Performance Cliffs in Web Memory Caches*. NSDI 2016. https://www.usenix.org/conference/nsdi16/technical-sessions/presentation/cidon

[14] Pu et al. *FairRide: Near-Optimal, Fair Cache Sharing*. NSDI 2016. https://www.usenix.org/conference/nsdi16/technical-sessions/presentation/pu

[15] Pan et al. *KVFlow: Efficient Prefix Caching for Accelerating LLM-Based Multi-Agent Workflows*. NeurIPS 2025. https://papers.nips.cc/paper_files/paper/2025/hash/b7971d31a7d5eb0f1eed2f8f6f368195-Abstract-Conference.html

[16] Pan et al. *ScaleSim: Serving Large-Scale Multi-Agent Simulation with Invocation Distance-Based Memory Management*. ICML 2026. https://proceedings.mlr.press/v306/pan26k.html

[17] Anthropic. *Building effective agents*. 2024. https://www.anthropic.com/engineering/building-effective-agents

[18] Yuan et al. *DualMap: Enabling Both Cache Affinity and Load Balancing for Distributed LLM Serving*. ICLR 2026. https://arxiv.org/abs/2602.06502. 공식 코드: https://github.com/ASISys/DualMap.

[19] Wang et al. *BurstGPT: A Real-World Workload Dataset to Optimize LLM Serving Systems*. KDD 2025. https://doi.org/10.1145/3711896.3737413. 데이터: https://github.com/HPMLL/BurstGPT/releases/tag/v2.0. [집계 방법과 결과](../001_request_timing/README.md).

[20] Zhu et al. *TraceLab: Characterizing Coding Agent Workloads for LLM Serving*. arXiv:2606.30560v1, 2026. https://arxiv.org/html/2606.30560v1.

[21] Zhang et al. *Simple Is Better: Multiplication May Be All You Need for LLM Request Scheduling*. OSDI 2026. https://www.usenix.org/conference/osdi26/presentation/zhang-dingyan

[22] Gao et al. *Cost-Efficient Large Language Model Serving for Multi-turn Conversations with CachedAttention*. USENIX ATC 2024. https://www.usenix.org/conference/atc24/presentation/gao-bin-cost

[23] Sheng et al. *Fairness in Serving Large Language Models*. OSDI 2024. https://www.usenix.org/conference/osdi24/presentation/sheng


---

## Appendix A. Overhead

연산 비용은 앱 수뿐 아니라 추적 중인 세션과 세션·블록 연결 수에도 의존한다. 세션 수를 $S$, 저장한 세션·블록 연결 수를 $R$라 하자. 완료 요청의 고유 블록 계상은 참조 블록 수 $L_r$에 대해 기대 $O(L_r)$이고, 이전 연결 정리는 해당 세션에 저장된 연결 수에 비례한다. 대기 세션 검사와 수요 합산은 $O(S)$, quota의 정수 배분은 $O(A\log A)$이다. 세션 만료와 최신 문맥 갱신에는 제거하는 연결 수에 비례한 작업이 추가되며, 우선 후보가 늘어나면 $Z$를 정렬하는 데 $O(|Z|\log|Z|)$이 든다.

빈 블록과 이미 정렬된 $Z$에서의 선택은 $O(1)$이다. Quota 초과 후보에서는 앱별 LRU 선두를 비교하므로 후보 목록이 있는 앱 수를 $K$라 할 때 블록당 $O(K)$가 든다. 추가 공간은 블록 상태, 앱·세션 상태, 연결 기록을 포함하여 $O(B+A+S+R)$이다. 하나의 물리 블록에 여러 세션의 연결이 존재할 수 있으므로 $R$을 $B$로 대체할 수 없다.

---

## Appendix B. Routing Simulation

Mooncake의 공개 트레이스 [11]에서 인스턴스 용량 조건을 충족하는 Conversation 11,774건과 Tool & Agent 23,394건을 상대 도착 시각에 맞춰 혼합하였다. 8개 인스턴스 각각에 65,536토큰의 KV 풀을 두고, 실행 중인 요청과 LRU 접두부 캐시가 이를 공유하도록 하였다. 이는 Llama-3.2-3B의 BF16 KV 기준 7 GiB에 해당한다. KV 용량은 24 GiB GPU의 메모리 사용 비율 0.6과 가중치·실행 메모리를 고려하여 7 GiB로 가정하였다.

요청은 입력·출력 전체의 KV 공간을 예약하며, 인스턴스당 최대 16개 요청이 고정된 연산 처리율을 균등하게 나누어 사용한다. 이 시뮬레이션에서는 요청 단위의 동시 실행을 모사하고, 동일한 트레이스와 자원 조건에서 캐시 우선, 부하 우선, 캐시·부하 결합 정책의 캐시 적중률과 부하 편차를 비교하였다.

Figure 4는 제시한 부하 조건에서 공유 인스턴스 풀 내부의 라우팅 정책에 따라 나타나는 캐시 재사용과 부하 분산의 절충을 보여준다.

---

## Appendix C. Block State Updates

Table C1은 요청 처리와 KV 캐시 상태 변화에 따라 갱신하는 정보를 정리한다.

| 이벤트 | 갱신 내용 |
| --- | --- |
| 요청 등록 | 세션과 입력 토큰 수로 추정한 KV 블록 수 $p_s$를 기록한다. 후속 요청의 대기 시간 통계와 만료 상태를 반영하여 quota를 갱신한다. |
| 정상 요청 완료 | KV 블록 사용량을 갱신하고 완료된 요청이 사용한 블록을 세션에 연결한다. 이전 연결에서 제외된 블록은 조건에 따라 $Z$에 등록한다. 요청 참조 수가 0이 된 블록은 해당 시각과 LRU 순서를 기록한다. |
| 캐시 재사용·블록 할당 | 사용 중인 블록을 회수 목록에서 제외한다. 새 블록에는 소유 앱을 기록하고 점유량을 갱신한다. |
| 세션 만료 | 세션을 수요 계산에서 제외하고 연결을 제거한다. 다른 세션과의 연결과 요청 참조가 없고, 기존 KV 캐시가 그대로 남아 있는 블록을 $Z$에 등록한다. |
| 캐시 회수·재할당 | 이전 캐시 정보와 회수 후보 기록을 제거한다. 다른 앱에 재할당하면 두 앱의 점유량을 갱신한다. |
| 캐시 초기화 | 관측값, idle 세션과 블록 연결을 초기화한다. 미완료 요청의 세션은 유지하고 빈 블록·회수 후보 목록을 재구성한다. |

*Table C1. 요청과 KV 캐시 상태가 바뀔 때 갱신하는 정보.*
