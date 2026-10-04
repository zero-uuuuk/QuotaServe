# QuotaServe:

## Abstract


---

## 1. Introduction

### 1.1 Mixed-Application LLM Serving

범용 대규모 언어 모델(large language model, LLM)은 입력 지시와 도구 구성을 달리하여 대화 응답, 코드 작성, 도구를 이용한 작업 수행 등 여러 용도로 활용할 수 있다 [6]. 동일한 모델을 사용하는 애플리케이션들이 서빙 인스턴스를 공유하면, 가중치의 중복 적재를 줄이고 요청을 함께 배치하여 연산 자원을 활용할 수 있다 [1]. 또한 애플리케이션을 별도로 운영하더라도, 부하 편차에 따른 자원 활용 저하를 줄이기 위해 서빙 인스턴스 풀을 공유하면 서로 다른 애플리케이션의 요청이 동일한 인스턴스로 라우팅될 수 있다 [10]. 본 연구는 동일한 모델을 사용하는 대화형 애플리케이션(Chat)과 에이전트 애플리케이션(Agent)이 하나의 서빙 인스턴스를 공유하는 환경을 대상으로 한다.

Chat과 Agent는 이전 대화나 작업 이력을 후속 요청에 포함한다. 반복되는 입력 접두부(prefix)의 key-value(KV) 상태를 캐시에 보관하면, 이를 재사용하여 입력 처리(prefill)의 중복 계산을 줄일 수 있다 [1, 7, 8]. 그러나 공유 KV 메모리 풀에서는 한 애플리케이션의 공간 수요가 증가할 때 다른 애플리케이션의 캐시가 회수될 수 있다. 따라서 접두부의 재사용을 위해서는 후속 요청이 도착할 때까지 해당 상태를 보존해야 한다.

### 1.2 Cross-Application Cache Interference

Chat과 Agent는 응답 완료부터 같은 세션의 다음 요청까지의 대기 시간(think time)이 다를 수 있다. Chat은 사용자가 응답을 읽고 후속 입력을 작성하는 동안 기다리지만, Agent는 모델이 생성한 도구 호출을 실행하고 그 결과를 문맥에 추가하여 다음 요청을 생성한다 [5]. 이러한 자동 실행 구간에서는 도구 처리가 끝나면 모델을 다시 호출할 수 있으므로, 파일 조회나 짧은 명령 실행처럼 도구 실행 시간이 짧은 작업에서는 Agent의 think time이 Chat보다 짧아질 수 있다.

Global least recently used(LRU) 정책은 애플리케이션 구분 없이 회수 가능한 KV 블록 중 가장 오래 사용되지 않은 블록을 우선 회수한다 [2]. Figure 1은 이때 발생할 수 있는 애플리케이션 간 캐시 간섭을 보여 준다. Chat이 후속 입력을 기다리는 동안 Agent는 기존 접두부를 재사용하면서 도구 실행 결과와 생성 출력을 문맥에 추가한다. 공간이 부족해지면 Agent의 추가 블록을 할당하기 위해 Chat의 캐시가 회수될 수 있다. 이후 Chat의 후속 요청은 회수된 접두부를 다시 계산해야 하므로, 첫 토큰 응답 시간(time to first token, TTFT)이 증가할 수 있다.

![Global LRU에서 발생하는 애플리케이션 간 캐시 간섭](figures/001_cross_application_cache_interference.png)

*Figure 1. Global LRU에서의 애플리케이션 간 캐시 간섭 예시. (a) Chat이 응답 완료 후 20초 동안 후속 입력을 기다리는 사이, Agent는 도구 실행을 거쳐 1초의 think time으로 다음 요청을 생성한다. (b) 점선은 각 이벤트와 해당 시점의 캐시 상태를 연결한다. 6개 블록의 공유 캐시에서 Agent 세션 B는 B1–B2를 재사용하고 B3–B4를 추가한다. 이때 가장 오래 사용되지 않은 Chat의 C1–C2가 회수되어, Chat의 후속 요청에는 해당 접두부의 재계산이 필요하다. A와 B는 서로 다른 Agent 세션이며, 블록 배치는 LRU 순서를 나타내지 않는다. 요청 처리 시간은 생략하였고, 세로 간격은 실제 시간에 비례하지 않는다.*

### 1.3 QuotaServe Overview

본 연구는 여러 애플리케이션이 공유하는 KV 캐시에서, 각 애플리케이션의 캐시를 얼마나 보호할지 동적으로 결정하는 QuotaServe를 제안한다. 이 보호량을 quota라 한다. 고정된 quota는 문맥 크기와 세션 수의 변화를 반영하기 어렵다. 또한 요청 빈도에 비례하여 공간을 배분하면, 다음 요청을 오래 기다리는 애플리케이션은 보존할 문맥이 있어도 작은 quota를 받을 수 있다. QuotaServe는 각 세션의 최근 요청이 사용한 KV 블록 수(KV footprint)를 관측하고, 이를 해당 세션의 문맥을 보존하는 데 필요한 공간의 추정값으로 사용한다. 이 추정값을 애플리케이션별로 합산하여 quota를 계산한다.

이때 사용자의 입력이나 도구 실행 결과를 기다리는 세션도 다음 요청에서 이전 문맥을 재사용할 수 있으므로, idle timeout이 지나기 전까지 최근 footprint를 합산에 포함한다. Idle timeout은 다음 요청을 기다릴 시간으로, 관측한 think time을 바탕으로 정한다.

새로운 KV 블록을 할당할 공간이 부족하면, 먼저 timeout이 지난 세션의 캐시 중 다른 세션이 공유하지 않는 블록을 회수한다. 이후에는 quota를 초과하여 공간을 사용하는 애플리케이션의 캐시에서 LRU 순서로 회수한다. 현재 요청이 사용 중인 블록은 어느 단계에서도 회수하지 않는다. 애플리케이션은 여유 공간을 quota 이상으로 사용할 수 있으며, 초과 점유에서 회수할 수 없으면 요청 처리를 계속하기 위해 전체 회수 가능 캐시에 LRU를 적용한다. 따라서 quota는 메모리를 미리 예약하는 값이 아니라, 캐시 회수 시 적용하는 조건부 보호량(soft quota)이다.

QuotaServe를 vLLM에 구현하고, ShareGPT와 Terminal-Bench 기반의 혼합 워크로드를 CPU 서빙 환경에서 평가하였다. 60개 세션을 세 번 재생한 결과, global LRU 대비 전체 평균 TTFT는 10.61% 감소하였으며 캐시 적중률은 13.14%p 증가하였다.

본 연구의 기여는 다음과 같다.

1. **세션별 KV 사용량에 기반한 동적 quota 계산.** 각 세션의 최근 KV 사용량으로 문맥 보존에 필요한 공간을 추정하고, 이를 애플리케이션별로 합산하여 quota를 계산한다. 다음 요청을 기다리는 세션도 포함하여 문맥 크기와 세션 수를 보호량에 반영한다.
2. **Idle timeout과 quota를 결합한 캐시 회수 정책.** 관측한 think time에 따라 idle timeout을 조정하고, timeout이 지난 세션의 캐시 중 회수 가능한 블록을 먼저 선택한다. 추가 공간이 필요하면 quota를 초과한 애플리케이션의 캐시에 LRU를 적용한다.
3. **여러 세션이 동시에 진행되는 혼합 서빙 환경에서의 평가.** Chat과 Agent가 모두 이전 문맥을 재사용하며 여러 세션을 병렬로 진행하는 CPU 서빙 환경에서 평가하였다. 실행 중인 요청과 다음 요청을 기다리는 세션이 함께 존재하는 조건에서, global LRU 대비 두 애플리케이션의 TTFT와 캐시 적중률 개선을 확인하였다.

