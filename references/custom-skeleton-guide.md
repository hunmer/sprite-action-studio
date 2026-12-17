# 上传与接入自定义骨架指南（`sprite-action-studio`）

> 本指南说明如何把自己的角色素体 / 人偶三视图 / 像素模板接入 `sprite-action-studio` 作为独立骨架，自动沿用 6 色语义色块规范、隔离存储动作库，并通过 `--skeleton <id>` 在打包、生成新动作、跨骨架迁移与 HTML 预览中直接调用。

---

## 一、快速上手：一键命令行 / 一句话指令

### 方式 1：全自动一键接入命令（`init-skeleton`）

已内置 `sprite_to_mannequin.py init-skeleton`，自动识别 3 类上传素材（`3view` / `aseprite` / `single`），串行/并行完成「三视图锚点 → 基础动作生成 → Slot-0 光学尺校准与去重 → `check_sequence_order.py` 门禁 → 注册 `presets/<id>.json` + `resources/<id>/` → 重建 `preview.html`」：

```powershell
# 像素风（默认 64×64，自动识别 3D/2D 三视图、分层 .aseprite 目录、单张正面像素模板）
python .agents/skills/sprite-action-studio/scripts/sprite_to_mannequin.py init-skeleton `
  --skeleton 64px_my_hero `
  --src "C:\path\to\ref_or_aseprite_dir" `
  --label "64px 我的自定义素体"

# 高保真非像素 2D 线稿风（默认 256×256、抗锯齿白底去边、平滑 LANCZOS 缩放、0 色板量化）
python .agents/skills/sprite-action-studio/scripts/sprite_to_mannequin.py init-skeleton `
  --skeleton 256px_hd_my_doll `
  --src "C:\path\to\hd_illustration.png" `
  --render-style hd `
  --label "256px 高保真2D自定义素体"

