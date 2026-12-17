# Octopath 72-Frame Sprite Sheet Benchmark

Tested on `003-1787672287986-frames64.png` (`384×832`, 6×13 grid, 64×64/cell, 72 frames) with character reference `B8_var_9.png` (`754×339`, 3-view pixel chibi). All metrics measured on raw 1× core-sampled outputs **before** foot-anchor micro-snap.

## Model & Template Matrix

| Exp | Model | Template | Sheet | IoU | Area | Mean Drift | Max Drift | Foot-Y Drift | Notes |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `exp1` | Lib Image 2.6 Pro | Pure outer outline | 6×6 B | 0.261 | 2.23× | 14.72 px | 24.47 px | 7.08 px | Inflates sprites ~2×, ignores outline bounds |
| `exp2` | Lib Image 2.6 Pro | Structural lineart | 6×6 B | 0.652 | 1.41× | 2.02 px | 6.05 px | 1.36 px | Better pose lock, still ~1.4× oversized |
| `exp5` | Lib Image 2.6 Pro | Grayscale shaded | 6×6 B | 0.683 | 1.39× | 1.85 px | 4.09 px | 0.94 px | Best Lib 2.6 result, crisp pixels |
| `exp11` | Lib Image 2.6 Pro | Color-block + red back + per-cell | 6×6 B | 0.455 | 1.66× | 7.06 px | 14.49 px | 5.03 px | Zero red leak, but scales sprites up |
| `exp3` | Seedream 5.5 | Structural lineart | 6×6 B | 0.391 | 1.75× | 8.00 px | 17.37 px | 6.33 px | Over-copies reference standing pose; legs freeze on front/back rows |
| `exp6` | General image V2.1 | Pure outer outline | 6×6 B | 0.860 | 1.13× | 0.52 px | 3.75 px | 0.06 px | 35/36 great, but Row 4 Col 6 flipped to back view due to missing internal cues |
| `exp4` | General image V2.1 | Structural lineart | 6×6 B | 0.833 | 1.14× | 0.72 px | 1.73 px | **0.00 px** | 36/36 correct facing, occasional asymmetric sash flip |
| `exp8` | General image V2.1 | Grayscale shaded | 6×6 B | **0.860** | **1.07×** | **0.54 px** | **1.22 px** | **0.00 px** | Tightest raw geometry; some back/side frames drop asymmetric sash |
| **`exp9`** | **General image V2.1** | **Color-block + red back + per-cell** | **6×6 B** | **0.834** | **1.14×** | **0.74 px** | **1.75 px** | **0.00 px** | Best asymmetric accessory consistency (6/6 back run & side run), zero red outline leak |
| **`exp10`** | **General image V2.1** | **Color-block + red back + per-cell** | **6×6 A** | **0.848** | **1.13×** | **0.67 px** | **1.21 px** | **0.00 px** | 36/36 diverse actions (knockback, guard, kneel, cheer, punch, back-idle, sit, shrug, wave, salute) nailed |
| `exp7` | General image V2.1 (4K) | Structural lineart (full 6×13) | 6×13 | — | — | — | — | — | `6:13` auto-snaps to `9:16` distortion; back rows suffer front/back confusion across 72 frames |

## Key Engineering Findings

1. **Always split `6×13` (72 frames) into two `6×6` (`1:1`) squares**: Packing Row 4 (3 frames) + Row 6 (3 frames) into one row yields `36 + 36 = 72` frames with exact `1:1` ratio (`384×384` -> `1536×1536` -> `2048×2048`), eliminating aspect-ratio stretching and attention decay.
2. **Why `General image V2.1` wins**: It obeys pixel-grid coordinates and silhouette scale with sub-pixel precision (`0.00 px` foot drift) while fully adopting the target character's design from the 3-view ref.
3. **Avoid bright orange for hands**: In `exp10`, bright orange hands combined with "攻击/挥击" caused a tiny floating fireball artifact in cell `(2,2)`. Changing hand color to **pink (`#FF77CC`)** plus explicitly forbidding extra VFX eliminates this root cause, while `keep_main_components()` in `postprocess_sheet.py` catches any stray detached blobs.
4. **Core-pixel median sampling beats bilinear resize**: Sampling the inner 50% core of each `5.33×5.33` generated pixel block after border white flood-fill recovers razor-sharp 1× binary-alpha pixel art with zero anti-aliasing halo.