---

## 2. Background and Motivation

### 2.1 Prefix Caching and Cache Eviction

자기회귀 LLM의 KV 상태는 해당 토큰까지의 입력 문맥에 의존한다. 동일한 모델과 실행 조건에서 입력 접두부가 일치하면, 이전 요청의 KV 상태를 재사용하여 prefill의 중복 계산을 줄일 수 있다 [1, 7, 8]. 블록 단위로 KV 메모리를 관리하는 vLLM에서는 하나의 블록이 정해진 수의 토큰에 대응하며, 이 토큰 수를 채운 블록을 접두부 재사용 대상으로 등록한다 [1, 2]. 요청이 완료되어 참조가 해제된 뒤에도 블록을 캐시에 보관할 수 있지만, 다른 요청에 공간이 필요하면 회수 대상이 된다. 실행 중인 요청이 참조하는 블록은 회수할 수 없다 [2].

캐시 회수 정책은 공간이 부족할 때 제거할 항목을 결정한다. FIFO(first-in, first-out)는 삽입된 지 가장 오래된 항목을, LRU(least recently used)는 마지막 접근 이후 가장 오래 지난 항목을 우선 회수한다 [9]. LRU는 vLLM의 자동 접두부 캐싱과 SGLang의 RadixAttention 등 대표적인 LLM 서빙 시스템에서 접두부 캐시의 회수 정책으로 사용된다 [2, 8].

### 2.2 LLM-based Application

LLM 애플리케이션의 대표적인 활용 형태에는 사용자와 대화를 이어가는 Chat, 여러 처리 단계를 연결하는 Workflow, 도구를 활용하여 작업을 수행하는 Agent가 있다 [8, 17]. Chat은 사용자의 입력에 응답하고 후속 입력을 기다리는 대화 구조를 갖는다. Anthropic은 LLM과 도구를 사전에 정의된 코드 경로로 연결하는 Workflow와, 모델이 실행 과정과 도구 사용을 동적으로 결정하는 Agent를 구분한다 [17]. 이러한 구성은 애플리케이션의 목적에 따라 결합될 수 있다.

Agent는 대화 형태의 모델 호출에 도구 실행을 결합하여, 작업을 계획하고 실행 결과를 바탕으로 다음 행동을 결정하는 과정을 반복한다. ReAct는 추론과 행동, 외부 환경의 관측을 연결하는 대표적인 접근이다 [5]. Chat과 Agent는 주로 여러 턴에 걸쳐 상호작용하며, 각각 이전 대화와 작업 이력을 후속 요청의 입력에 포함한다. 이러한 멀티턴 구조에서는 공통 접두부의 KV 상태를 재사용하여 높은 캐시 적중률을 기대할 수 있다 [8]. 그러나 Chat은 사용자의 후속 입력을 기다리는 반면, Agent는 도구 실행 결과에 따라 다음 호출을 진행하므로 접두부를 재사용하는 간격은 서로 다를 수 있다. Figure 2는 사용자 입력과 도구 실행이라는 서로 다른 대기 원인의 시간 규모를 보여 준다 [19, 20].

![Chat의 후속 요청 대기 시간과 Agent의 도구 실행 시간](figures/002_waiting_time.png)

*Figure 2. Chat과 Agent의 후속 호출에 영향을 주는 대기 시간. Chat은 BurstGPT의 동일 세션·동일 모델에서 연속된 성공 요청 171,431쌍에 대해 응답 완료부터 다음 요청까지의 간격을 집계하였다 [19]. Agent는 TraceLab의 개별 도구 실행 시간 집계값을 사용하였다 [20, Table 7]. 원과 마름모는 각각 중앙값과 p90이며, 가로축은 로그 척도다.*

Figure 3은 ShareGPT 대화와 Terminal-Bench 작업 이력에 대한 기존 워크로드 특성 분석을 보여 준다. 분석 표본에서 두 워크로드는 비슷한 규모의 입력 토큰 수를 보였으며, 요청별 평균 캐시 적중률은 각각 70.7%와 75.8%로 나타났다. 이처럼 두 워크로드 모두 접두부 재사용의 여지가 크므로, 혼합 서빙에서는 후속 요청이 도착할 때까지 캐시를 보존하는 것이 중요하다. 여러 세션이 함께 진행되면 응답을 기다리는 요청과 다음 입력을 기다리는 세션이 공존한다. 따라서 실행 중인 요청 수만으로 보존할 문맥의 수요를 판단하기 어렵다.

![ShareGPT와 Terminal-Bench의 입력 토큰 수와 평균 캐시 적중률](figures/003_workload_characteristics.png)

*Figure 3. ShareGPT와 Terminal-Bench의 워크로드 특성. 각 워크로드의 성공 요청 1,000건에 대한 입력 토큰 수의 히스토그램(왼쪽)과 요청별 캐시 적중률의 산술평균(오른쪽).*

### 2.3 Instance Sharing in LLM Serving

인스턴스별로 KV 캐시를 보관하는 환경에서는 후속 요청을 기존 접두부가 남아 있는 인스턴스로 보내면 재계산을 줄일 수 있다. 그러나 캐시 적중만을 우선하면 일부 인스턴스에 부하가 집중되므로, 요청 배치에는 캐시 재사용과 부하 분산을 함께 고려해야 한다 [10, 18]. 마찬가지로, 동일 모델을 사용하는 애플리케이션별로 인스턴스 풀을 분리하면 캐시를 독립적으로 보존할 수 있지만, 애플리케이션 간 부하 차이에 따라 일부 풀에 대기가 집중되고 다른 풀의 자원은 유휴 상태로 남을 수 있다. 따라서 자원을 효율적으로 활용하기 위해 애플리케이션들이 인스턴스 풀을 공유하면, 하나의 인스턴스가 여러 애플리케이션의 요청을 함께 처리하게 된다.

Figure 4는 Mooncake의 Conversation과 Tool & Agent 트레이스를 혼합하여 8개 인스턴스에서 재생한 시뮬레이션 결과다 [11]. 이 조건에서 캐시 우선 정책은 부하 우선 정책보다 적중률과 부하 편차가 모두 높았으며, 두 요소를 함께 고려한 정책은 그 사이의 절충을 보였다. 상세 조건은 Appendix B에 제시한다.

![캐시 재사용과 인스턴스 간 부하 편차의 관계](figures/004_cache_load_tradeoff.png)

*Figure 4. 라우팅 정책에 따른 캐시 재사용과 부하 편차. 적중률은 전체 입력 토큰 중 재사용된 토큰의 비율이다. 부하 편차는 요청 도착 시점별로 인스턴스의 미처리 작업 예상 소요 시간에 대한 변동계수(CV, 표준편차/평균)를 구한 뒤 평균한 값이다.*

이렇듯 캐시 적중률을 우선하는 요청 배치는 인스턴스 간 부하 편차를 높일 수 있으므로, 캐시 재사용과 부하 분산을 함께 고려해야 한다. 동일 모델을 사용하는 애플리케이션들이 인스턴스 풀을 공유하는 환경에서는 이러한 배치 과정에서 서로 다른 애플리케이션의 요청이 같은 인스턴스로 유입될 수 있다. 이때 요청 배치 이후에도 공유 KV 공간에서의 캐시 보존을 둘러싼 경쟁이 남는다. QuotaServe는 인스턴스 내부의 애플리케이션별 캐시 보존량을 제어하여 이러한 간섭을 완화한다.

---

## 3. QuotaServe Design

