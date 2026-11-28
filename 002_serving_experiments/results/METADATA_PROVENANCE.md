# Historical metadata checksums

The original request records, metrics and server logs are unchanged. The recorded manifest checksums match commit `f777095`, and the recorded QuotaServe summary checksum matches `74df299`. Later, commit `bea54e6` renamed repository paths in those metadata files without refreshing their checksums. Before pooling the existing runs with the new policies, only the three metadata hashes below were refreshed. Every other artifact in those run directories already matched its recorded hash.

| File | Previously recorded SHA-256 | Refreshed SHA-256 |
| --- | --- | --- |
| `gpu_baselines/manifest.json` | `42cc2093f8f2e08a520a96e9529dfdc2b6382048d0d8bb0cd263b7fbdd42a292` | `a0be51cf86faec9a703424b6e1a41ccf24ace46cd947be1923a6eddb933ce6e9` |
| `gpu_quotaserve/manifest.json` | `320062e65cdff37a47b33573de77ffd0fa4d4d3f9ff57660603546eac77ba0d1` | `907cc1decc99d133f800c684b83597a77a3c68334ad0df67d305606453f31b4d` |
| `gpu_quotaserve/r0_quotaserve/summary.json` | `d649e9e22fe76954cb33cc6a5ae5cdcd3f748c8e33669d89a76b68d997d37779` | `e8b4cee46b7b4ffc3ea5bd313b00ab983a9137713f03a2553be7e0780ed65f10` |

## KSC result retention

The working tree retains the seven runs used in KSC Table 1 and Figure 2. In `gpu_extensions`, the manifest and checksum index now list only `unicache` and `quotaserve_no_retired`. The trace, run records, summaries and their individual checksums are unchanged.

The checksum for `gpu_setup/runtime.json` now reflects the repository name updated in `bea54e6`. The previous checksum matched the file in `f777095`.

Commit `f4c3bdd` contains the original four-policy manifest and checksums, the three retired-priority runs, and the old comparison exports under `004_serving_experiments/results/`. The original plots are under `docs/figures/` in that commit.
