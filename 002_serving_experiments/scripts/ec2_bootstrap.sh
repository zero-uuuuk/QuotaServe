#!/bin/bash
# Based on docs/AWS_USER_GUIDE.md at e2fbcb0425ca2ba432b87b819d9e0b6594932cba.
set -euo pipefail
exec > >(tee /var/log/quotaserve-bootstrap.log) 2>&1

: "${ENGINE_REF:=experiment/unicache-ablation}"
: "${RESEARCH_REF:=experiment/unicache-ablation}"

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
git clone --branch experiment/unicache-ablation /home/ubuntu/quotaserve-research.bundle QuotaServe
git clone --branch experiment/unicache-ablation /home/ubuntu/quotaserve-vllm.bundle vllm
git -C QuotaServe checkout "$RESEARCH_REF"
git -C vllm checkout "$ENGINE_REF"
cd vllm
uv venv --python 3.12.3
printf 'transformers==4.57.6\ntorch==2.11.0\n' > /home/ubuntu/runtime-constraints.txt
export VLLM_USE_PRECOMPILED=1
export VLLM_PRECOMPILED_WHEEL_COMMIT=4d51588e2381018348f1022dfa3a7698899805b7
export VLLM_PRECOMPILED_WHEEL_VARIANT=cu130
uv pip install --python .venv/bin/python -e . \
    --constraint /home/ubuntu/runtime-constraints.txt
uv pip install --python .venv/bin/python pytest tblib matplotlib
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
research_runners=(/home/ubuntu/QuotaServe/0[0-9][0-9]_serving_experiments/runner.py)
test "${#research_runners[@]}" -eq 1
.venv/bin/python "${research_runners[0]}" test
touch /home/ubuntu/quotaserve-setup-ready
SETUP
