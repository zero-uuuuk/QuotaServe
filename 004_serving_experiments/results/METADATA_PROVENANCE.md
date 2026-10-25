# Historical metadata checksums

The original request records, metrics and server logs are unchanged. The recorded manifest checksums match commit `f777095`, and the recorded QuotaServe summary checksum matches `74df299`. Later, commit `bea54e6` renamed repository paths in those metadata files without refreshing their checksums. Before pooling the existing runs with the new policies, only the three metadata hashes below were refreshed. Every other saved artifact already matched its recorded hash.

| File | Previously recorded SHA-256 | Current SHA-256 |
| --- | --- | --- |
| `gpu_baselines/manifest.json` | `42cc2093f8f2e08a520a96e9529dfdc2b6382048d0d8bb0cd263b7fbdd42a292` | `a0be51cf86faec9a703424b6e1a41ccf24ace46cd947be1923a6eddb933ce6e9` |
| `gpu_quotaserve/manifest.json` | `320062e65cdff37a47b33573de77ffd0fa4d4d3f9ff57660603546eac77ba0d1` | `907cc1decc99d133f800c684b83597a77a3c68334ad0df67d305606453f31b4d` |
| `gpu_quotaserve/r0_quotaserve/summary.json` | `d649e9e22fe76954cb33cc6a5ae5cdcd3f748c8e33669d89a76b68d997d37779` | `e8b4cee46b7b4ffc3ea5bd313b00ab983a9137713f03a2553be7e0780ed65f10` |