# 常用调试开关：
#   --render-style pixel|hd  渲染管线：pixel（默认 64px 像素风）或 hd（默认 256px 非像素光滑 2D 线稿）
#   --cell-size <px>         自定义格宽/格高（0 = pixel 默认 64 / hd 默认 256）
#   --dry-run                仅检测模式、生成锚点板并打印计划（0 API 消耗）
#   --no-install             只输出到暂存目录 gen/mannequin/init_<id>，暂不写入 presets/resources
#   --repostprocess          复用已下载的 *_raw.png 重新做 Slot-0 光学尺校准与提取（0 API）
#   --skip-combat            跳过攻击/受击/倒地生成（适合纯离线转换 .aseprite 目录）
#   --mode 3view|aseprite|single  手动指定模式（默认 auto）
```

### 方式 2：直接发给 AI 的一句话模板

把你的骨架参考图或素材目录路径直接发给 AI：

```text
请用 sprite-action-studio 的 init-skeleton，把 <参考图或目录路径> 接入为新骨架 <skeleton_id>（例如 64px_tall_m），沿用 6 色语义色块与背面红边规范，生成基础动作并入库更新 preview.html。
```

---

## 二、准备素材：3 种推荐上传形式

上传给流程的素材越清晰，成品比例还原度越高：

| 上传类型 | 适用素材 | 推荐转换路线 | 已有参考实例 |
| :--- | :--- | :--- | :--- |
| **A. 三视图原画 / 3D 灰模** | 正面 + 侧面 + 背面立绘或 3D 素体图（`.png/.jpg/.jfif`） | 用 `General Image 3`（`16:9` 2K）将三视图转为语义像素三视图 → 检测原生像素步长无损采样 → 补齐待机与动态动作 | `64px_chibi_f`（54px 高） |
| **B. 已有像素动作包 / `.aseprite`** | 含分层（`Head`/`Arm`/`Body`）或单色像素精灵表 | 直接按图层或区域脚本无损重着色为 6 色语义色块（0 AI 漂移）→ 统一对齐 `footY=62` → 仅用 `General Image 3` 补齐缺失的战斗动作（攻击/受击/倒地） | `64px_chibi_2h`（42px 高，18 组） |
| **C. 单张正面像素模板** | 只有正面（或静态）像素小人图 | 正面直接按像素重着色 + 同轮廓去眼生成背面红边 → 放入三视图左右槽，让 `General Image 3` 仅补全中间 90° 侧面 → 生成基础动作 | `64px_chibi_mini`（25px 高） |
| **D. 高保真非像素 2D 插画/人偶** | 矢量/手绘线稿立绘、棉花娃娃、Q版非像素模板（`.png/.jpg`） | 传 `--render-style hd`（默认 `256×256`、`footY=246`）：保留流畅抗锯齿细线稿与纯平语义色块，不量化像素，采用白底抗锯齿去边 + `LANCZOS` 缩放 + Live2D 式平滑待机呼吸 | `256px_hd_chibi`（204px 高） |

> **素材要求**：无衣服/武器遮挡最佳；若原图带完整服饰、长发、道具或兽耳/尾巴等非人特征，优先按 [skeleton-extraction-guide.md](skeleton-extraction-guide.md) 的「四栏水平三线比例尺标法」先提取并验收三视图骨架，再进入后续动作生成。

---

## 三、骨架规范与目录隔离标准

### 1. 命名与目录结构

所有骨架独立存放，互不覆盖：

```text
.agents/skills/sprite-action-studio/
├── presets/
│   ├── 64px_3h.json              # 默认骨架（八方旅人 3 头身）
│   └── <skeleton_id>.json        # 你的新骨架预设清单（如 64px_my_hero.json）
└── resources/
    ├── source/
    │   └── <skeleton_id>_ref.*   # 原始上传参考图归档
    └── <skeleton_id>/
        ├── 3view/                # 规范三视图（1x 192×64、8x 白底参考图）
        ├── strips/               # 按动作分类存放的 1×N 透明 RGBA 序列条
        │   ├── idle/             # idle-0.png / idle-90.png / idle-180.png (/ idle-45 / idle-135)
        │   ├── walk/             # walk-0.png / walk-90.png / walk-180.png
        │   ├── run/              # run-90.png（可选 0/45/135/180）
        │   ├── attack/           # attack-90.png
        │   ├── hurt/             # hurt-90.png
        │   └── downed/           # downed-90.png
        ├── <skeleton_id>_mannequin_sheet.png
        ├── <skeleton_id>_mannequin_qa_light.png
        └── <skeleton_id>_mannequin_qa_dark.png
```

- **骨架 ID 命名**：推荐 `<格宽>px_<体型特征>`（小写字母、数字、下划线），例如 `64px_chibi_f`、`64px_chibi_2h`、`64px_chibi_mini`、`64px_tall_m`。
- **单格与基线规范**：
  - 像素风（`pixel`）：统一 `64×64` 透明 RGBA 单格，接地帧脚底落在 **`footY = 62`**，人物水平居中于 `cx ≈ 31–32`。
  - 高保真非像素 2D（`hd`）：默认 `256×256` 透明 RGBA 单格（支持 `--cell-size`），接地帧脚底落在 **`footY = 246`**（`cell_size - 10`），预设 JSON 需声明 `"render_style": "hd"` 与 `"foot_y": 246`，`pack` 与 `preview.html` 会自动切换平滑高保真渲染（不放大 4× 锯齿）。
- **朝向角度约定**：`0` = 正面、`45` = 斜右下（朝右前）、`90` = 纯侧面（默认**朝左**）、`135` = 斜右上（背面红边）、`180` = 纯背面（红边）。

### 2. 语义体块颜色标准（全骨架统一）

| 部位 | 精确色值 | 说明 |
| :--- | :--- | :--- |
| 头顶 / 后脑勺 / 耳朵 | `#66B8FF` 天蓝 | 背面（135°/180°）整颗头全为天蓝，严禁画脸和眼 |
| 脸部（仅 0°/45°/90°） | `#FFE680` 亮黄 | 内含清晰 `#000000` 纯黑像素眼位以标识视线方向 |
| 上躯干与双臂 | `#70D888` 薄荷绿 | 纯平填色、无衣物褶皱、中性 SFW |
| 双手 / 手腕 | `#FF77CC` 粉红 | 区分手臂与手部末端 |
| 骨盆与双腿 | `#C288FF` 薰衣草紫 | 双腿清晰分离 |
| 双脚 / 脚踝 | `#3D62D6` 钴蓝 | 底部接地标识 |
| 正/侧面描边 | `#000000` 外边 / `#414141` 内线 | 1px 闭合硬边轮廓，严禁出现红边 |
| 背面描边（135°/180°） | `#E60000` 外边 / `#962323` 内线 | 1px 闭合硬边轮廓，严禁出现黑边 |

