# QuotaServe poster presentation script (English, short version)

> [ ] lines are camera cues for the video and are not read aloud. Names are spelled for pronunciation (Jahng, Jeong); subtitles show the poster spelling. Narration-only text: `QuotaServe_script_EN.txt`.

---

## 1. Introduction / 소개

[제목과 저자 줄]

Hello. We are Yeonguk Jahng and Yujin Jeong from the School of Data Science at Hanyang University. Under the supervision of Professor Kyungyong Lee, we present QuotaServe.

## 2. Background

[Background 박스]

An LLM server keeps the results of earlier tokens in the KV cache in GPU memory. When a conversation returns, the server reuses this cache instead of recomputing it. This cuts computation and shortens TTFT.

[Figure 1]

The problem arises when two applications share one cache. Chat users take time to read and think before their next question, while agents that make many function calls send requests far more often. Under LRU, agent requests push out the cache of chat sessions that are briefly idle, which we call idle sessions. When those users return, their KV must be rebuilt from scratch. Our goal is to raise the chat cache hit rate and reduce overall TTFT.

## 3. Key idea / 요약

[Key idea 박스]

The key idea is to estimate session demand including idle sessions that will soon return. A quota is each application's share of the cache, sized to its demand. It is soft: an application can use more when there is room, and only when space runs short do applications over quota give way first.

## 4. Algorithm / 알고리즘

[Figure 2]

QuotaServe has three components, shown at the top right of the poster.

[Figure 2 — Demand tracker]

First, the demand tracker sums the blocks needed by each application's active and idle sessions, and records request intervals. An active session has a request in progress; an idle session is waiting to send its next one.

[Figure 2 — Quota allocator]

Second, the quota allocator sets each application's soft quota in proportion to this demand, scaled to fit the cache.

[Figure 2 — Eviction controller]

Third, when the cache is full, the eviction controller evicts blocks from applications over quota first, but keeps blocks still within their reuse window, computed from request intervals. We call this the reuse guard.

## 5. Results / 결과

[Evaluation 상단: 180 sessions · 1,800 requests]

We implemented QuotaServe in vLLM and replayed 180 sessions and 1,800 chat and agent requests.

[Table 1 — Chat 행]

Compared with LRU, the chat hit rate rose by 9.75 percentage points, to 26.5 percent.

[Table 1 — Overall 행]

Overall mean TTFT fell by 5.25 percent, while the agent hit rate held steady.

[Table 1 + Related Work — UniCache]

In contrast, UniCache, which ranks cache entries by request interval and reuse, dropped the chat hit rate to 5.3 percent.

## 6. Ablation

[Figure 3]

In the ablation study, removing idle demand cut the chat hit rate by 9.72 points, and removing the reuse guard cut the agent hit rate by 16 points.

## 7. Conclusion / 결론

[Conclusion 박스]

These results show that demand-based quotas can raise the chat hit rate and reduce TTFT when applications with different request intervals share a cache.

[QR 코드]

Scan the QR code on the poster to try our demo. Thank you for listening.
