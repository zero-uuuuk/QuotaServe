# QuotaServe: Application-Level Soft KV Cache Quotas in Front of Global LRU

## Abstract

하나의 LLM serving instance는 API를 통해 programming, roleplay, general Q&A, productivity, education 등 서로 다른 도메인을 다루는 여러 애플리케이션의 요청을 함께 처리하며, 이 애플리케이션들은 동일한 논리적 KV Cache pool을 공유한다. 애플리케이션은 최근 자신의 `Input + Output` token 규모와 `Cached / Input` 재사용 성향에 비례하는 만큼의 KV Cache를 확보하면 단독 실행에 가까운 hit rate와 throughput을 낸다.

문제는 그만큼의 KV Cache를 보장하는 주체가 없다는 점이다. vLLM을 비롯한 현재 serving engine은 evictable cached block을 전역 LRU 하나로 관리하므로, victim 선택이 애플리케이션 단위의 기준 없이 순간적인 request 분포에 의해 결정된다. 도착률이 높거나 신규 block 생성량이 많은 애플리케이션이 free queue를 자신의 최근 block으로 계속 채우면, think time이나 tool execution을 기다리던 다른 애플리케이션의 재사용 가능한 prefix가 queue head 쪽으로 밀려 재사용되기 전에 통째로 방출된다. 본 연구는 이를 **cross-application cache interference**로 정의한다.

QuotaServe는 global LRU와 application-level victim selection을 결합해 이 문제를 완화한다. 애플리케이션별 input, output, cached token rate를 request 기반 EWMA로 추적해 borrowable soft-quota 비율을 계산하고, cached block을 회수해야 할 때 quota를 초과한 애플리케이션을 global LRU보다 먼저 victim으로 선택한다. 선택된 애플리케이션 내부의 block은 기존 LRU 순서에 따라 회수한다. Cache capacity에 여유가 있는 동안에는 애플리케이션이 quota를 초과해 block을 보관할 수 있으며, eviction이 필요해지면 초과분부터 회수된다.

---

## 1. Introduction

### 1.1 Mixed-Application LLM Serving

LLM을 API 형태로 배포하면 하나의 물리적 또는 논리적 serving instance가 서로 다른 도메인의 애플리케이션 요청을 함께 처리한다. OpenRouter가 100조 개가 넘는 token의 실제 platform traffic을 분석한 결과, programming, roleplay, translation, general Q&A, productivity, education, creative writing 등 다양한 사용 도메인이 관찰되었다 [1]. 이러한 애플리케이션의 LLM 호출은 주로 multi-turn 대화를 이어가는 Chat과 tool 호출 및 reasoning step을 반복하는 Agent 형태로 구성되며, 동일한 model과 논리적 KV Cache pool을 공유한다.

Chat은 대화 이력을 다음 turn의 입력에 포함하고, Agent는 이전 step의 지시문, model output, tool 결과를 다음 호출의 prefix로 다시 사용한다. 이러한 호출 구조는 이전에 계산한 KV state를 재사용할 수 있는 높은 잠재력을 제공한다. Agentix는 동일 program에 속한 LLM call 사이에서 90% 이상의 prefix-cache hit rate를 보고했으며, TraceLab은 coding-agent workload에서 긴 context의 반복 사용과 tool 호출 및 human-paced gap을 관찰했다. SGLang 또한 multi-turn Chat의 대화 이력과 Agent program의 이전 호출에서 KV Cache를 재사용할 수 있음을 보였다 [2, 3, 4].

본 연구에서 동일한 vLLM 설정으로 측정한 ShareGPT와 Terminal-Bench 역시 유사한 규모의 input-token 분포를 보였다. 두 benchmark의 request별 mean prefix-cache hit rate는 각각 `70.7%`와 `75.8%`였다(Figure 1).

![Figure 1. ShareGPT와 Terminal-Bench의 input-token distribution과 mean KV-cache hit rate.](figures/001_workload_characteristics.png)

*Figure 1. 동일한 vLLM 설정에서 측정한 ShareGPT와 Terminal-Bench benchmark의 input-token distribution과 평균 KV-cache hit rate. 각 benchmark는 성공 요청 1,000건을 사용했으며, 왼쪽은 request별 input-token histogram, 오른쪽은 prefix-cache hit rate의 평균을 나타낸다.*

Prefix cache hit의 이익은 해당 prefix를 재사용하는 애플리케이션에 귀속된다. 애플리케이션 $i$의 cache hit은 $i$의 반복 prefix에 대한 prefill 연산과 지연을 줄이지만, 애플리케이션 $j$의 cache hit은 $i$에서 발생한 cache miss를 상쇄하지 못한다. 따라서 공유 cache의 aggregate hit rate가 높게 유지되더라도 특정 애플리케이션의 hit rate가 낮아지면, 해당 애플리케이션이 경험하는 TTFT와 serving cost는 증가할 수 있다 [4]. 이러한 특성은 공유 cache의 성능을 aggregate metric뿐 아니라 애플리케이션별 metric으로 평가해야 함을 시사한다.

