#!/usr/bin/env bash
# Run the same case list against the two measured driver revisions.
set -eu
suite=${1:?expected shared, shadow or rgba16f}
case "$suite" in shared|shadow|rgba16f) ;; *) exit 2 ;; esac
out=${2:?expected results directory}
mkdir -p "$out"
out=$(realpath "$out")
cases=$(realpath "$(dirname "$0")/../cts/$suite-cases.txt")
cd "${CTS_BIN_DIR:?set CTS_BIN_DIR to the directory containing deqp-vk and its data}"
for arm in base-c5bf "pr-$suite"; do
    VK_DRIVER_FILES="$AURORA/build/bisect/$arm/icd.json" HK_SYSMEM=53687091200 \
        ./deqp-vk --deqp-caselist-file="$cases" --deqp-log-filename="$out/$suite-$arm.qpa" \
        --deqp-log-images=disable --deqp-log-shader-sources=disable --deqp-visibility=hidden \
        > "$out/$suite-$arm.log" 2>&1
    tail -n 6 "$out/$suite-$arm.log"
done
