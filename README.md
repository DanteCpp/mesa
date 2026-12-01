# AGX2 measurements on M1 Max, 1 December 2026

Each patch was measured separately against the same Borealis build on a 32-core M1 Max MacBook Pro (J316c, 64 GiB). The kernel was `7.3.0-2-1-ARCH`. All four drivers used the same [Meson release options](tools/mesa-options.ini).

| Driver | Mesa revision | Vulkan library SHA-256 |
| --- | --- | --- |
| Baseline | `c5bf0a743d3` | `92881c425f11cc68665cb4272b499ab77b16e3cb1a2d80a24a72db1a5a44a1ea` |
| Shadow scheduling | `1228294c12a` | `a0d189b6aeef772ded00a788e64217c11528f414ef9af22fb81759d52d86f5ba` |
| RGBA16F resolve | `cb1ef6ed613` | `e5573473aa98875bb33677774323f54ba99a55fa7696470febce02834c0bc1b8` |
| Shared-memory offsets | `19c3abf8d9f` | `1ca407fd851277d70b2478d7f75f603fd11a76d8cd27dae63fb309470b216ea3` |

## Benchmark records

- Shadow maps at queue depth 2 took 7.6–15.3% less time per submit. All image checksums matched the baseline. [Six pairs and controls](gpubench/shadow-summary.txt) · [Raw JSONL](gpubench/shadow.jsonl.gz)
- Four-sample RGBA16F post-processing took 27.5% less time per submit at 1440p and 9.5% less at 1080p. The 4× image checksums differ between resolve paths. Both paths produced stable checksums, and the control images matched. [Six pairs and controls](gpubench/rgba16f-summary.txt) · [Raw JSONL](gpubench/rgba16f.jsonl.gz)
- At queue depth 4, Gaussian convolution took 7.1% less time per submit and produced the same checksum. Qwen prompt processing averaged 336.75 and 377.04 tokens/s over three warm pairs. Generation averaged 34.07 and 34.09 tokens/s, with identical saved frontier logits. [Six convolution pairs and controls](gpubench/shared-summary.txt) · [Raw JSONL](gpubench/shared.jsonl.gz) · [Qwen timings](qwen-shared/results.csv) · [Logit comparisons](qwen-shared/logits-compare.txt)

Vulkan CTS 1.4.6.2 recorded the same outcome for each case on both builds. Shared memory had 3,154 passes and 974 unsupported cases. Shadow sampling had 2,105 passes and 4,150 unsupported. RGBA16F had 134 passes and 66 unsupported. The kernel journal recorded zero GPU errors during the evidence runs. [Case lists, totals and raw QPA logs](cts)

## Reproduction

Set `AURORA` to an absolute workspace path. Put an ICD manifest pointing to each built driver at `$AURORA/build/bisect/{base-c5bf,pr-shadow,pr-rgba16f,pr-shared}/icd.json`. Run the following from the root of this evidence snapshot, with Mesa at `$AURORA/mesa` and the [gpubench checkout](https://github.com/aurora-silicon/gpubench/tree/ae90a40f11b9ce22542fe55dabdb60033859fd13) at `$AURORA/gpubench`.

```bash
mkdir -p rerun
cc -O2 -fPIC -shared tools/submit-counter.c -I"$AURORA/mesa/include/drm-uapi" \
  $(pkg-config --cflags libdrm) -o rerun/submit-counter.so -ldl $(pkg-config --libs libdrm)
for suite in shadow rgba16f shared; do
  python3 -I tools/ab.py --bench "$AURORA/gpubench/build/bin/gpubench-vk" \
    --counter rerun/submit-counter.so --arms "gpubench/arms-$suite.json" \
    --cases "gpubench/cases-$suite.json" --pairs 6 --scratch rerun/scratch \
    --output "rerun/$suite.jsonl.gz"
done
```

Each process ran a 300 ms warm-up, five 250 ms measurement windows and three GPU-timed runs. Driver order alternated between pairs. The summaries compare medians of the six process medians. The measured gpubench binary had SHA-256 `baca83ca3c17bfd8707c26f2e6ab95e6f889e2ccb0d9151c9fb9a45cac9c3239`.

For CTS, set `CTS_BIN_DIR` to the directory containing the matching deqp-vk binary and data. For Qwen, set `DS4` to the checkout containing the benchmark, model and prompt. The benchmark build was `099bf8b943bf`, two local commits past the [public DS4 revision](https://github.com/DanteCpp/ds4/tree/744f474f36f7dc40b8c5ccafef8523557d0d1c88). Its SHA-256 was `a450c6ac9f9792a64387860d5221e40b175f0a62627951d3d1ac0b9b2ff0616e`. Both drivers used the same binary and a GPU memory limit of 90% to fit the 41.72 GiB resident weights.

```bash
for suite in shadow rgba16f shared; do
  bash tools/run-cts.sh "$suite" rerun/cts
done
bash tools/run-qwen.sh rerun/qwen
```