### 1.2 Cross-Application Cache Interference under Global LRU

vLLM의 automatic prefix caching은 현재 어떤 request도 참조하지 않는 cached KVCacheBlock을 하나의 free queue에서 전역 LRU 순서로 관리한다 [5, 6]. 새로운 allocation에 사용할 uncached free block이 없으면 queue head의 cached block에서 기존 hash metadata를 제거하고, 해당 block을 새 request에 재할당한다. Prefix-cache hit으로 다시 참조된 block은 queue에서 제거되며, request가 종료된 뒤에는 최근 참조 순서에 따라 다시 queue에 배치된다.

이 방식은 모든 애플리케이션의 block을 접근 recency라는 하나의 기준으로 정렬한다. Request mix가 안정적이고 reuse interval이 짧을 때는 반복적으로 참조되는 hot block이 queue head에서 멀어지므로 효과적으로 보호된다. 반면 여러 애플리케이션이 서로 다른 도착률, token 생성량, reuse interval을 보이면, 각 애플리케이션이 유지하는 cache occupancy는 요청이 interleave되는 방식에 민감해진다. 최근 연구에서도 heterogeneous workload는 서로 다른 prefix reuse pattern을 보이며, 하나의 고정된 eviction heuristic이 모든 workload에서 일관되게 우수하지 않음을 확인했다 [7].

Figure 2는 이러한 간섭이 발생하는 전형적인 시나리오를 보여준다. Chat 애플리케이션의 request가 종료된 뒤 다음 turn이 도착하기까지 20초의 think time이 있다고 하자. 이 시간 동안 Agent 애플리케이션이 여러 step을 실행하며 신규 full block을 계속 생성하면, Agent의 block이 queue tail에 추가되는 동안 Chat prefix는 queue head에 가까워진다. Cache pressure가 충분히 커지면 Chat prefix는 다음 turn에서 재사용되기 전에 eviction되고, 이후 Chat request는 동일한 prefix를 다시 prefill해야 한다. 이 현상은 Agent의 prefix reuse가 높더라도 발생할 수 있다. Chat과 Agent가 모두 높은 reuse를 보이더라도 block 생성률과 reuse interval이 다르면, 한 애플리케이션의 재사용 가능한 block이 다른 애플리케이션의 최근 block에 의해 밀려날 수 있다.

![Figure 2. Global LRU에서 발생하는 cross-application KV-cache interference의 전형적인 시나리오.](figures/002_cross_application_cache_interference.png)

*Figure 2. Global LRU에서 발생하는 cross-application KV-cache interference. Chat의 20초 think time 동안 Agent가 생성한 신규 KV Cache block이 shared queue를 채우면서 재사용 가능한 Chat prefix가 LRU head로 밀려 eviction되고, 다음 Chat turn에서 cache miss와 prefix prefill recomputation이 발생한다.*

본 연구는 이러한 현상을 **cross-application cache interference**로 정의한다. 이를 완화하려면 애플리케이션 간 cache allocation을 조정하는 기준과 각 애플리케이션 내부에서 block의 recency를 판단하는 기준을 분리해야 한다. QuotaServe는 애플리케이션별 quota 상태로 victim application을 먼저 선택하고, 선택된 애플리케이션 내부에서는 기존 LRU 순서를 적용하는 계층적 victim selection을 사용한다.

### 1.3 QuotaServe Overview

QuotaServe의 목표는 각 애플리케이션이 단독 실행에서 얻는 prefix-cache 이익을 shared execution에서도 안정적으로 유지하는 것이다.

애플리케이션별 cache quota는 최근 workload 규모와 관측된 prefix reuse를 함께 반영해야 한다. QuotaServe는 serving engine이 request별로 관측하는 input, output, cached token 수에서 다음 두 runtime signal을 계산한다.

- `Input + Output` tokens: 애플리케이션의 최근 token demand
- `Cached / Input` 비율: prefix가 실제로 재사용된 정도

첫 번째 신호는 애플리케이션이 최근 처리한 token 규모를 나타내고, 두 번째 신호는 cache에 유지된 prefix가 실제 request에서 재사용되는 정도를 나타낸다. QuotaServe는 두 신호의 EWMA를 결합해 애플리케이션별 soft-quota 비율을 계산한다.