---

## 四、标准接入 5 步流程

### 第 1 步：制作并验收三视图锚点（0° / 90°左 / 180°红边）

1. 将原始参考图归档至 `resources/source/<skeleton_id>_ref.<ext>`。
2. 生成 `192×64`（3 格 × `64×64`）的 1× 透明 RGBA 三视图 `resources/<skeleton_id>/3view/<skeleton_id>_3view_1x.png`：
   - 格 0 = 正面 0°（黑边）
   - 格 1 = 朝左侧面 90°（黑边）
   - 格 2 = 纯背面 180°（亮红边、无脸）
3. 验收三视图必须满足：**三视角完全等高**、**全部落在 `footY=62`**、**6 色纯平无杂色**、**腋下与双腿间完全透明（Alpha=0）**。

### 第 2 步：准备首批基础动作（推荐 10 组）

首批最小实用动作包（10 组）：
- **待机 3 组**（`stand_front` / `idle_left` / `stand_back`，4 帧 `6fps`）：基于三视图锚点锁定下肢 `footY=62`，上身做 `0 → +1px（吸气）→ 0（眨眼/微摆）→ -1px（呼气）` 程序化呼吸循环，0 漂移无拉伸。
- **移动 4 组**（`walk_down` / `walk_left` / `walk_up` / `run_left`，4–6 帧 `8–10fps`）：使用 `General Image 3`（`3×3` `1:1` 2K，`r1c1` 放锚点尺标，`r1c2..r3c1` 画 6 帧循环，`r3c2..r3c3` 纯白留空），或直接复用 `.aseprite` 分层转换。
- **战斗 3 组**（`attack_left` / `hurt` / `downed`，5–6 帧 `10fps`）：使用 `General Image 3`（`3×2` `3:2` 2K；攻击/受击首尾 `r1c1`+`r2c3` 双锚点闭环；倒地仅 `r1c1` 单锚点，明确物理方向「面向左受击 → 向右仰倒，头恒在右、脚恒在左」）。

> 提示词写法与格位规范详见 [general-image-3-action-prompt-guide.md](general-image-3-action-prompt-guide.md)。

### 第 3 步：运行序列帧质检门禁（入库前必跑）

每条动作入库前必须通过 `scripts/check_sequence_order.py`（退出码 `0 = PASS`）：

```powershell
# 待机（正/侧/背）
python .agents/skills/sprite-action-studio/scripts/check_sequence_order.py resources/<skeleton_id>/strips/idle/idle-0.png   --max-height-delta 2 --max-foot-drift 0
python .agents/skills/sprite-action-studio/scripts/check_sequence_order.py resources/<skeleton_id>/strips/idle/idle-90.png  --max-height-delta 2 --max-foot-drift 0
python .agents/skills/sprite-action-studio/scripts/check_sequence_order.py resources/<skeleton_id>/strips/idle/idle-180.png --back --max-height-delta 2 --max-foot-drift 0

# 步行 / 奔跑（背面加 --back）
python .agents/skills/sprite-action-studio/scripts/check_sequence_order.py resources/<skeleton_id>/strips/walk/walk-0.png   --max-height-delta 4 --max-foot-drift 2
python .agents/skills/sprite-action-studio/scripts/check_sequence_order.py resources/<skeleton_id>/strips/walk/walk-90.png  --max-height-delta 4 --max-foot-drift 2
python .agents/skills/sprite-action-studio/scripts/check_sequence_order.py resources/<skeleton_id>/strips/walk/walk-180.png --back --max-height-delta 4 --max-foot-drift 2
python .agents/skills/sprite-action-studio/scripts/check_sequence_order.py resources/<skeleton_id>/strips/run/run-90.png    --max-height-delta 6 --max-foot-drift 4

# 攻击 / 受击 / 倒地（非循环加 --no-loop；倒地加 --mode no-flip 防头脚翻转）
python .agents/skills/sprite-action-studio/scripts/check_sequence_order.py resources/<skeleton_id>/strips/attack/attack-90.png --no-loop --max-height-delta 6 --max-foot-drift 2
python .agents/skills/sprite-action-studio/scripts/check_sequence_order.py resources/<skeleton_id>/strips/hurt/hurt-90.png     --no-loop --max-height-delta 8 --max-foot-drift 2
python .agents/skills/sprite-action-studio/scripts/check_sequence_order.py resources/<skeleton_id>/strips/downed/downed-90.png --no-loop --mode no-flip --max-foot-drift 2
```