### 3.1 Design Overview

KV cache block은 일정 수의 토큰에 대한 KV 상태를 저장하는 고정 크기의 메모리 단위다. 이하에서는 이를 블록(block)으로 부르며, QuotaServe의 캐시 수요와 점유량, quota는 모두 블록 수로 나타낸다.

하나의 세션은 같은 대화나 작업에 속한 요청들을 연결한다. 예를 들어 “서울 여행 일정을 짜 줘”라는 요청과 “둘째 날에 박물관을 추가해 줘”라는 후속 요청은 앞선 대화 문맥을 공유하는 하나의 세션에 속한다. QuotaServe는 각 요청이 속한 애플리케이션과 세션을 구분하여 추적한다. 각 세션의 캐시 수요는 개별적으로 관측하고, 같은 애플리케이션에 속한 세션들의 수요를 합쳐 하나의 quota를 계산한다.

세션은 요청을 처리하는 구간과 다음 요청을 기다리는 구간을 반복한다. 요청이 도착하면 스케줄러의 큐에서 대기(queued)한 뒤 모델에서 실행(running)된다. 이후 세션의 모든 요청이 완료되어 사용자의 입력이나 도구 실행 결과를 기다리는 상태를 **idle**이라 한다. 이 상태에서도 이전 문맥의 캐시는 다음 턴에서 다시 필요할 수 있으므로, QuotaServe는 idle timeout이 지나기 전까지 해당 세션의 수요를 유지한다.

QuotaServe는 Figure 5에 나타낸 세 구성요소로 이루어지며, 각 구성요소의 역할은 다음과 같다.

1. **Demand Tracker는 세션에 필요한 공간을 관측한다.** 요청이 완료되면 사용한 KV 블록 수를 기록하고, 후속 요청이 도착하면 두 요청 사이의 대기 시간을 측정한다(§3.2).
2. **Quota Allocator는 애플리케이션별 보호량을 계산한다.** 추적 중인 세션들의 footprint를 합산하고, 합계가 공유 KV 풀의 용량을 넘으면 비례하여 줄인다(§3.3).
3. **Eviction Controller는 재사용할 물리 블록을 선택한다.** 빈 블록을 먼저 사용하고, 부족하면 timeout이 지난 세션의 캐시와 quota 초과 점유에서 차례로 회수한다(§3.4).

![세션 수요 추적, quota 계산, 블록 회수로 구성된 QuotaServe](figures/005_quotaserve_overview.png)

*Figure 5. QuotaServe의 구성과 동작 흐름. 요청 도착·완료 시 세션 상태와 quota를 갱신하고, 블록 할당 시 회수할 캐시를 선택한다. 하단의 블록 관리 계층은 실제 점유량, 요청 참조 수, 세션과 캐시 블록의 연결 관계를 관리한다.*

Table 1은 세션 추적, quota 계산, 캐시 회수에 사용하는 핵심 기호를 정리한다.

| 기호 | 의미 |
| --- | --- |
| $i$, $s$, $r$, $a$ | 각각 앱, 세션, 요청, 새 블록을 요청한 앱 |
| $B$ | 공유 KV 풀의 전체 블록 수 |
| $S_i$ | 앱 $i$에서 quota 계산에 포함하는 세션 집합 |
| $H_i$ | $S_i$ 중 footprint를 관측한 세션 집합 |
| $m_r$ | 정상 완료된 요청 $r$에서 관측한 고유 물리 KV 블록 수 |
| $d_s$ | 세션 $s$에 기록한 가장 최근 요청의 footprint |
| $D_i$, $\bar D_i$ | 앱별 평균 footprint와, 미관측 세션에 적용할 평균 또는 초기값 |
| $\ell_s$, $g_s$ | 세션 $s$가 idle 상태로 전환된 시각과 후속 요청까지의 think time |
| $G_i$, $T_i$ | 앱별 평균 think time과 idle timeout |
| $w_i$, $W$ | 앱 $i$의 추정 수요와 모든 앱의 수요 합 |
| $q_i$ | 앱 $i$의 quota |
| $n_i$ | 앱 $i$가 실제로 점유한 물리 블록 수 |
| $F_i$ | 앱 $i$의 캐시 중 요청 참조 수가 0인 회수 가능 블록 집합 |
| $Z$ | 세션 만료에 따라 등록한 우선 회수 후보 블록 집합 |
| $\mathcal E_a$ | 앱 $a$의 신규 할당을 고려할 때 quota를 초과하고, 회수 가능한 블록이 있는 앱 집합 |

*Table 1. QuotaServe의 핵심 기호. Footprint, 수요, quota, 점유량의 단위는 KV 블록이다.*

### 3.2 Session Demand Tracking

Demand Tracker는 세션별 KV 사용량과 후속 요청까지의 대기 시간을 관측한다. KV 사용량은 세션의 문맥을 보존하는 데 필요한 공간을 추정하는 데 사용하고, 대기 시간은 해당 세션을 언제까지 quota 계산에 포함할지 정하는 데 사용한다. 아래에서는 애플리케이션을 $i$, 그 애플리케이션에 속한 세션을 $s$, 세션이 보낸 요청을 $r$로 나타낸다.

**(1) 요청 도착: 세션을 등록한다.** 앱 $i$에서 quota 계산에 포함하는 세션들의 집합을 $S_i$라 한다. 세션 $s$의 요청 $r$이 도착하면 다음과 같이 $s$를 등록한다.

$$
S_i\leftarrow S_i\cup\{s\}.
$$

$S_i$에는 요청이 큐에서 대기하거나 실행 중인 세션과, 응답 완료 후 idle timeout이 지나기 전까지 다음 요청을 기다리는 세션이 포함된다. 같은 세션에서 여러 요청을 보내더라도 세션 수는 한 번만 센다.

**(2) 요청 완료: 사용한 KV 공간을 관측한다.** 세션 $s$의 요청 $r$이 정상 완료되면, 블록에 대한 요청의 참조를 해제하기 직전에 해당 요청이 사용한 고유 물리 KV 블록 수를 센다. 이 값을 요청의 footprint $m_r$라 한다. 캐시에서 재사용한 블록과 새로 계산한 KV를 저장한 블록을 모두 포함하되, 같은 물리 블록은 한 번만 센다. 일부만 채워진 할당 블록도 한 블록으로 계산한다.

세션 $s$에 기록하는 최근 footprint를 $d_s$, $S_i$ 중 footprint를 관측한 세션들의 집합을 $H_i$라 한다. 요청이 완료되면 $d_s$를 새 관측값 $m_r$로 갱신하고, $s$를 $H_i$에 포함한다.

$$
d_s\leftarrow m_r,\qquad H_i\leftarrow H_i\cup\{s\}.
$$

따라서 $H_i\subseteq S_i$이다. 예를 들어 같은 앱의 세션 A는 첫 요청을 실행 중이고, B는 10블록을 사용한 뒤 다음 입력을 기다리며, C는 이전 요청에서 15블록을 사용한 뒤 두 번째 요청을 실행 중이라고 하자. B의 idle timeout이 지나지 않았다면 $S_i=\{A,B,C\}$, $H_i=\{B,C\}$이고, $d_B=10$, $d_C=15$이다.

아직 footprint를 관측하지 못한 세션에는 앱별 평균 footprint $D_i$를 추정값으로 사용한다. 이를 위해 앱 $i$의 요청이 정상 완료될 때마다 관측값 $m_r$를 이용하여 지수 가중 이동 평균(EWMA)을 갱신한다.

$$
D_i\leftarrow
\begin{cases}
m_r,&\text{첫 유효 관측},\\
(1-\alpha)D_i+\alpha m_r,&\text{이후 관측}.
\end{cases}
$$