QuotaServe는 global LRU를 대체하지 않고, 그 앞단에 애플리케이션 단위의 victim selection을 추가한다. Soft quota는 cache occupancy의 hard limit으로 동작하지 않으므로, cache pressure가 없는 동안에는 애플리케이션이 quota를 초과해 유휴 capacity를 사용할 수 있다.

새로운 allocation으로 eviction이 필요해지면 quota 초과율이 가장 큰 애플리케이션부터 초과 점유분을 회수하고, 해당 애플리케이션의 local-LRU head에서 실제 victim block을 선택한다. 이러한 soft-quota 기반 회수 방식은 cache를 정적으로 분할하지 않으면서도 애플리케이션 내부의 recency 정보를 유지해 재사용 가능한 prefix를 보호한다.

본 연구의 기여는 다음과 같다.

1. 동일한 serving instance를 공유하는 애플리케이션 사이의 cache interference를 애플리케이션별 cache hit rate와 TTFT 저하로 정의하고, global LRU 환경에서 이를 정량화한다.
2. Request별 input, output, cached token을 EWMA로 추적해 애플리케이션별 borrowable soft quota를 계산하는 runtime controller를 제안한다.
3. 애플리케이션 단위 victim selection과 application-local LRU를 결합해, 기존 LRU의 recency 정보를 유지하면서 cross-application cache interference를 완화하는 계층적 eviction policy를 설계한다.

---

## 2. QuotaServe Design

### 2.1 Design Overview

QuotaServe는 기존 prefix-cache lookup과 block allocation 경로 위에 애플리케이션 인지형 cache allocation policy를 추가한다. 설계 목표는 세 가지다. 첫째, 유휴 cache capacity를 특정 애플리케이션에 고정적으로 예약하지 않는 work-conserving policy여야 한다. 둘째, cache pressure가 발생하면 애플리케이션별 수요와 prefix reuse를 반영해 보호할 block과 회수할 block을 구분해야 한다. 셋째, 기존 global LRU의 block recency와 fallback 동작을 유지하여 application-level 정보가 부족한 경우에도 기존 allocator와 동일하게 동작해야 한다.

이를 위해 QuotaServe는 **signal observer**, **quota controller**, **hierarchical eviction policy**의 세 제어 구성 요소와, 이들에 cache 상태를 제공하는 **KV Cache Manager**를 사용한다. Signal observer는 완료된 request에서 input, output, cached token 수와 마지막 활동 시각을 애플리케이션별로 집계한다. Quota controller는 고정 주기 $\Delta$마다 이 관측값의 EWMA를 갱신하고, active 애플리케이션 사이에서 token demand와 cache reuse를 정규화하여 soft-quota 비율 $p_i(t)$를 계산한다.

KV Cache Manager는 각 full block의 owner, `ref_cnt`, cached 상태와 application-local 및 global LRU 순서를 관리한다. 이 상태에서 애플리케이션 $i$가 보유한 evictable cached block 수 $x_i(t)$를 계산해 hierarchical eviction policy에 제공한다. 따라서 quota controller가 정책의 목표 비율 $p_i(t)$를 제공한다면, KV Cache Manager는 정책을 적용할 현재 점유 상태 $x_i(t)$를 제공한다.

세 제어 구성 요소는 서로 다른 시점에 동작한다. Signal observer는 request가 완료될 때 측정값을 갱신하고, quota controller는 $\Delta$초마다 최근 workload를 반영한 $p_i(t)$를 계산한다. Hierarchical eviction policy는 새로운 allocation에 사용할 uncached free block이 없을 때만 $p_i(t)$와 $x_i(t)$를 사용한다. 이때 전체 evictable block 수 $E(t)$로 목표량 $q_i(t)=p_i(t)E(t)$를 계산하고, inactive application, quota 초과율, global LRU fallback 순서로 victim application을 결정한다. 선택된 애플리케이션에서는 application-local LRU head를 eviction한 뒤 block allocation을 다시 시도한다.

Uncached free block이 있으면 allocator는 해당 block을 바로 사용하며 eviction policy를 실행하지 않는다. 따라서 cache에 여유가 있는 동안에는 애플리케이션이 계산된 quota보다 많은 block을 보유할 수 있다. Quota는 capacity를 미리 예약하는 hard partition이 아니라, cache pressure가 발생했을 때 회수 우선순위를 정하는 soft limit으로만 동작한다.

![Figure 3. QuotaServe architecture overview.](figures/003_quotaserve_architecture.png)

