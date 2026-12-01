#!/usr/bin/env bash
# Repeat the four measured driver pairs. Round one warms both driver caches.
set -eu
out=${1:?expected results directory}
mkdir -p "$out"
out=$(realpath "$out")
cd "${DS4:?set DS4 to the DS4 checkout containing ds4-bench and gguf}"
for round in 1 2 3 4; do
    arms=(base-c5bf pr-shared)
    if ((round % 2 == 0)); then arms=(pr-shared base-c5bf); fi
    for arm in "${arms[@]}"; do
        run="$out/r$round-$arm"
        mkdir "$run"
        VK_DRIVER_FILES="$AURORA/build/bisect/$arm/icd.json" HK_SYSMEM=53687091200 \
            ./ds4-bench --backend vulkan -m gguf/Qwen3.8-Flash-Next-Q2.gguf \
            --prompt-file speed-bench/promessi_sposi.txt --ctx-start 2048 --ctx-max 2048 \
            --ctx-alloc 2177 --prefill-chunk 1024 --gen-tokens 128 --teacher-forced-decode \
            --power 100 --dump-frontier-logits-dir "$run" --csv "$run/timings.csv" > "$run/run.log" 2>&1
        tail -n 1 "$run/timings.csv"
        sleep 20
    done
done