$\alpha$는 새 관측값의 반영 비율이다. $d_s$는 해당 세션의 가장 최근 관측값이고, $D_i$는 앱 내 여러 요청의 관측값을 반영한 평균이다. 중단·오류 요청과 $m_r=0$인 요청은 두 값의 갱신에 사용하지 않는다.

**(3) 응답 이후: 다음 요청을 기다리는 동안 기록을 유지한다.** 세션 $s$의 모든 요청이 완료되면 idle 상태로 전환하고, 이 시각을 $\ell_s$에 기록한다. 이후 idle timeout이 지나기 전까지 $s$를 $S_i$에 남겨 두고 최근 footprint $d_s$를 유지한다. 앞선 예시의 세션 B가 사용자의 다음 입력을 기다리는 동안에도 $d_B=10$은 quota 계산에 포함된다.

**(4) 후속 요청 도착: think time과 timeout을 갱신한다.** 추적 중인 idle 세션의 후속 요청이 시각 $t$에 도착하면, 서버에서 관측한 think time은 $g_s=t-\ell_s$이다. 이 관측값으로 앱별 평균 think time $G_i$를 다음과 같이 EWMA로 갱신한다.

$$
G_i\leftarrow
\begin{cases}
g_s,&\text{첫 관측},\\
(1-\alpha)G_i+\alpha g_s,&\text{이후 관측}.
\end{cases}
$$

Idle 상태의 세션을 quota 계산에 포함하는 기간을 $T_i$라 한다. 이 idle timeout은 평균 think time $G_i$에 따라 다음과 같이 정한다.

$$
T_i=
\begin{cases}
T_0,&\text{think time 관측 전},\\
\max(T_{\min},\beta G_i),&\text{think time 관측 후}.
\end{cases}
$$

$T_0$는 초기 timeout, $T_{\min}$은 최소 timeout, $\beta$는 평균 think time에 곱하는 계수이다. 현재 구현은 $\alpha=0.2$, $T_0=60$초, $T_{\min}=5$초, $\beta=3$을 사용한다. 예를 들어 $G_i=20$초이면 timeout은 60초이고, $G_i=1$초이면 최소값을 적용하여 5초가 된다.

**(5) Timeout 경과: 세션을 수요 계산에서 제외한다.** 요청 도착과 완료 시, idle 세션의 대기 시간이 timeout에 도달했는지 확인한다. 시각 $t$에서 $t-\ell_s\ge T_i$이면 세션 $s$를 $S_i$와 $H_i$에서 제거하고, 기록한 footprint $d_s$도 삭제한다. 큐에서 대기하거나 실행 중인 요청이 있는 세션에는 이 만료 조건을 적용하지 않는다. 만료된 세션에서 후속 요청이 도착하면 다시 등록하고 footprint를 새로 관측한다. 세션이 만료되어도 관련 캐시는 즉시 삭제하지 않으며, 공간이 필요할 때 §3.4의 조건에 따라 회수한다.

### 3.3 Dynamic Quota Computation

Quota Allocator는 세션별로 추정한 필요 공간을 합산하여 앱별 quota를 계산한다. 전체 수요가 공유 KV 풀의 용량 이내이면 각 앱의 수요만큼 quota를 정하고, 용량을 넘으면 같은 비율로 줄인다. Quota는 요청 도착과 완료 시 세션 등록, footprint 갱신 및 만료 처리를 반영하여 재계산한다.

**(1) 세션별 필요 공간을 합산한다.** 앱 $i$에서 footprint를 관측한 세션 $s\in H_i$에는 최근 관측값 $d_s$를 사용하고, 아직 관측값이 없는 세션 $s\in S_i\setminus H_i$에는 앱별 평균 $D_i$를 사용한다.

앱 $i$에 유효한 관측값이 없어 $D_i$를 계산할 수 없으면, 관측값이 있는 다른 앱들의 $D_i$를 평균하여 사용한다. 어느 앱에도 관측값이 없으면 전체 KV 블록 수 $B$를 보호 대상으로 등록된 앱 수 $A$로 나눈 $B/A$를 사용한다. 이와 같이 선택한 평균 또는 초기값을 $\bar D_i$라 한다.

평균값으로 사용량을 추정할 세션 수를 $u_i$라 하면, 앱별 수요 $w_i$는 다음과 같다.

$$
u_i=\max(1,|S_i|)-|H_i|,
$$
$$
w_i=\max\!\left(1,\left\lceil\sum_{s\in H_i}d_s+u_i\bar D_i\right\rceil\right).
$$

합산식의 첫 항은 관측한 footprint의 합이고, 두 번째 항은 미관측 세션들의 추정 사용량이다. 예를 들어 전체 5개 세션 중 3개의 footprint가 8·10·12블록이고 $\bar D_i=10$이면, 나머지 2개 세션에 평균값을 적용하여 $w_i=8+10+12+2\times10=50$블록으로 계산한다.

추적 중인 세션이 없으면 $\max(1,|S_i|)$에 따라 $u_i=1$로 두어 평균 요청 하나만큼의 기본 수요를 유지한다. 세션을 구분할 정보가 없는 앱에도 이 기본값을 적용한다. 최종 수요는 블록 단위로 올림하고 최소 1블록으로 정한다.

**(2) 공유 풀의 용량에 맞춰 quota를 계산한다.** 모든 앱의 수요 합을 $W=\sum_i w_i$라 할 때, 정수화 전 quota $\hat q_i$는 다음과 같다.

$$
\hat q_i=w_i\min(1,B/W).
$$

$W\le B$이면 수요 $w_i$를 그대로 사용하고, $W>B$이면 각 앱의 수요에 $B/W$를 곱한다. 예를 들어 두 앱의 수요가 50블록과 30블록이고 전체 용량이 64블록이면, 각각 $64/80$을 곱해 quota를 40블록과 24블록으로 정한다.

Quota는 정수 블록 수여야 하므로, 먼저 $\hat q_i$의 정수 부분을 배분한다. 이후 배분 합이 $\min(B,W)$가 될 때까지 소수 부분이 큰 앱부터 한 블록씩 추가한다. 소수 부분이 같으면 앱 식별자 순서를 따른다. 이렇게 얻은 최종 quota를 $q_i$라 한다.

이때 추정 수요 $w_i$는 세션별 문맥 보존에 필요한 공간이고, quota $q_i$는 전체 용량을 고려한 보호 기준이다. 실제로 앱 $i$가 점유한 물리 블록 수는 $n_i$로 나타낸다. 같은 블록을 여러 세션이 공유하면 $w_i$에는 세션별로 포함될 수 있지만 $n_i$에는 한 번만 센다. 또한 여유 공간이 있으면 quota를 넘어 사용할 수 있으므로 $n_i>q_i$도 허용한다. 보호 대상으로 등록되지 않은 앱에는 $q_i=0$을 적용한다.

### 3.4 Quota-aware Cache Eviction

Eviction Controller는 새로운 KV 블록을 할당할 때 사용할 빈 블록이나 회수할 캐시 블록을 선택한다. 요청 참조 수(reference count)는 해당 블록을 현재 사용 중인 요청 수를 나타낸다. 따라서 참조 수가 0인 캐시 블록만 회수 후보가 된다. 앱 $i$에 속한 회수 가능 블록의 집합을 $F_i$라 한다.