### 第 4 步：注册预设清单 `presets/<skeleton_id>.json`

新建 `presets/<skeleton_id>.json`（可从下面最小模板复制修改）：

```json
{
  "preset_id": "<skeleton_id>",
  "name": "<skeleton_id>",
  "label": "64px 我的自定义素体",
  "default_src": "resources/source/<skeleton_id>_ref.png",
  "bundled_cache": "resources/<skeleton_id>",
  "three_view": "resources/<skeleton_id>/3view/<skeleton_id>_3view_1x.png",
  "default_ref_action": "idle_left",
  "style_desc": "描述本骨架的头身比、体型特征、站立像素高度与 6 色语义色块规范（new-action 会自动读取此段写入提示词）",
  "grid": { "cell_width": 64, "cell_height": 64, "cols": 6, "rows": 10 },
  "groups": {
    "core": ["idle_left", "run_left", "attack_left", "hurt", "downed"],
    "idle": ["stand_front", "idle_left", "stand_back"],
    "movement": ["stand_front", "idle_left", "stand_back", "walk_down", "walk_left", "walk_up", "run_left"],
    "combat": ["idle_left", "attack_left", "hurt", "downed"],
    "base": ["stand_front", "idle_left", "stand_back", "walk_down", "walk_left", "walk_up", "run_left", "attack_left", "hurt", "downed"]
  },
  "actions": {
    "stand_front": { "label": "正面待机呼吸", "frame_count": 4, "fps": 6, "strip": "idle/idle-0.png" },
    "idle_left":   { "label": "侧面待机呼吸", "frame_count": 4, "fps": 6, "strip": "idle/idle-90.png" },
    "stand_back":  { "label": "背面待机呼吸", "frame_count": 4, "fps": 6, "back": true, "strip": "idle/idle-180.png" },
    "walk_down":   { "label": "步行·正面",   "frame_count": 6, "fps": 8, "strip": "walk/walk-0.png" },
    "walk_left":   { "label": "步行·侧面",   "frame_count": 6, "fps": 8, "strip": "walk/walk-90.png" },
    "walk_up":     { "label": "步行·背面",   "frame_count": 6, "fps": 8, "back": true, "strip": "walk/walk-180.png" },
    "run_left":    { "label": "奔跑·侧面",   "frame_count": 6, "fps": 10, "strip": "run/run-90.png" },
    "attack_left": { "label": "徒手攻击·侧面", "frame_count": 6, "fps": 10, "strip": "attack/attack-90.png" },
    "hurt":        { "label": "受击·侧面",   "frame_count": 6, "fps": 10, "strip": "hurt/hurt-90.png" },
    "downed":      { "label": "倒地·侧面",   "frame_count": 6, "fps": 10, "strip": "downed/downed-90.png" }
  },
  "aliases": {
    "idle": "idle_left",
    "idle_down": "stand_front",
    "idle_side": "idle_left",
    "idle_up": "stand_back",
    "walk": "walk_down",
    "run": "run_left",
    "attack": "attack_left"
  }
}
```