*Figure 3. QuotaServe의 제어 구조. Signal observer가 완료된 request의 token 정보를 수집하면 quota controller가 주기적으로 soft-quota 비율 $p_i(t)$를 갱신한다. KV Cache Manager는 block metadata와 애플리케이션별 evictable occupancy $x_i(t)$를 관리한다. Uncached free block이 소진되면 hierarchical eviction policy가 두 상태를 결합해 victim application과 application-local LRU block을 선택하고, eviction 후 allocation을 다시 시도한다.*

| 기호 | 의미 |
|---|---|
| $i$, $r$, $b$, $t$ | Application, request, KV-cache block, time |
| $\mathcal{B}$, $\mathcal{B}^{\mathrm{evict}}_i(t)$ | 전체 KV-cache block 집합과 application $i$의 evictable cached block 집합 |
| $I_r$, $O_r$, $C_r$ | Request $r$의 input, output, cached input token 수 |
| $\mathcal{R}_i(t)$ | 현재 monitoring interval에 완료된 application $i$의 request 집합 |
| $d_i(t)$, $c_i(t)$, $a_i(t)$ | Interval에서 측정한 token demand, cached-token, input-token rate |
| $D_i(t)$, $C_i(t)$, $P_i(t)$ | 세 token rate의 EWMA 값 |
| $\alpha$, $\epsilon$ | EWMA coefficient와 0 나눗셈을 방지하는 작은 상수 |
| $H_i(t)$ | Application $i$의 prefix-cache hit ratio |
| $\mathcal{A}(t)$, $l_i$ | Active application 집합과 application $i$의 마지막 활동 시각 |
| $B_i(t)$, $R_i(t)$, $p_i(t)$ | 정규화된 demand share, reuse share, soft-quota 비율 |
| $x_i(t)$, $E(t)$, $q_i(t)$ | 현재 occupancy, 전체 evictable block 수, 목표 occupancy |
| $h_i(t)$, $\tau(b)$ | Application-local LRU head와 block의 마지막 접근 시각 |
| $\mathcal{I}(t)$, $\mathcal{O}(t)$, $e_i(t)$ | Inactive 집합, over-quota 집합, 상대적 quota 초과율 |
| $\Delta$, $T_{1/2}$, $T_{\mathrm{active}}$, $\lambda$ | Monitoring interval, EWMA half-life, inactivity timeout, demand–reuse 가중치 |
| **기본 설정** | $\Delta=1\,\mathrm{s}$, $T_{1/2}=10\,\mathrm{s}$, $T_{\mathrm{active}}=30\,\mathrm{s}$, $\lambda=0.5$ |

*Table 1. QuotaServe에서 사용하는 주요 기호와 기본 설정.*

Figure 3의 구성 요소는 이후 절에서 구체화한다. §2.2는 KV Cache Manager가 `application_id`를 block ownership과 local-LRU 상태에 연결하고 $x_i(t)$를 집계하는 방법을 설명한다. §2.3과 §2.4는 signal observer의 request 관측값에서 quota controller가 $p_i(t)$와 $q_i(t)$를 계산하는 과정을 정의한다. §2.5는 hierarchical eviction policy가 cache pressure 시 inactive application, quota 초과율, global LRU fallback을 순서대로 적용하는 절차를 설명한다.

### 2.2 Application Identity and Block Ownership

QuotaServe는 request-level runtime signal과 KV-cache occupancy를 동일한 애플리케이션 단위로 집계하기 위해, 각 request에 안정적인 `application_id`를 부여한다. 이 식별자는 API gateway에서 serving engine까지 전달되며 request가 생성하는 KV-cache block의 ownership을 결정한다. Request $r$가 새로운 full KVCacheBlock $b$를 prefix cache에 등록하면 QuotaServe는 다음과 같이 block owner를 기록한다.

$$
\operatorname{owner}(b) = \operatorname{application\_id}(r)
$$

하나의 cached block이 여러 애플리케이션에 귀속되면 cache benefit과 occupancy를 특정 애플리케이션에 일관되게 계상하기 어렵다. QuotaServe는 이를 방지하기 위해 `application_id`로부터 애플리케이션별 `cache_salt`를 유도하고, 이를 prefix-cache key에 포함한다. 따라서 token prefix가 같더라도 서로 다른 애플리케이션의 request는 동일한 cached block을 공유하지 않는다. 이 격리는 각 cache hit과 cached block을 하나의 애플리케이션에 명확하게 귀속시키며, 이후 quota accounting의 기준을 제공한다.

Block ownership은 물리 block의 전체 수명 동안 고정되는 값이 아니라 현재 저장된 cached prefix에 귀속된다. 동일한 애플리케이션의 request가 block을 cache hit으로 다시 참조하면 owner는 유지되고 `ref_cnt`가 증가한다. 이때 block은 실행 중인 request가 사용하고 있으므로 eviction 대상에서 제외된다. Request가 block 참조를 해제하여 `ref_cnt=0`이 되면, 해당 block은 owner를 유지한 채 다시 evictable cached block으로 전환된다. 이후 block이 eviction되어 새로운 request에 재할당되면 기존 cache metadata와 owner를 제거하고, 새로운 full prefix가 cache에 등록되는 시점에 owner를 다시 설정한다.