**(1) Timeout이 지난 세션의 캐시를 구분한다.** QuotaServe는 요청 완료 시 해당 세션이 사용한 캐시 블록을 기록한다. 이 세션과 블록의 연결은 캐시 내용이 유효한 동안 유지하며, 세션이 만료되면 제거한다. 연결을 제거한 블록 중 다른 추적 세션과의 연결이 없고, 기록한 캐시 내용이 그대로 남아 있으며, 요청 참조 수가 0인 블록을 우선 회수 후보 집합 $Z$에 등록한다. 이후 새 요청이 해당 블록을 재사용하면 $Z$에서 제외한다.

**(2) Quota에 따른 회수 후보를 정한다.** 새 블록을 요청한 앱을 $a$라 한다. 앱 $a$에 블록 하나를 추가로 할당할 때 quota를 초과하며, 회수 가능한 캐시 블록이 있는 앱들을 후보 집합 $\mathcal E_a$에 포함한다.

$$
\mathcal E_a=\{i\mid n_i+\mathbf 1[i=a]>q_i,\ F_i\ne\varnothing\}.
$$

여기서 $\mathbf 1[i=a]$는 요청한 앱의 점유량에만 신규 할당량 1블록을 반영한다. 따라서 요청한 앱이 이미 quota만큼 점유하고 있다면, 해당 앱의 캐시도 회수 후보에 포함될 수 있다.

**(3) 회수 우선순위에 따라 블록을 선택한다.** Eviction Controller는 다음 순서로 블록을 선택한다.

1. **빈 블록을 사용한다.** 캐시 내용이 없는 빈 블록이 있으면 이를 할당한다.
2. **Timeout이 지난 세션의 캐시를 회수한다.** 빈 블록이 없으면 $Z$에서 가장 오래 사용되지 않은 블록을 선택한다.
3. **Quota를 초과하는 앱의 캐시를 회수한다.** $Z$도 비어 있으면, $\mathcal E_a$에 속한 앱들의 회수 가능한 블록을 대상으로 LRU 순서에 따라 회수 대상을 선택한다.
4. **전체 회수 가능 캐시에 LRU를 적용한다.** 앞 단계에서 회수 대상을 찾지 못하면 전체 회수 가능 블록에서 LRU 순서로 선택한다. 이때 quota 이내인 앱의 캐시도 회수할 수 있으며, 이를 quota 보호 예외로 기록한다.

회수 가능한 블록 자체가 없으면 기존 서빙 엔진의 메모리 부족 처리 절차를 따른다. 여러 블록을 할당할 때에는 블록마다 점유량 $n_i$와 회수 후보를 갱신한다.

### 3.5 Example Scenario

Chat 세션 5개와 Agent 세션 2개가 $B=80$블록의 KV 풀을 공유하는 상황을 고려한다. 각 Chat 세션의 최근 요청은 10블록, 각 Agent 세션의 최근 요청은 15블록을 사용했다. 예시에서는 세션 간 공유 블록이 없고, 이 캐시들이 모두 풀에 남아 있다고 가정한다. Table 2는 다음 단계에 따른 quota와 실제 점유량의 변화를 보여 준다.

**(1) 관측한 footprint로 quota를 계산한다.** 모든 세션의 footprint를 관측했으므로 $H_i=S_i$이며, 미관측 세션 수 $u_i$는 0이다. 세션별 $d_s$를 합산하면 Chat의 수요는 $w_{\mathrm{Chat}}=5\times10=50$, Agent의 수요는 $w_{\mathrm{Agent}}=2\times15=30$블록이다. 전체 수요 $W=80$이 풀의 용량과 같으므로 quota는 각각 $q_{\mathrm{Chat}}=50$, $q_{\mathrm{Agent}}=30$으로 정한다. 이 시점의 실제 점유량 $n_i$도 각각 50블록과 30블록이다.

**(2) Chat이 다음 입력을 기다리는 동안 수요를 유지한다.** 다섯 Chat 세션이 모두 응답을 받고 idle 상태로 전환하면 실행 중인 Chat 요청은 0개가 된다. 그러나 각 세션의 idle timeout이 지나기 전까지는 다섯 세션 모두 $S_{\mathrm{Chat}}$에 남고, 기록한 $d_s=10$도 유지된다. 따라서 Chat의 수요와 quota는 50블록으로 유지된다.

**(3) Agent 세션 하나가 만료되면 quota를 갱신한다.** 다른 세션들은 만료되지 않은 상태에서, 한 Agent 세션의 대기 시간이 $T_{\mathrm{Agent}}$에 도달했다고 하자. 다음 요청 도착·완료 이벤트에서 이 세션을 $S_{\mathrm{Agent}}$와 $H_{\mathrm{Agent}}$에서 제거하고 $d_s$를 삭제한다. 남은 Agent 세션의 footprint는 15블록이므로 $w_{\mathrm{Agent}}=q_{\mathrm{Agent}}=15$가 된다. 이때 캐시를 즉시 삭제하지 않으므로 실제 점유량은 여전히 $n_{\mathrm{Agent}}=30$이다. 만료된 세션의 15블록에 기존 캐시 내용이 남아 있고 요청 참조 수가 모두 0이면, 이 블록들을 $Z$에 등록한다.

**(4) 새 할당이 필요하면 만료 캐시를 먼저 회수한다.** Chat의 후속 요청이 timeout 전에 도착하여 블록 하나를 추가로 요청한다고 하자. 풀의 80블록이 모두 점유되어 빈 블록이 없으므로, $Z$에서 LRU 순서에 따라 Agent 블록 하나를 회수하여 Chat에 할당한다. 그 결과 실제 점유량은 $n_{\mathrm{Chat}}=51$, $n_{\mathrm{Agent}}=29$가 된다. Chat의 새 요청이 완료되어 footprint가 갱신되기 전까지, 이 예시의 quota는 각각 50블록과 15블록으로 유지된다.

| 단계 | Chat quota | Agent quota | Chat 점유량 | Agent 점유량 |
| --- | ---: | ---: | ---: | ---: |
| (1) Footprint 관측 및 quota 계산 | 50 | 30 | 50 | 30 |
| (2) Chat의 후속 입력 대기 | 50 | 30 | 50 | 30 |
| (3) Agent 세션 하나의 만료 | 50 | 15 | 50 | 30 |
| (4) 만료 블록을 Chat에 재할당 | 50 | 15 | 51 | 29 |

*Table 2. 세션 상태 변화와 블록 재할당에 따른 quota 및 실제 점유량. 단위는 KV 블록이다.*

---

## 4. Implementation

QuotaServe를 vLLM V1의 요청 스케줄러와 KV 블록 관리 경로에 구현하였다. 스케줄러의 요청 등록·완료 이벤트로 세션 상태와 quota를 갱신하고, 블록 할당 시 회수 대상을 선택한다. 기존 요청 스케줄링 알고리즘과 모델 연산 커널은 유지한다.

### 4.1 Request Metadata and Session Tracking

서버는 요청의 추가 인자에서 `application_id`와 `session_id`를 읽고, 두 식별자의 조합으로 세션을 구분한다. 요청이 스케줄러 큐에 들어오면 해당 세션을 등록한다. 같은 세션에 여러 미완료 요청이 있어도 수요에는 한 세션으로 반영하며, 마지막 요청이 종료되면 idle 상태로 전환한다. 정상 완료된 요청에 대해서는 블록을 해제하기 직전에 footprint를 관측하여 세션별 최근 값과 앱별 평균을 갱신한다. 여러 KV 그룹에서 중복되는 물리 블록은 한 번만 세고, null 블록은 제외한다. 중단된 요청은 세션 상태만 갱신하고 footprint 관측에는 사용하지 않는다.

