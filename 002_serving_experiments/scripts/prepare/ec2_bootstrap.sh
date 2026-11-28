#!/bin/bash
set -euo pipefail
exec > >(tee /var/log/quotaserve-bootstrap.log) 2>&1

: "${ENGINE_REF:=research/QuotaServe}"
: "${RESEARCH_REF:=research/QuotaServe}"

# A stopped instance preserves results if the client disconnects.
shutdown -h +180
export DEBIAN_FRONTEND=noninteractive
apt-get update
apt-get install -y git build-essential curl
nvidia-smi
touch /home/ubuntu/quotaserve-upload-ready
while [ ! -f /home/ubuntu/quotaserve-research.bundle ] || \
      [ ! -f /home/ubuntu/quotaserve-vllm.bundle ]; do
    sleep 5
done

runuser -u ubuntu -- env ENGINE_REF="$ENGINE_REF" RESEARCH_REF="$RESEARCH_REF" bash <<'SETUP'
set -euo pipefail
cd /home/ubuntu
curl -LsSf https://astral.sh/uv/install.sh | sh
export PATH="/home/ubuntu/.local/bin:$PATH"
git clone --branch research/QuotaServe /home/ubuntu/quotaserve-research.bundle QuotaServe
git clone --branch research/QuotaServe /home/ubuntu/quotaserve-vllm.bundle vllm
git -C QuotaServe checkout "$RESEARCH_REF"
git -C vllm checkout "$ENGINE_REF"
cd vllm
uv venv --python 3.12.3
uv pip install --python .venv/bin/python 'PyYAML>=6.0'
wheel_settings="$(.venv/bin/python - ../QuotaServe/002_serving_experiments/configs/a10g_vllm.yaml <<'PY'
from pathlib import Path
import sys

import yaml

runtime = yaml.safe_load(Path(sys.argv[1]).read_text())["runtime"]
Path("/home/ubuntu/runtime-constraints.txt").write_text(
    "".join(f"{name}=={version}\n" for name, version in runtime["packages"].items())
)
print(runtime["precompiled_upstream_revision"], runtime["precompiled_wheel_variant"])
PY
)"
read -r VLLM_PRECOMPILED_WHEEL_COMMIT VLLM_PRECOMPILED_WHEEL_VARIANT <<< "$wheel_settings"
export VLLM_USE_PRECOMPILED=1
export VLLM_PRECOMPILED_WHEEL_COMMIT VLLM_PRECOMPILED_WHEEL_VARIANT
uv pip install --python .venv/bin/python -e . \
    --constraint /home/ubuntu/runtime-constraints.txt
uv pip install --python .venv/bin/python pytest tblib matplotlib 'datasets==4.8.5' \
    --constraint /home/ubuntu/runtime-constraints.txt
mkdir -p /home/ubuntu/unicache-reference
for source in core/evictor.py simulator/output_simulator.py; do
    curl -Lf "https://raw.githubusercontent.com/xsyslab/UniCache/bc51340e3d8a623ecdfc6372ed8b64ec978f1b15/vllm/$source" \
        -o "/home/ubuntu/unicache-reference/$(basename "$source")"
done
policy_tests=(
    tests/v1/core/test_quota_serve.py
    tests/v1/core/test_ranked_eviction.py
    tests/v1/core/test_unicache.py
)
if [ -f tests/v1/core/test_request_observation.py ]; then
    policy_tests+=(tests/v1/core/test_request_observation.py)
fi
UNICACHE_REFERENCE_DIR=/home/ubuntu/unicache-reference .venv/bin/python -m pytest \
    "${policy_tests[@]}" -q
touch /home/ubuntu/quotaserve-setup-ready
SETUP