### 第 5 步：重建多骨架预览并 CLI 验收

```powershell
# 1. 重建带多骨架切换器的 preview.html
python .agents/skills/sprite-action-studio/scripts/build_preview_html.py

# 2. 检查骨架注册与动作完备率
python .agents/skills/sprite-action-studio/scripts/sprite_to_mannequin.py skeletons
python .agents/skills/sprite-action-studio/scripts/sprite_to_mannequin.py list --skeleton <skeleton_id>

# 3. 离线打包验证（自动生成透明精灵表 + 红框引导图 + JSON + 提示词 + GIF）
python .agents/skills/sprite-action-studio/scripts/sprite_to_mannequin.py pack `
  --skeleton <skeleton_id> --actions all --sheet-layout rows --gif `
  --out-dir gen/mannequin/<skeleton_id>_verify
```

---

## 五、后续扩展：为自定义骨架追加更多动作

### 方式 1：直接生成全新动作并入库到该骨架

```powershell
# 生成到暂存目录（自动读取该骨架的 default_ref_action 和 style_desc）
python .agents/skills/sprite-action-studio/scripts/sprite_to_mannequin.py new-action `
  --skeleton <skeleton_id> --name cast_spell --label "施法咏唱" --frames 6 --fps 8 --facing left `
  --desc "朝左侧面双手抬起聚能并前推释放，纯素体无光效" `
  --out-dir gen/mannequin/staging/<skeleton_id>_cast_spell

# 质检确认后入库到该骨架（不会影响其他骨架）
python .agents/skills/sprite-action-studio/scripts/sprite_to_mannequin.py commit-action `
  --staging gen/mannequin/staging/<skeleton_id>_cast_spell --group combat
```

### 方式 2：从已有骨架（如 `64px_3h`）跨骨架批量迁移现成动作

```powershell
# 将 64px_3h 里的 dance、roll、cheer_jump 迁移到你的新骨架，并自动注册到新骨架 JSON
python .agents/skills/sprite-action-studio/scripts/sprite_to_mannequin.py migrate-actions `
  --skeleton <skeleton_id> --source-skeleton 64px_3h `
  --actions dance,roll,cheer_jump --min-cols 9 --ratio 3:2 --gif --apply `
  --out-dir gen/mannequin/<skeleton_id>_mig
```

---

## 六、实战避坑清单

1. **腋下 / 腿间封闭白洞残留**：因为 6 色语义色板本身不含纯白，提取时应对 `RGB >= 234` 做全局透底（而非仅外边缘泛洪），避免腋下/腿缝白块被量化成黄色或粉色。
2. **AI 整表缩放偏移**：当小人较矮（如 25px 迷你骨架）时，AI 偶尔会把整张图按 1.3–1.6× 放大绘制。务必开启 **Slot-0 光学尺校准**（以第 1 格锚点实测像素高度反算采样步长 `eff_step = slot0_hi_h / expected_1x_h`），即可无损还原精确 1× 像素比例。
3. **工作格留白匹配体型**：
   - `38–54px` 身高骨架 → 使用 `80×80` 工作格，切片后裁回 `64×64`（`x=[8:72], y=[4:68]`）；
   - `20–30px` 超迷你骨架 → 使用 `48×48` 紧凑工作格（让每个原生像素在 2K 下占 `14–17px`），切片后补白回 `64×64`（`x+8, y+16`）。
4. **背面头顶粉色杂点 & 脸部绿点**：背面视图中靠近天蓝头的抗锯齿浅红边可能被量化为 `#FF77CC`，后处理中直接吸附回 `#E60000`；正/侧面黄脸眼周偶发抗锯齿绿点直接吸附回 `#FFE680`。
5. **迷你骨架去重防卡顿**：`check_sequence_order.py` 若报相邻/首尾重复帧（`diff <= 6px`），直接剔除冗余帧（例如迷你步行由 6 帧精简为 4 帧对称步态、攻击精简为 5 帧）即可达到最佳手感。