세션 만료는 요청 등록·종료와 footprint 관측에 따른 quota 갱신 시 확인한다. 따라서 별도의 주기적 작업 없이 요청 처리 경로에서 보존 기간을 관리한다. 세션 식별자가 없는 요청에는 앱별 평균 footprint를 사용한다.

애플리케이션 식별자는 클라이언트가 제공한 cache salt와 함께 캐시 키에 반영한다. 이로써 같은 접두부라도 앱이 다르면 별도 캐시 항목으로 관리한다. 세션 식별자는 캐시 키에 포함하지 않으므로 같은 앱의 세션들은 접두부를 공유할 수 있다. 평가에서는 LRU에도 동일한 캐시 분리 조건을 적용한다.

### 4.2 Block Accounting and Eviction

요청 처리가 끝나도 KV 블록은 후속 요청에서 재사용하기 위해 캐시에 남을 수 있다. 따라서 블록을 관리할 때에는 현재 사용 여부와 이후 재사용을 위한 기록을 함께 관리한다.

- **요청 참조 수**는 현재 해당 블록을 사용하는 요청의 수다. 하나라도 사용 중이면 블록을 회수할 수 없다. 모든 요청이 사용을 마쳐 참조 수가 0이 되면 회수 후보가 될 수 있다.
- **세션 연결**은 해당 블록을 사용한 세션의 기록이다. 요청이 끝난 뒤에도 연결을 유지하여, 그 세션의 후속 요청을 기다리고 있음을 나타낸다. 세션의 대기 시간이 timeout을 넘으면 연결을 제거한다.

예를 들어 Chat 세션 A의 요청이 끝나면, 다른 요청이 사용하지 않는 블록은 요청 참조 수가 0이 된다. 그러나 A가 다음 입력을 기다리는 동안에는 세션 연결이 남는다. 이후 A가 만료되고 해당 블록에 연결된 다른 세션도 없으면, 그 블록을 만료 캐시의 우선 회수 후보로 등록한다. 이 후보들의 집합이 $Z$다. 등록된 블록은 새로운 할당에 공간이 필요할 때 회수한다.

Table 3은 요청 도착부터 캐시 재할당까지 각 이벤트에서 갱신하는 정보를 정리한다.

| 이벤트 | 갱신 내용 |
| --- | --- |
| 요청 등록 | 세션을 등록하고, 후속 요청이면 이전 응답 이후의 대기 시간을 관측한다. 만료된 세션을 확인하고 quota를 갱신한다. |
| 정상 요청 완료 | 사용한 고유 블록 수를 기록하고 세션과 블록을 연결한다. 더 이상 사용 중인 요청이 없는 캐시 블록은 해당 앱의 LRU 목록에 넣는다. |
| 캐시 재사용·블록 할당 | 해당 블록을 사용 중으로 표시하고 회수 후보에서 제외한다. 기존 블록을 재사용하면 점유량은 유지하고, 새로 할당받으면 점유량을 늘린다. |
| 세션 만료 | 해당 세션을 수요 계산에서 제외하고 블록 연결을 제거한다. 다른 세션과 연결되지 않았으며 사용 중인 요청도 없는 캐시 블록을 $Z$에 넣는다. |
| 캐시 회수·재할당 | 이전 캐시 정보와 회수 후보 기록을 제거한다. 다른 앱에 재할당하면 이전 앱의 점유량을 줄이고 새 앱의 점유량을 늘린다. |
| 캐시 초기화 | 관측값과 대기 중인 세션, 세션과 블록의 연결을 초기화한다. 미완료 요청의 세션은 유지하고, 회수 후보와 빈 블록 목록을 다시 구성한다. |

*Table 3. 요청과 캐시 상태가 바뀔 때 갱신하는 정보.*

물리 블록이 다른 내용으로 재사용되는 경우를 구분하기 위해, 세션 연결에는 블록 식별자와 캐시 해시를 함께 기록한다. 해시가 달라지면 과거 세션의 연결을 적용하지 않으며, 이전 턴의 캐시는 내용이 유효한 동안 연결을 유지한다. 여러 세션이 공유하는 블록은 마지막 연결이 제거된 뒤 만료 캐시의 우선 회수 후보가 될 수 있다.

회수 가능한 블록은 앱별 LRU 목록으로 관리한다. Quota에 따른 회수에서는 §3.4의 후보 앱별 목록 선두를 비교하여 가장 오래된 블록을 선택하며, 만료 캐시 집합 $Z$에도 LRU를 적용한다. 다시 사용되는 블록은 회수 후보에서 제외한다. KV 상태가 없는 빈 블록은 별도로 관리하여 새 할당에 우선 사용한다.


### 4.3 Configuration and Measurement

실행 옵션으로 LRU, LFU, FIFO, QuotaServe 중 회수 정책을 선택하고, QuotaServe에는 대상 애플리케이션과 초기 idle timeout을 지정한다. 이후 timeout은 서버에서 관측한 think time으로 갱신하며, 클라이언트의 대기 시간 설정은 입력받지 않는다. 평가에 사용한 매개변수는 Table 4에 정리하였다.

LRU는 vLLM의 기존 회수 경로를 사용한다. FIFO는 블록이 캐시에 처음 등록된 순서를 유지하며, 재사용 시 순서를 변경하지 않는다. LFU는 캐시 등록 시 빈도를 1로 초기화하고, 요청이 접두부 블록을 참조할 때마다 증가시킨다. 사용 중인 블록의 추가 참조도 포함하며, 빈도가 같으면 마지막 참조가 오래된 블록을 먼저 회수한다. 두 정책은 캐시 내용이 없는 빈 블록을 우선 사용하고, 요청 참조 수가 0인 캐시 블록만 회수한다. 회수·초기화 시 빈도와 순서 기록을 제거한다.

QuotaServe의 정책 로그에는 세션 수, 수요, quota와 timeout을 기록한다. 캐시 회수는 만료 캐시 회수, quota 초과 회수, 보호 예외에 따른 회수로 구분한다. 클라이언트는 요청 전송·완료 시각과 첫 토큰 도착 시각을 기록하고, 서버의 실행·큐 대기 요청 수를 주기적으로 수집한다.

구현 검증에서는 여러 idle 세션의 수요 합산, 같은 세션의 동시 요청 처리, timeout 갱신과 회수 순서를 확인하였다. 공유 블록과 사용 중인 블록의 보호, 재할당된 블록에 대한 과거 연결의 무효화, 캐시 초기화 및 요청 메타데이터 전달도 검사하였다.

---

## 5. Evaluation

여러 Chat·Agent 세션이 공유 KV 풀을 사용하는 조건에서 QuotaServe와 global LRU를 비교한다. 평가는 애플리케이션별 캐시 적중률과 TTFT, 블록 회수 양상을 중심으로 구성한다. 모든 요청은 실제 vLLM CPU 서버에서 추론을 수행한다.

### 5.1 Workload and Experimental Setup

**워크로드.** ShareGPT 대화와 Terminal-Bench 작업 이력에서 각각 Chat과 Agent 요청을 구성하였다. 세션 길이와 문자 수 조건으로 정규화한 앱별 100개 세션에서 개발 실험에 사용한 세션을 제외하고, 고정 난수로 Chat 20개와 Agent 40개를 선택하였다. 세션마다 첫 5턴을 재생하므로 한 실행은 Chat 100건과 Agent 200건을 포함한다. 구현과 표본을 고정한 뒤 동일한 60개 세션을 정책별로 세 번 반복하여, 각 정책에서 900개 요청을 처리하였다.