전체 KV-cache block 집합을 $\mathcal{B}$라 할 때, 시각 $t$에서 애플리케이션 $i$에 속하는 evictable block 집합은 다음과 같이 정의한다.

$$
\mathcal{B}^{\mathrm{evict}}_i(t)
=
\left\{
b\in\mathcal{B}\;\middle|\;
\operatorname{owner}(b)=i,\,
\operatorname{full}(b),\,
\operatorname{cached}(b),\,
\operatorname{ref\_cnt}(b)=0
\right\}
$$

애플리케이션 $i$의 quota occupancy $x_i(t)$는 이 집합의 크기다.

$$
x_i(t)=\left|\mathcal{B}^{\mathrm{evict}}_i(t)\right|
$$

따라서 $x_i(t)$에는 현재 어떤 request도 참조하지 않는 full cached block만 포함된다. `ref_cnt>0`인 in-use block, 아직 full block이 되지 않은 partial block, 그리고 cached prefix를 보유하지 않은 uncached free block은 quota occupancy에서 제외된다. 이 정의는 QuotaServe가 실행 중인 request의 KV state를 회수하지 않고, 즉시 재활용할 수 있는 cached capacity만 조정하도록 보장한다.

QuotaServe는 각 $\mathcal{B}^{\mathrm{evict}}_i(t)$를 application-local LRU 순서로 관리한다. Block이 `ref_cnt=0`인 cached 상태가 되면 owner의 local-LRU에 진입하고, cache hit으로 다시 참조되거나 eviction되면 해당 queue에서 제거된다. 동시에 기존 global LRU 순서도 유지한다. Hierarchical eviction policy는 먼저 quota 상태를 이용해 victim application을 선택한 뒤 그 애플리케이션의 local-LRU head를 실제 victim block으로 사용한다. 유효한 quota 상태가 없거나 quota를 초과한 애플리케이션이 없는 경우에는 기존 global LRU를 fallback으로 사용한다.

### 2.3 Request-Based Runtime Signals

QuotaServe는 별도의 workload profiling 없이 serving engine이 request 완료 시 제공하는 token statistics를 이용해 애플리케이션별 cache demand와 prefix reuse를 추정한다. Request $r$의 input token 수, output token 수, cached input token 수를 각각 $I_r$, $O_r$, $C_r$로 표기한다. 여기서 $C_r$는 input prefix 중 KV Cache hit으로 prefill 연산을 생략한 token 수이므로 다음 관계를 만족한다.

$$
0 \le C_r \le I_r
$$

QuotaServe는 길이 $\Delta$의 고정된 monitoring interval마다 request statistics를 집계한다. 시각 $t$에 종료되는 interval을 $(t-\Delta,t]$로 정의하고, 이 구간에 완료된 애플리케이션 $i$의 request 집합을 $\mathcal{R}_i(t)$라 한다. 기본 monitoring interval은 $\Delta=1$초다.

먼저 애플리케이션의 최근 workload 규모를 나타내는 token demand rate를 계산한다.

$$
d_i(t)
=
\frac{1}{\Delta}
\sum_{r\in\mathcal{R}_i(t)}
\left(I_r+O_r\right)
$$

Request 수 대신 input과 output token 수의 합을 사용하는 이유는 request마다 prompt 및 generation 길이가 다르기 때문이다. 동일한 request rate를 가진 두 애플리케이션도 처리하는 token 수가 다르면 serving resource와 KV-cache 사용량이 달라질 수 있다. 따라서 $d_i(t)$는 request count보다 애플리케이션의 workload 규모를 더 직접적으로 나타낸다.

Prefix cache의 재사용 정도를 계산하기 위해 같은 interval에서 cached token rate와 input token rate를 각각 집계한다.

$$
c_i(t)
=
\frac{1}{\Delta}
\sum_{r\in\mathcal{R}_i(t)} C_r
$$

$$
a_i(t)
=
\frac{1}{\Delta}
\sum_{r\in\mathcal{R}_i(t)} I_r
$$

$c_i(t)$는 cache hit으로 재사용한 input token의 양을 나타내고, $a_i(t)$는 해당 reuse ratio의 분모가 되는 전체 input token의 양을 나타낸다.

단일 interval의 측정값은 request arrival과 길이 변화에 따라 크게 진동할 수 있다. QuotaServe는 이러한 단기 변동이 quota에 직접 반영되는 것을 방지하기 위해 세 token rate에 EWMA를 적용한다.

