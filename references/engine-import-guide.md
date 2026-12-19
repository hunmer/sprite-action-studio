# 游戏引擎导入速查表（Godot 4 · Unity · Phaser 3 · RPG Maker）

本工坊导出的 1× 精灵表及 `scripts/assemble_sheet.py` 拼合表均遵循**等大网格**、**最近邻像素（Pixel）或平滑矢量（HD）**及**统一 `footY` 脚底基线**，可直接用于 Y-Sort 遮挡排序。

---

## 1. 内置骨架脚底锚点（`footY`）与推荐帧率

| 骨架 ID | 渲染风格 | 单元格 (`cell`) | `footY` (距顶 px) | 脚底锚点 `(x, y)` | 归一化锚点 `(u, v)` |
|---|---|---|---|---|---|
| `64px_3h` / `64px_6h_f` / `64px_chibi_*` | Pixel | `64×64` | `62` | `(32, 62)` | `(0.5, 0.96875)` |
| `64px_quad_*`（四足参数化骨架） | Pixel | `64×64` | `51` | `(32, 51)` | `(0.5, 0.79688)` |
| `256px_hd_chibi` / `256px_hd_chibi_f` / `256px_hd_7h_f` | HD 2D | `256×256` | `246` | `(128, 246)` | `(0.5, 0.96094)` |

### 推荐播放帧率（FPS）

| 动作类型 | 常见帧数 | 推荐 FPS | 循环 |
|---|---|---|---|
| 待机 (`idle`) | `4–6` | `5–7 FPS` | 是 |
| 步行 (`walk`) | `6–8` | `8–10 FPS` | 是 |
| 奔跑 (`run`) | `6–8` | `11–13 FPS` | 是 |
| 四足步行 (`quad_iso8 walk`) | `8` | `8.7 FPS` (`115ms/f`) | 是 |
| 武器连招 / 攻击 (`attack`) | `4–16` | `12–15 FPS` | 否 |
| 受击 / 倒地 (`hurt` / `downed`) | `3–6` | `8–10 FPS` | 否 |

### `assemble_sheet.py` 视角行序规范（与 `.meta.json` 一致）

- **`topdown4`**（4 行）：`0=S(下), 1=E(右), 2=N(上), 3=W(左，由 E 自动镜像)`
- **`iso8` / `quad_iso8`**（8 行）：`0=S, 1=SE, 2=E, 3=NE, 4=N, 5=NW(←NE), 6=W(←E), 7=SW(←SE)`
- **`side2`**（2 行）：`0=R(右), 1=L(左，由 R 自动镜像)`
- **`action2` / `action4`**：`SE / SW(←SE)` 与 `SE / SW / NE / NW(←NE)`

---

## 2. Godot 4 导入步骤

1. Pixel 骨架：Project Settings → Rendering → Textures → Default Texture Filter 设为 **`Nearest`**（HD 256px 骨架保留 `Linear`）。
2. 在 `CharacterBody2D` 下添加 `Sprite2D`（父级开启 `Y Sort Enabled = true`）：
   - **Texture**：拖入精灵表 PNG
   - **Hframes / Vframes**：填入 `.meta.json` 中的 `cols` / `rows`
   - **Offset → Centered**：开启，**Offset Y**：`-(footY - cellH / 2)`
     - `64px` 人形 (`footY=62`)：`-30`
     - `64px` 四足 (`footY=51`)：`-19`
     - `256px` HD (`footY=246`)：`-118`

---

## 3. Unity (2D URP / Built-In)

1. 选中精灵表资源：
   - **Texture Type**：`Sprite (2D and UI)`
   - **Sprite Mode**：`Multiple`
   - **Filter Mode**：Pixel 选 **`Point (no filter)`**，HD 选 `Bilinear`
   - **Compression**：Pixel 选 **`None`**（防色带）
2. 打开 **Sprite Editor → Slice → Grid By Cell Size**，**Pivot = Custom**：
   - Unity 的 Y 轴自下而上，故归一化 `Pivot Y = (cellH - footY) / cellH`：
     - `64px` 人形 (`footY=62`)：`X = 0.5, Y = 0.03125`
     - `64px` 四足 (`footY=51`)：`X = 0.5, Y = 0.203125`
     - `256px` HD (`footY=246`)：`X = 0.5, Y = 0.0390625`

---

## 4. Phaser 3 / HTML5 Canvas

```js
// Pixel 骨架在 Phaser.Game 配置中开启 pixelArt: true
this.load.spritesheet('char_walk', 'out/char_walk_topdown4.png', {
  frameWidth: 64,
  frameHeight: 64,
});

// 脚底锚点（64px 人形 footY=62 -> 62/64 = 0.96875）
sprite.setOrigin(0.5, 62 / 64);
```

---

## 5. RPG Maker MZ / MV

- 原生 `$char.png` 为 `3 列 × 4 行`（顺序：`Down, Left, Right, Up`）。
- 使用 `topdown4` 导出的精灵表时，可配合 8 帧插件（如 VisuStella / Galv）直接加载，或抽取关键帧 `[F1, F3, F5]` 并按行序 `[0, 3, 1, 2]` 重排。