입력에는 모델의 기본 chat template를 적용하고, 출력은 원본 응답을 같은 토크나이저로 변환한 길이만큼 생성한다. 후속 요청에는 생성 결과 대신 원본 대화·작업 이력을 사용하여 두 정책의 입력 문맥을 일치시킨다. 따라서 두 앱 모두 이전 턴의 접두부를 재사용한다. 평균 입력 길이는 Chat 305.75토큰, Agent 535.25토큰이며, 평균 출력 길이는 각각 65.47토큰과 72.27토큰이다. 입력과 출력을 합한 최대 요청 길이는 1,822토큰이다.

**요청 전송.** 세션 시작 시각은 첫 20초의 균등분포에서 한 번 추출하고 모든 실행에 동일하게 적용한다. 세션들은 독립적으로 진행하되, 한 세션에서는 응답 완료 후 Chat 20초, Agent 1초를 기다린 뒤 다음 요청을 보낸다. QPS는 고정하지 않는다. 이 방식에서는 정책에 따른 응답 시간 차이가 후속 요청의 도착 시각에도 반영된다.

**자원과 실행 조건.** 두 정책에 Table 4의 설정을 동일하게 적용하였다. 각 실행은 별도 서버에서 시작하며, 예열 후 캐시와 정책 상태를 초기화한다. 세션의 첫 요청도 측정에 포함하고, 마지막 턴임을 알리는 정보는 서버에 전달하지 않는다.

| 항목 | 설정 |
| --- | --- |
| 실행 환경 | macOS arm64 CPU, FP32, OpenMP 4개 스레드 |
| 모델 | SmolLM2-135M-Instruct |
| 클라이언트 세션 | Chat 20개, Agent 40개; 세션당 5턴 |
| 최대 동시 실행 요청 | 16개 |
| 최대 문맥 길이 / 스케줄링 토큰 예산 | 8,192 / 1,024토큰 |
| KV 풀 | 1,728블록 × 16토큰 = 27,648토큰 슬롯 |
| Prefix caching / 생성 설정 | 두 정책 모두 활성화 / Temperature 0, 원본 응답 길이까지 생성 |
| QuotaServe 매개변수 | $\alpha=0.2$, $T_0=60$초, $T_{\min}=5$초, $\beta=3$ |
| 반복 | 동일 검증 표본 3회, 정책별 900개 요청 |

*Table 4. 실험 구성. KV 용량은 null 블록을 제외한 값이다.*

평가 지표는 평균 및 p95 TTFT와 캐시 적중률이다. 본 평가의 TTFT는 클라이언트 관점의 초기 응답 지연으로, 클라이언트가 요청을 전송한 시점부터 첫 출력 토큰을 수신할 때까지의 시간으로 측정한다. 캐시 적중률은 전체 입력 토큰 중 재사용된 토큰의 비율로 계산한다. 각 지표는 세 번의 실행에서 수집한 요청 기록을 합산하여 산출한다. 상세 검증과 재현 자료는 Appendix C에 제시한다.

### 5.2 Application-Level Performance

QuotaServe는 두 애플리케이션 모두에서 평균 TTFT와 캐시 적중률을 개선하였다(Figure 6). 전체 평균 TTFT는 13.551초에서 12.113초로 10.61% 감소하였고, 캐시 적중률은 46.821%에서 59.959%로 13.14%p 증가하였다. Chat의 평균 TTFT 감소율은 14.46%, Agent는 8.78%였다. 적중률 증가는 각각 27.30%p와 9.09%p로, 후속 요청까지 더 오래 기다리는 Chat에서 개선 폭이 컸다.

![애플리케이션별 성능과 정책별 캐시 회수 횟수](figures/006_validation_app_results.png)

*Figure 6. 애플리케이션별 (a) 평균 TTFT, (b) p95 TTFT, (c) 캐시 적중률과 (d) 정책별 캐시 블록 회수 횟수. (d)의 QuotaServe 막대는 만료 세션 캐시와 quota 초과 점유에서의 회수를 구분한다. 동일한 60개 세션을 세 번 실행한 정책당 900개 요청의 합산 결과이다.*

> [!TIP]
> LFU·FIFO는 구현과 축소 CPU 동작 확인을 마쳤으며, GPU 평가에서 LRU·LFU·FIFO·QuotaServe를 동일한 워크로드와 자원 조건으로 비교할 예정이다.

Figure 6(b)는 두 애플리케이션 모두에서 p95 TTFT가 감소했음을 보여 준다. Chat과 Agent의 p95 TTFT는 각각 27.490초와 26.787초로 감소하였으며, 전체 p95는 LRU보다 15.24% 낮았다.

| 대상 | 정책 | 평균 TTFT (초) | p95 TTFT (초) | 캐시 적중률 (%) |
| --- | --- | ---: | ---: | ---: |
| Chat | Global LRU | 13.097 | 33.423 | 38.899 |
| Chat | QuotaServe | 11.204 | 27.490 | 66.198 |
| Agent | Global LRU | 13.778 | 31.310 | 49.084 |
| Agent | QuotaServe | 12.568 | 26.787 | 58.176 |
| 전체 | Global LRU | 13.551 | 31.946 | 46.821 |
| 전체 | QuotaServe | 12.113 | 27.079 | 59.959 |

*Table 5. 애플리케이션별 성능. 정책당 Chat 300건과 Agent 600건을 포함하며, 전체 값은 두 앱의 요청 기록을 합산하여 계산하였다.*

### 5.3 Cache Eviction

블록 회수 횟수는 유효한 캐시 항목이 제거될 때마다 집계하며, 빈 블록 할당은 제외한다. Figure 6(d)에서 캐시 블록 회수는 총 12,139회에서 8,603회로 29.13% 감소하였다. QuotaServe에서는 만료 세션의 캐시에서 4,594회, quota 초과 점유에서 4,009회 회수하였으며, 보호 예외에 따른 회수는 발생하지 않았다. 이 결과는 측정 중 사용된 회수 경로를 보여 주지만, timeout과 quota가 각각 성능에 기여한 정도를 분리하지는 않는다.

### 5.4 Limitations

첫째, 본 평가는 단일 인스턴스의 CPU 서빙 환경에서 수행하였으며, 여러 인스턴스로 구성된 분산 서빙 환경에서는 검증하지 못하였다. 분산 환경에서는 요청 라우팅과 KV 상태의 배치에 따라 인스턴스별 세션 수요와 캐시 재사용 기회가 달라질 수 있다. 따라서 여러 GPU 인스턴스에서 라우팅 정책과 함께 동작할 때의 효과와 관리 비용을 추가로 평가해야 한다.

둘째, EWMA 계수 $\alpha$, 초기 timeout $T_0$, 최소 timeout $T_{\min}$, 평균 think time에 곱하는 계수 $\beta$를 고정하였다. Timeout 자체는 관측한 think time에 따라 변하지만, 이를 조절하는 매개변수는 워크로드에 맞춰 자동으로 조정하지 않는다. 관측된 요청 이력만으로는 오래 기다리는 세션과 종료된 세션을 구분하기 어려우므로, 재사용할 캐시의 보존과 불필요한 공간 점유 사이에서 적절한 값을 선택해야 한다. 다양한 요청 간격과 부하 조건에서 매개변수의 민감도를 분석하고 자동 조정 방법을 설계하는 것이 후속 과제이다.

셋째, 현재 구현은 앱별로 캐시 항목을 분리하므로, 여러 앱이 동일한 접두부를 사용하면 중복 저장과 계산이 발생할 수 있다. 앱 간 공유를 지원하려면 공유 블록의 메모리 비용을 앱별 점유량과 quota에 반영하고, 이를 재사용할 다른 앱의 수요를 고려하여 회수 여부를 결정해야 한다. 이러한 비용 배분과 회수 정책을 설계하고 평가하는 것이 후속 과제이다.