$$
D_i(t)
=
\alpha d_i(t)
+
(1-\alpha)D_i(t-\Delta)
$$

$$
C_i(t)
=
\alpha c_i(t)
+
(1-\alpha)C_i(t-\Delta)
$$

$$
P_i(t)
=
\alpha a_i(t)
+
(1-\alpha)P_i(t-\Delta)
$$

여기서 $D_i(t)$, $C_i(t)$, $P_i(t)$는 각각 EWMA가 적용된 token demand rate, cached-token rate, input-token rate를 나타낸다. EWMA coefficient $\alpha$는 monitoring interval과 half-life $T_{1/2}$로부터 다음과 같이 계산한다.

$$
\alpha
=
1-2^{-\Delta/T_{1/2}}
$$

기본 설정은 $T_{1/2}=10$초다. 이 정의는 monitoring interval을 변경하더라도 동일한 시간적 감쇠 특성을 유지한다. 특정 interval에 완료된 request가 없으면 해당 interval의 raw rate를 0으로 두어 기존 EWMA state가 점진적으로 감소하도록 한다.

애플리케이션 $i$의 prefix reuse signal은 EWMA cached-token rate와 EWMA input-token rate의 비율로 정의한다.

$$
H_i(t)
=
\frac{C_i(t)}
{P_i(t)+\epsilon}
$$

$\epsilon$은 관측된 input token이 없거나 매우 적은 초기 구간에서 0으로 나누는 것을 방지하는 작은 상수다. Request별 hit ratio를 단순 평균하지 않고 token rate를 먼저 집계한 뒤 비율을 계산하므로, 짧은 request 여러 개가 긴 request 하나보다 과도한 가중치를 갖는 것을 방지한다.

Signal observer는 각 request가 완료될 때 token statistics와 마지막 활동 시각을 갱신한다. Quota controller는 매 interval마다 이 값을 이용해 $D_i(t)$와 $H_i(t)$를 계산한다. 결과적으로 $D_i(t)$는 애플리케이션의 최근 workload 규모를, $H_i(t)$는 관측된 prefix reuse 성향을 나타내며, §2.4에서는 두 신호를 active 애플리케이션 사이에서 정규화하여 soft-quota 비율을 계산한다.

### 2.4 Demand- and Reuse-Aware Soft Quotas

QuotaServe는 최근 request가 관측된 애플리케이션에 대해서만 soft quota를 계산한다. 애플리케이션 $i$의 마지막 request 완료 시각을 $l_i$라 할 때, 시각 $t$의 active application 집합을 다음과 같이 정의한다.

$$
\mathcal{A}(t)
=
\left\{
i\mid t-l_i\le T_{\mathrm{active}}
\right\}
$$

기본 inactivity timeout은 $T_{\mathrm{active}}=30$초다. 이 조건은 과거에 높은 demand를 보였지만 더 이상 request를 보내지 않는 애플리케이션이 EWMA state만으로 quota를 계속 유지하는 것을 방지한다.

QuotaServe는 먼저 active application의 EWMA token demand rate를 정규화하여 demand share를 계산한다.

$$
B_i(t)
=
\frac{D_i(t)}
{\sum_{j\in\mathcal{A}(t)}D_j(t)},
\qquad i\in\mathcal{A}(t)
$$

$B_i(t)$는 active application이 처리하는 전체 token demand 중 애플리케이션 $i$가 차지하는 비율이다. 따라서 input과 output token rate가 높은 애플리케이션일수록 더 큰 기본 quota share를 얻는다.

다음으로 prefix reuse signal을 active application 사이에서 정규화한다.

$$
R_i(t)
=
\frac{H_i(t)}
{\sum_{j\in\mathcal{A}(t)}H_j(t)},
\qquad i\in\mathcal{A}(t)
$$

$R_i(t)$는 다른 active application과 비교했을 때 애플리케이션 $i$의 prefix reuse 성향이 얼마나 높은지를 나타낸다. 높은 $R_i(t)$를 가진 애플리케이션은 cached prefix를 다시 사용할 가능성이 높으므로, 해당 block을 유지했을 때 더 많은 prefill 연산을 줄일 수 있다.

QuotaServe는 demand share와 reuse share를 결합하여 최종 soft-quota 비율을 계산한다.

$$
p_i(t)
=
(1-\lambda)B_i(t)
+
\lambda R_i(t),
\qquad i\in\mathcal{A}(t)
$$

여기서 $\lambda\in[0,1]$는 두 신호의 상대적 중요도를 조절한다. $\lambda=0$이면 token demand만 반영하고, $\lambda=1$이면 prefix reuse만 반영하며, $0<\lambda<1$이면 두 신호를 함께 반영한다. 기본값은 $\lambda=0.5$이며, 이 설정에서는 최근 workload 규모와 prefix reuse 성향에 동일한 가중치를 부여한다. 두 입력이 각각 정규화되어 있으므로 유효한 demand와 reuse signal이 존재하면 다음 관계가 성립한다.

$$
\sum_{i\in\mathcal{A}(t)}p_i(t)=1
$$

모든 active application의 $H_i(t)$가 0이면 reuse share를 계산할 수 없다. 이는 아직 cache hit이 관측되지 않았거나 모든 request가 cache miss였음을 의미한다. 이 경우 QuotaServe는 demand share만 사용한다.

$$
p_i(t)=B_i(t)
$$

Active application의 demand 합도 0이면 유효한 quota를 계산할 수 없으므로 기존 global LRU policy로 fallback한다. Active 집합에 포함되지 않은 애플리케이션의 quota 비율은 0으로 설정한다.

$$
p_i(t)=0,
\qquad i\notin\mathcal{A}(t)
$$

비활성화된 애플리케이션의 cached block을 즉시 제거하지는 않는다. Cache capacity에 여유가 있으면 해당 block은 그대로 유지되며, 새로운 allocation으로 eviction이 필요해졌을 때 active application의 block보다 먼저 회수된다.

Quota 비율 $p_i(t)$는 eviction 시점의 cache 상태를 이용해 목표 block 수로 변환된다. 전체 evictable cached block 수는 다음과 같다.

$$
E(t)=\sum_j x_j(t)
$$

애플리케이션 $i$의 목표 occupancy는 다음과 같이 정의한다.

$$
q_i(t)=p_i(t)E(t)
$$

$q_i(t)$는 실제 cache partition이나 강제 상한이 아니라, eviction 우선순위를 판단하기 위한 실수 값이다. 따라서 정수 block 수로 반올림하지 않는다. 실제 occupancy $x_i(t)$는 cache pressure가 없는 동안 $q_i(t)$를 초과할 수 있다.

QuotaServe는 새로운 allocation을 위해 cached block을 회수해야 할 때만 $x_i(t)$와 $q_i(t)$를 비교한다. 이를 통해 사용되지 않는 quota 공간을 비워 두지 않으면서도, cache pressure가 발생하면 quota를 초과한 애플리케이션의 block부터 회수할 수 있다. 즉, soft quota는 cache capacity를 사전에 분할하는 reservation이 아니라 회수 순서를 결정하는 동적 기준이다.

### 2.5 Hierarchical Victim Selection

QuotaServe의 eviction policy는 uncached free block이 소진된 경우에만 실행된다. Policy는 application-level 상태로 victim application을 먼저 선택하고, 해당 애플리케이션의 local-LRU head를 실제 victim block으로 사용한다. 애플리케이션 $i$의 local-LRU head를 $h_i(t)$, block $b$의 마지막 접근 시각을 $\tau(b)$라고 표기한다.

Victim selection은 다음 세 단계의 우선순위를 따른다.

#### Inactive application reclamation

먼저 active set $\mathcal{A}(t)$에 포함되지 않으면서 evictable cached block을 보유한 애플리케이션을 찾는다.

$$
\mathcal{I}(t)
=
\left\{
i\mid i\notin\mathcal{A}(t),\;x_i(t)>0
\right\}
$$

$\mathcal{I}(t)$가 비어 있지 않으면, 각 inactive application의 local-LRU head 중 가장 오래전에 참조된 block을 가진 애플리케이션을 선택한다.

$$
i^*
=
\underset{i\in\mathcal{I}(t)}{\arg\min}
\;\tau\!\left(h_i(t)\right)
$$

Inactive application의 cached block은 즉시 삭제되지 않지만, cache pressure가 발생하면 active application의 block보다 먼저 회수된다.

#### Over-quota reclamation

회수할 inactive application이 없으면 active application의 현재 occupancy $x_i(t)$와 목표 occupancy $q_i(t)$를 비교한다. Over-quota application 집합은 다음과 같다.

$$
\mathcal{O}(t)
=
\left\{
i\in\mathcal{A}(t)
\mid
x_i(t)>q_i(t)
\right\}
$$

Quota 크기가 서로 다른 애플리케이션을 비교하기 위해 상대적 초과율을 사용한다.

$$
e_i(t)
=
\frac{x_i(t)-q_i(t)}
{\max\!\left(q_i(t),1\right)}
$$

$\mathcal{O}(t)$가 비어 있지 않으면 초과율이 가장 큰 애플리케이션을 victim으로 선택한다. 분모의 하한 1은 $q_i(t)=0$일 때의 0 나눗셈을 방지한다.