---

## 6. Related Work

### 6.1 Prefix Reuse and Session State

PagedAttention은 블록 단위 KV 메모리 관리를, Prompt Cache와 SGLang은 공통 접두부의 KV 재사용을 지원한다 [1, 7, 8]. Pensieve는 다중 턴 대화의 상태를 GPU·CPU 메모리에 보관하고 비활성 시간과 재계산 비용에 따라 회수 대상을 정한다 [12]. QuotaServe는 이러한 재사용 상태를 공유 KV 풀에 보관할 때, 세션별 수요를 합산하여 애플리케이션별 보호량을 계산한다.

### 6.2 Eviction for Heterogeneous Workloads

UniCache는 세션 내·요청 간 재사용을 구분하고 적중 효율을 고려하여 이질적인 워크로드의 캐시를 관리한다 [4]. KVFlow와 ScaleSim은 Agent의 향후 호출 정보를 회수와 사전 적재에 활용하며 [15, 16], S3-FIFO는 FIFO 큐로 재사용이 적은 항목을 걸러 낸다 [9]. QuotaServe는 관측한 세션별 KV 사용량과 think time으로 수요와 보존 기간을 갱신하고, 만료 여부와 앱별 quota에 따라 LRU의 회수 범위를 정한다.

### 6.3 Shared Cache Allocation

Memshare는 애플리케이션별 예약 공간과 동적 공유를 결합하고 [3], Cliffhanger는 용량에 따른 적중률 변화를 이용해 공간을 배분한다 [13]. FairRide는 여러 사용자가 공유하는 캐시 항목의 공정한 배분을 다룬다 [14]. QuotaServe는 후속 요청을 기다리는 세션의 KV 수요를 앱별 보호량에 반영한다.

### 6.4 Request Placement and KV Storage

Preble은 캐시 재사용과 연산 부하를 고려한 요청 배치를, Mooncake는 분산 KV 저장 공간을 활용한 서빙을 다룬다 [10, 11]. QuotaServe는 요청이 도착한 인스턴스 내부의 캐시 회수를 제어하며, 분산 배치 정책과의 결합은 후속 과제이다.

---

## 7. Conclusion

본 연구는 재사용 간격과 공간 수요가 다른 애플리케이션들이 KV 캐시를 공유할 때 발생하는 캐시 간섭을 완화하기 위해 QuotaServe를 제안하였다. QuotaServe는 실행·큐 대기 중인 세션과 후속 요청을 기다리는 세션의 최근 KV 점유량을 합산하여 앱별 quota를 계산한다. 관측한 재요청 간격으로 보존 기간을 조정하고, 공간이 부족하면 기간이 지난 세션의 캐시와 quota 초과 점유를 순서대로 회수한다. 이를 통해 세션의 대기 중 수요를 보호량에 반영하면서 사용되지 않는 공간을 다른 앱이 활용하도록 한다.

ShareGPT와 Terminal-Bench의 60개 세션을 vLLM CPU 서버에서 세 번 재생한 결과, global LRU 대비 전체 평균 TTFT는 10.61% 감소하고 캐시 적중률은 13.14%p 증가하였다. Chat과 Agent 모두에서 개선이 관측되었다. 이 결과는 해당 조건에서 세션 수요 추정과 회수 정책을 결합한 효과를 보여 준다. GPU 환경과 다양한 세션 유입 조건에서의 평가, 구성요소별 비교를 통해 개선의 원인과 적용 범위를 검증하는 것이 후속 과제이다.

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


---

## Appendix A. Properties and Overhead

Quota 합은 사용 가능한 물리 용량 $B$를 넘지 않지만, 개별 앱의 실제 점유량은 quota를 넘을 수 있다. 또한 수요 점수는 최근 세션별 관측의 합이므로 실제 상주량이나 다음 요청의 정확한 필요량과 일치할 필요는 없다. 공유 블록은 세션별 수요에 중복 반영될 수 있고, sliding-window 또는 hybrid 모델의 완료 시점 점유량은 실행 중 최대 점유량과 다를 수 있다.

$Z$가 비어 있고 $\mathcal E_a$가 비어 있지 않으면, 요청자가 아닌 앱 $j$의 점유량이 $n_j\le q_j$일 때 해당 앱은 quota에 따른 회수 후보에서 제외된다. 그러나 $Z$의 블록은 quota 이내에서도 회수할 수 있고, $\mathcal E_a$가 비어 보호 예외를 적용할 때도 이 보호가 성립하지 않는다. 모든 경로에서 실행 중인 요청이 참조하는 블록은 회수하지 않는다. 이러한 조건은 특정 세션의 접두부 전체를 보장하지 않는다.

연산 비용은 앱 수뿐 아니라 추적 중인 세션과 세션·블록 연결 수에도 의존한다. 세션 수를 $S$, 저장한 세션·블록 연결 수를 $R$라 하자. 완료 요청의 고유 블록 계상은 참조 블록 수 $L_r$에 대해 기대 $O(L_r)$이고, 이전 연결 정리는 해당 세션에 저장된 연결 수에 비례한다. 대기 세션 검사와 수요 합산은 $O(S)$, quota의 정수 배분은 $O(A\log A)$이다. 만료 처리에는 제거하는 연결 수에 비례한 작업이 추가되며, 우선 후보가 늘어나면 $Z$를 정렬하는 데 $O(|Z|\log|Z|)$이 든다.

빈 블록과 이미 정렬된 $Z$에서의 선택은 $O(1)$이다. Quota 초과 후보에서는 앱별 LRU 선두를 비교하므로 후보 목록이 있는 앱 수를 $K$라 할 때 블록당 $O(K)$가 든다. 추가 공간은 블록 상태, 앱·세션 상태, 연결 기록을 포함하여 $O(B+A+S+R)$이다. 하나의 물리 블록에 여러 세션의 연결이 존재할 수 있으므로 $R$을 $B$로 대체할 수 없다. 현재 구현은 세션 스캔과 후보 정렬을 사용하며, 대규모 세션 환경에서의 정책 실행 비용은 별도 측정이 필요하다.

---

## Appendix B. Routing Simulation

Mooncake의 공개 트레이스 [11]에서 인스턴스 용량 조건을 충족하는 Conversation 11,774건과 Tool & Agent 23,394건을 상대 도착 시각에 맞춰 혼합하였다. 8개 인스턴스 각각에 65,536토큰의 KV 풀을 두고, 실행 중인 요청과 LRU 접두부 캐시가 이를 공유하도록 하였다. 이는 Llama-3.2-3B의 BF16 KV 기준 7 GiB에 해당한다. KV 용량은 24 GiB GPU의 메모리 사용 비율 0.6과 가중치·실행 메모리를 고려하여 7 GiB로 가정하였다.

요청은 입력·출력 전체의 KV 공간을 예약하며, 인스턴스당 최대 16개 요청이 고정된 연산 처리율을 균등하게 나누어 사용한다. 이 시뮬레이션에서는 요청 단위의 동시 실행을 모사하고, 동일한 트레이스와 자원 조건에서 캐시 우선, 부하 우선, 캐시·부하 결합 정책의 캐시 적중률과 부하 편차를 비교하였다.

처리율을 유지한 채 도착률만 2배로 높인 추가 실행에서는 대기가 누적되고 모든 정책의 부하 CV가 0.01 미만으로 줄었다. Figure 4는 제시한 부하 조건에서 공유 인스턴스 풀 내부의 라우팅 정책에 따라 나타나는 캐시 재사용과 부하 분산의 절충을 보여준다.