$$
i^*
=
\underset{i\in\mathcal{O}(t)}{\arg\max}
\;e_i(t)
$$

초과율이 같으면 local-LRU head가 더 오래된 애플리케이션을 선택한다. 실제 victim block은 선택된 애플리케이션의 local-LRU head다.

$$
b^*=h_{i^*}(t)
$$

#### Global-LRU fallback

Inactive 또는 over-quota application이 없으면 기존 global LRU의 head block을 선택한다.

$$
b^*
=
\underset{
b\in\bigcup_i\mathcal{B}^{\mathrm{evict}}_i(t)
}{\arg\min}
\;\tau(b)
$$

이 fallback은 quota 상태만으로 victim을 결정할 수 없는 경우에도 allocation이 진행되도록 보장한다. 따라서 $q_i(t)$는 최소 점유량을 보장하지 않는다.

KV Cache Manager는 선택된 block의 cache metadata와 ownership을 제거한 뒤 allocator에 반환하며, allocator는 allocation을 다시 시도한다. 여러 block이 필요하면 갱신된 occupancy를 기준으로 절차를 반복한다. 이 구조는 victim application 선택에는 quota를, application 내부의 block 선택에는 기존 LRU recency를 사용한다.

---

## 5. Related Work

- **Cache-aware routing:** prefix cache hit이 가능한 replica로 request를 보내 prefill을 줄이는 routing 기법이다 [8]. QuotaServe는 instance가 선택된 뒤 그 내부 cache의 애플리케이션별 격리를 다룬다.
- **Joint routing and cache eviction:** 제한된 KV Cache에서 routing과 eviction의 trade-off를 함께 모델링하는 접근이다 [9]. QuotaServe는 multi-instance routing을 변경하지 않는다.
- **Prefill/decode scheduling 및 disaggregation:** prefill과 decode를 분리하거나 각각에 맞게 scheduling하는 접근이다 [10, 11]. QuotaServe는 evictable prefix-cache block의 victim selection에만 개입한다.
- **Batching:** iteration-level scheduling과 continuous batching으로 request 처리 순서 및 batch 구성을 조절하는 접근이다 [12].
- **KV Cache offloading 및 hierarchy:** GPU KV Cache를 CPU memory 또는 분산 storage 계층으로 확장하는 접근이다 [13].
- **Model execution:** tensor parallelism, pipeline parallelism 등으로 model execution을 분산하는 접근이다 [14].

---

## References

[1] OpenRouter. *State of AI: An Empirical 100 Trillion Token Study with OpenRouter*, December 2025. Available: https://openrouter.ai/state-of-ai. Accessed: September 2, 2026.

[2] Z. Luo et al. *Agentix: An Efficient Serving Engine for LLM Agents as General Programs*. USENIX NSDI, 2026. Available: https://www.usenix.org/system/files/conference/nsdi26/nsdi26spring_luo_prepub.pdf.

[3] K. Zhu et al. *TraceLab: Characterizing Coding Agent Workloads for LLM Serving*. arXiv:2606.30560, 2026. Available: https://arxiv.org/abs/2606.30560.

[4] L. Zheng et al. *SGLang: Efficient Execution of Structured Language Model Programs*. NeurIPS, 2024. Available: https://papers.nips.cc/paper_files/paper/2024/file/724be4472168f31ba1c9ac630f15dec8-Paper-Conference.pdf.

[5] vLLM. *Automatic Prefix Caching*. Available: https://docs.vllm.ai/en/latest/design/prefix_caching/. Accessed: September 2, 2026.

[6] W. Kwon et al. *Efficient Memory Management for Large Language Model Serving with PagedAttention*. SOSP, 2023. Available: https://arxiv.org/abs/2309.06180.

[7] B. Ouyang, Y. Qiao, and J. Xing. *UniCache: Unifying Prefix Cache Eviction for Heterogeneous LLM Serving Workloads*. Proc. ACM Meas. Anal. Comput. Syst., 10(2), Article 54, 2026. Available: https://doi.org/10.1145/3805652.

[8] Preble. Available: https://arxiv.org/abs/2407.00023.

[9] KVRouting. Available: https://openreview.net/pdf?id=R7fv5NWfMm.

[10] Splitwise. Available: https://arxiv.org/abs/2311.18677.

[11] DistServe. Available: https://arxiv.org/abs/2401.09670.

[12] Orca. Available: https://www.usenix.org/conference/osdi22/presentation/yu.

[13] Mooncake. Available: https://arxiv.org/abs/2407.00079.

[14] Megatron-LM. Available: https://arxiv.org/abs/1909.08053.
