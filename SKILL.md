---
name: sprite-action-studio
description: >-
  精灵动作工坊。用于像素或高清角色的语义色块素体、骨架接入、动作生成与跨骨架迁移、
  风格迁移、形象迁移（角色图与骨架八向图直出透明八向图）、角色换装、红框精灵表打包拆分、透明帧条和 GIF 质检。支持 64px_3h 等预设。
  可用 LibTV 或用户提供的生图方式，离线操作无需生图工具。
---

# 精灵动作工坊（sprite-action-studio）

## 本地预览与搜索

在 `~/Documents/sprite-action-studio` 下运行，Python 3.10+。预览和搜索只需标准库。打包等图像操作另需 Pillow 和 NumPy。

```bash
python3 "scripts/serve.py" --port 8765
# 浏览器打开 http://127.0.0.1:8765/preview/preview.html
python3 "scripts/sprite_to_mannequin.py" search "手枪"
python3 "scripts/sprite_to_mannequin.py" search "idle" --skeleton 64px_3h --source github
```

- 每套骨架内置正侧背待机、正侧背步行、侧跑、攻击、受击、倒地。默认骨架的侧待机为 `idle_breath`，别名 `idle_left`。
- 本地扩展库默认在 `../sprite-action-library/`，包含 `catalog.json` 和 `<骨架ID>/<动作ID>/<原文件名>.png`。新增动作通过 `commit-action` 入库。预览刷新即生效。需要离线单文件时运行 `python3 "scripts/build_preview_html.py"` 导出 `preview_offline.html`。未安装时可在预览页工具栏点「⬇ 从 GitHub 安装到本地」一键下载：有 git 时 `git clone --depth 1`，无 git 时自动改下 tar.gz 压缩包；已装 git 库时按钮变为「更新本地动作库」执行 `git pull --ff-only`。安装走 `POST /api/install`，进度用 `GET /api/install/status` 轮询（scripts/install_library.py）；重装前旧库会改名保留为同级 `<库名>.bak`。
- GitHub 源默认使用 [公共动作库](https://github.com/hunmer/sprite-action-library) 的 `main` 分支，无需配置。可在工坊根目录创建 `config.local.json`，例如 `{"repository":"https://github.com/owner/repo","branch":"dev"}`。地址和分支可单独覆盖，缺省或留空使用默认值。自定义公开仓库需沿用相同布局，根目录包含 `catalog.json`。网页选择 GitHub 或搜索加 `--source github`。基础动作始终从本地读取，远程扩展只读。打包、入库使用本地库。
- 下文命令可从 Tactics 项目通过兼容链接执行，也可直接使用工坊绝对路径。

## 【风格迁移】

凡涉及改变画风（包括形象迁移时同时换风格），若用户尚未明确目标风格，必须先问「你希望迁移到哪种画风？可以描述风格，也可以指定一张风格参考图。」等待回复后再生成。不得仅凭角色原图、骨架或分辨率自行推断。用户已明确指定时无需重复询问。

生成时将确认的目标风格写入提示词，具体描述线条、配色、明暗和细节密度等视觉特征。若仅将角色套用到骨架且不改变画风，沿用下方形象迁移流程。

## 【形象迁移】

用户说「形象迁移」时，以用户角色图为图一、目标骨架八向图为图二，一次生成一张透明八向图。若缺角色图或目标骨架，先补齐。用户指定骨架 ID 时读取 `resources/<骨架ID>/8view.webp`，也可将下方 `--skeleton 64px_3h` 换为 `--guide "自定义八向图.png"`。

```bash
python3 "scripts/sprite_to_mannequin.py" 形象迁移 --character "角色.png" --skeleton 64px_3h --out-dir "outputs/角色/迁移"
```

使用已绑定的 LibTV 画布或追加 `--project "画布UUID"`。加 `--dry-run` 可离线检查输入并导出提示词。正式运行使用 Lib Image 2.6 Pro，2K 方图，`background=transparent`。每次使用新目录。

仅交付模型直出的 `8view.png`，禁止抠底或补 Alpha。若透明度或九宫格检查失败，保留 `raw.png` 供检查。交付前对照模板检查八个朝向、头身比、服装和左右配饰，确保中心空白、没有裁切。此单图指令无需拆成逐向试跑，也不适用下文白底兜底规则。

## 先选择生图方式

0. **防浪费试跑闸门（Pilot Gate）与工作区隔离**：
   - **工作区隔离**：用户角色成图、中间原图与打包产物一律写入用户当前项目目录（如 `./outputs/<char_id>/` 或 `gen/...`），**禁止直接污染工坊技能源码目录**（仅 `commit-action` / `--register-skeleton` 显式入库时写入扩展库或预设目录）。
   - **Pilot Gate**：批量多向换皮、跨骨架迁移或新角色整表生成前，**必须先锁定角色参考图（`ref1`）+ 1 个基准方向/代表动作**给用户验收；验收通过后再批量生成其余方向或动作，避免一次浪费全部生图额度。
1. 先查现有动作（**同动作参考模板优先**）。列举、打包、拆条、质检、入库、重建预览和处理已有原图都在本地执行，跳过生图工具检查。
   - **生成新动作前，必须先跨骨架查找是否已有同名或同义动作**（遍历内置 `resources/*/strips/` 与本地/GitHub 扩展库 `sprite-action-library`）：
     ```bash
     python3 "scripts/sprite_to_mannequin.py" search "<action_name_or_keyword>"
     ```
   - 若其他骨架已存在该动作（例如给 `64px_3h` 生成 `diag_ne_walk` 时，`64px_6h_f` 或 `256px_hd_chibi` 已有成品），**优先按「两行红框填空 + 第 1 列光学尺切片」作为默认跨骨架迁移方案**：
     1. **两行对齐引导图**（`ratio=21:9`，`cols = 1 + N`）：第 1 行放 `[参考骨架朝向站姿锚点] + [参考序列 N 帧]`；第 2 行放 `[目标骨架同朝向站姿锚点] + [N 个等同于目标锚点 bbox 的红色空框]`，并从目标锚点头顶与脚底画出贯通全行的两条水平红线（**切记先核对参考序列本身朝向一致**，否则会忠实复刻源图的朝向漂移）。
     2. **填空生成**（`General Image 3`，`2K`，`thinking=HIGH`）：提示词要求保持第 1 行与第 2 行第 1 格 100% 不变，仅在第 2 行红框内按正上方对应帧相位模仿动作、去除所有红框/辅助线，并**强制输出原生透明背景 RGBA PNG（`Alpha=0`）**；背面动作使用红边无脸规范，侧/斜向动作使用左右肢深浅分层。
     3. **第 1 列光学尺切片与对照验收**：以第 2 行第 1 格目标锚点实测高度作为光学尺缩放比例，统一提取第 2 行第 2..(1+N) 格至目标站高与 `footY`，跑 `check_sequence_order.py` 并生成**参考 vs 结果逐帧并排对照 GIF** 核对动作一致性。
     - 备选：**单条/无现成同动作时**使用 `new-action --loop`（会自动检索同名动作生成语义分色外轮廓描边线 `*_pose_ref_auto.png`）；**多行批量**使用 `migrate-actions --source-skeleton <源骨架ID> --skeleton <目标骨架ID> --actions <动作名>`。
   - 仅当所有骨架和动作库都**不存在**该动作时，才退回「本骨架 `*_ref_plate.png` + 逐帧文字描述」直接生成。
2. 需要生图时优先用用户已指定的方法。未指定时检查 `libtv` 可执行文件，存在时沿用下方默认流程。安装了 CLI 但未绑定画布时可用已有画布，勿将此误判为未安装。
3. 缺少 CLI 且用户未提供方法时，先准备参考图和提示词，再一次问清「你希望用哪种方式生图？可以提供现有生图工具、命令或 API 的调用方法，也可以自行生成后回传原图。」无需安装 LibTV。已有可用说明时直接复用，不要重复询问。凭证用本机配置或环境变量，不写进提示词。
4. 按本项目约定选择对应模型，外部服务实际调用时使用该服务支持的模型 ID。用户指定其他模型时遵循其选择。交付时标明实际工具、模型和任何格式差异。
5. **透明输出硬性要求（不管什么模型）**：所有动作生成提示词都**必须明确要求原生透明背景（`Alpha=0` 真透明 RGBA PNG，严禁纯白背景、棋盘格伪透明、地面阴影或网格线）**。回收后先检查实际 Alpha 通道：若已有原生透明通道则直接保留；仅当模型退回不透明纯白底时才走泛洪 + 闭合白孔抠底兜底。

| LibTV 名称 | 外部生图名称 | 默认用途 |
|---|---|---|
| Lib Image 2.6（含 Pro） | GPT Image 2.6 | 引导图动作迁移 |
| General Image 3 | NanoBanana 3 | 新动作、整表转换、角色迁移 |

## 外部生图与回收

保留相同的参考图顺序、格数、比例、背景和动作说明。把 `{{REF_NODE}}`、`{{POSE_NODE}}` 等节点标记改成对应的附件编号。用用户提供的工具生成，或将输入文件与提示词交给用户回传原图。每批使用独立输出目录。拿到原图后按下表保存，沿用原命令参数，将准备选项换为回收选项。完成后照常做透明度、帧序、脚底和 GIF 质检。

| 任务 | 离线准备 | 回收 |
|---|---|---|
| `new-action` | `--dry-run` 导出 `<name>_ref_plate.png`、`<name>_prompt.txt`，有 `--pose-ref` 时一并提供 | `<name>_raw.png` + `--repostprocess` |
| `migrate-actions` | `--build-only` 导出 `migration_input_guided.png`、`migration_prompt.txt` | `migration_output_raw.png` + `--repostprocess` |
| `convert-sheet` | `--dry-run` 导出 `chunks/chunk_NN_in.png` 和同编号的 `chunk_NN_prompt.txt` | 各批保存为 `chunks/chunk_NN_raw.png`，加 `--repostprocess` |
| `transfer.py` | `--dry-run` 取得模板、角色引用、提示词及打包信息 | 用 `postprocess_grid.py --raw <原图> --manifest <manifest> --gt-mask <gtMask> --out-dir <目录> --prefix <名称>` |
| `generate.py` | `--dry-run` 取得 A/B 提示词，分别附对应模板和角色图 | 用 `postprocess_sheet.py --sheet-a <A原图> --sheet-b <B原图> --out-dir <目录> --prefix <名称>`，只传生成的表 |
| `init-skeleton` | `--dry-run` 查看计划，按 [骨架指南](references/custom-skeleton-guide.md) 分阶段准备三视图和动作锚点 | 按 `scripts/init_skeleton.py` 对应模式的文件名放置各阶段原图，用 `--repostprocess` 回收 |

原生 GIF 需单独确认所选工具支持动画输出，提示词改成按时间播放、每帧一个角色。若只支持静态图，生成网格 PNG 后本地合成，并注明来源。不要将 GIF 直接作为网格原图回收。

### Bundled Skeletons (`--skeleton <id>`, alias `--preset`)

| Skeleton ID | Label & Proportions | Cell & Standing Height | Actions | Storage Directory |
| :--- | :--- | :--- | ---: | :--- |
| **`64px_3h`** *(default)* | 八方旅人 3 头身纤细素体（小圆头、窄躯干、修长双腿） | `64×64` (`~38px`, `footY=62`) | 10 基础 + 42 扩展 | `resources/64px_3h/strips/` |
| **`64px_6h_f`** | 6 头身风格化修长女性素体（小头+大耳、细腰、超修长双腿） | `64×64` (`55px`, `footY=62`) | 10 组基础动作 | `resources/64px_6h_f/strips/` |
| **`64px_chibi_2h`** | 2 头身 Q 版素体（大圆头短身、5 向待机/步行/奔跑 + 战斗） | `64×64` (`42px`, `footY=62`) | 10 基础 + 8 扩展 | `resources/64px_chibi_2h/strips/` |
| **`64px_chibi_f`** | Q 版女性素体（大圆头+双耳、窄肩细腰、圆润宽胯、微喇叭腿） | `64×64` (`54px`, `footY=62`) | 10 组基础动作 | `resources/64px_chibi_f/strips/` |
| **`64px_chibi_mini`** | 超迷你 1.6 头身豆丁素体（15×25 大头短身 Q 弹比例） | `64×64` (`25px`, `footY=62`) | 10 组基础动作 | `resources/64px_chibi_mini/strips/` |
| **`256px_hd_chibi`** | 高保真 2D 非像素软萌棉花娃娃素体（光滑矢量细线稿、2.2 头身） | `256×256` (`204px`, `footY=246`, HD) | 10 基础 + 1 扩展 | `resources/256px_hd_chibi/strips/` |
| **`256px_hd_chibi_f`** | 高保真 2D 非像素 2.5 头身日系 Q 版素体（圆润大头、窄肩平腹、分离短腿） | `256×256` (`204px`, `footY=246`, HD) | 10 组基础动作 | `resources/256px_hd_chibi_f/strips/` |
| **`256px_hd_7h_f`** | 高保真 2D 非像素 7.5 头身高挑女性素体（小头长颈、细腰圆胯、修长双腿） | `256×256` (`204px`, `footY=246`, HD) | 10 组基础动作 | `resources/256px_hd_7h_f/strips/` |
| **`64px_quad_shiba`** | 参数化 2-Bone IK 8 向四足语义素体（柴犬默认，可 1 秒捏任意猫/狗/猪/狐等物种） | `64×64` (`~36px`, `footY=51`, Quad) | 15 组规范 5 向动作（idle/walk/run） | `resources/64px_quad_shiba/strips/` |

### 分辨率感知脸部预算（Resolution-Aware Face Budget）

角色换皮或新建角色参考图时，按骨架像素高度严格控制面部细节，避免小像素崩脸或“像素沸腾”：

| 骨架档位 | 角色站高 | 眼睛预算 | 嘴/眉/描边规则 |
|---|---|---|---|
| `64px_chibi_mini` / `32–48px` 级 | `22–35px` | 仅 `1×2px` 深色竖眼 + 可选 `1px` 腮红 | **禁止**白眼仁、眉毛、嘴线 |
| `64px_3h` / `64px_6h_f` / `64px_chibi_*` | `38–55px` | `1×2px` 或 `2×3px` 像素眼（含 `1px` 高光） | 禁止夸张大嘴与粗眉；`1px` 闭合暗色外描边 |
| `64px_quad_*`（四足生物） | `31–44px` | `1×2px` 或 `2×2px` 圆眼 + 物种吻部（猫平脸/狗凸吻/猪圆鼻） | 严格遵循物种解剖轮廓，禁止把猫套成狗吻 |
| `256px_hd_*`（高清 2D） | `~204px` | 完整平滑动漫眼 + 细腻高光/睫毛 | 光滑细线稿，允许自然微表情与柔和阴影 |

- All CLI subcommands (`list`, `pack`, `new-action`, `commit-action`, `convert-sheet`, `migrate-actions`, `build_preview_html.py`) accept **`--skeleton <id>`** (alias `--preset`, default `64px_3h`), isolating every skeleton's strips and preset registry under its own `resources/<skeleton>/` and `presets/<skeleton>.json`.
- `migrate-actions` additionally supports `--source-skeleton <src_id>` to migrate pose strips from one skeleton (e.g. `64px_3h`) onto another skeleton (e.g. `64px_chibi_f`).

---

## Default Toolchain & Model Routing (`libtv` CLI)

以下为选择 LibTV 时的默认参数。外部工具按上表映射模型，沿用相同的模板和后处理。

| Stage / Task | Default Script & Subcommand | Default Model & Key Settings | Visual Guide & Post-Processing Pipeline |
| :--- | :--- | :--- | :--- |
| **1. 动作打包 + 红框预设图** *(离线，0 API)* | `scripts/sprite_to_mannequin.py pack` | Offline (PIL + NumPy) | 输出透明 1× `*_sheet.png` + 代码红框图 `*_sheet_guided.png`（`scripts/red_guide.py`：`#E12D2D` 角色实际宽度红框 + 行头顶/脚底双红水平线）+ `*_sheet.json` + `*_prompt.txt` |
| **2. 既有/外部动作迁移至区块化素体** *(推荐批量)* | `scripts/sprite_to_mannequin.py migrate-actions` | **`Lib Image 2.6 Pro`** (`modeType=image2image`, `resolution=2K`, `quality=high`, `output_format=png`, `background=opaque`)；追求极致帧数/坐标 0 漂移时可切 `--model "General Image 3"` (`thinking=HIGH`) | **行锚点红框引导**（参考 `sprite-style-transfer`）：每行第 1 列放匹配朝向的当前区块化素体锚点 → 头顶与脚底画双红水平线贯通最右 → 右侧待迁移帧按锚点头宽自动预瘦身并降透明度（`--ghost-opacity 0.22–0.50`，大动态可超红框）→ 每帧独立红框宽=第 1 列实际角色宽、上下不超双水平线。提取走 **`extract_row_migration_sheet_calibrated`**（以每行第 1 列锚点为光学尺消除纵向漂移与缩放，自动拼接分片行并统一回 `footY=62`、1× 透明 RGBA + 语义色板对齐） |
| **3. 整表去衣/生成新素体动作** | `scripts/sprite_to_mannequin.py new-action` / `convert-sheet` | **`General Image 3`** (`modeType=image2image`, `resolution=2K`, `thinking=HIGH`, `outputType=png`) | 0.00 px 脚底漂移，纯白底生成 → 四连通泛洪抠出真透明 `Alpha=0` → 亚像素网格相位对齐 + 核心中值采样恢复 1× RGBA + 语义色板与 1px 黑/红闭合描边对齐 |
| **4. 角色换皮 / 动作迁移（任意精灵表或 72 帧预设）** | `scripts/transfer.py` / `scripts/generate.py` | **`General Image 3`** (`2K`, `thinking=HIGH`) 或 `General image V2.1` | 使用红框语义模板（`resources/tmpl_seg_sheet{A,B}_4x_guided.png` 或 `pack_and_segment.py` 自动打包提取）→ `postprocess_grid.py` / `postprocess_sheet.py` 恢复 1× Perfect-Pixel RGBA 与深/浅底 QA 预览 |
| **5. 序列帧顺序与步态物理质检门禁** *(离线，入库前必跑)* | `scripts/check_sequence_order.py` + `scripts/stabilize_strip.py` | Offline (PIL + NumPy) | 检测重复卡顿帧、循环旋转反转、倒地左右翻转、身高拉伸、`footY`/中心漂移、红黑描边串色，以及**头部像素沸腾率（`--max-boil-pct`）、头身错位（`--max-neck-shear`）、8 帧步态悬空（`--check-foot-plant`）**；支持 `stabilize_strip.py --lock-head` 核心带对齐与刚性头锁 |
| **6. 成品逆向拆条、自动镜像组装 & 预览 GIF** *(离线)* | `scripts/sprite_to_mannequin.py unpack` / `scripts/assemble_sheet.py` | Offline | `unpack` 按 `*_sheet.json` 拆条与出 GIF；`assemble_sheet.py --perspective iso8\|quad_iso8\|topdown4\|side2` 将 5/3/1 个规范方向自动镜像拼合完整游戏精灵表 + `.meta.json`（省 37.5%–50% 生图成本） |
| **7. 参数化四足语义素体生成** *(离线，1 秒现算)* | `scripts/build_quad_semantic.py` | Offline (2-Bone IK) | 4-Leg 2-Bone IK 四足步态引擎，内置 `cat_chibi` / `dog_shiba` / `teacup_piggy` / `fox_spirit` + 7 个解剖滑块（`--head-scale` 等），输出语义色块/灰模 8 向动作条，支持 `--register-skeleton` 一键注册到工坊 |

### Key Engineering Rules for `Lib Image 2.6 Pro` Migration (`migrate-actions`)
- **每行动作帧数上限**：使用 `Lib Image 2.6 Pro` 时，单行建议 **≤ 6 帧**（超长动作如 16 帧 `attack` 用分片语法 `attack:0:6,attack:6:12,attack:12:16` 拆行，脚本自动拼接回完整 16 帧长条），避免 8 帧长行被压缩漏帧。
- **画幅比例匹配**：6 行×9 列用 `--min-cols 9 --ratio 3:2`；4 行×8 列用 `--min-cols 8 --ratio 2:1`；避免非原生比例拉伸。
- **虚影透明度（`--ghost-opacity`）**：常规动作默认 `0.22–0.28`；复杂连招/伸展动作提高到 `0.45–0.50` 防止模型自由发挥；代码已自动柔化黑边并按第 1 列锚点头宽做水平预瘦身，避免拉胖体型。
- **第 1 列光学尺校准**：`Lib Image 2.6 Pro` 默认自动启用 `extract_row_migration_sheet_calibrated`，以每行第 1 列锚点实测渲染高度校准该行步长，自动消除行间缩放/纵向漂移并保留跳跃类动作的腾空高度差。

---

### Semantic Color-Block & Red-Border Standard
- **Sky Blue `#66B8FF`**: smooth round head / back of head (no hanging hair)
- **Yellow `#FFE680`**: face (front / 45° / side only) with crisp **1×2px `#000000` pixel eye positions** indicating gaze/facing
- **Pink `#FF77CC`**: hands / wrists (avoids orange fireball hallucinations)
- **Mint Green `#70D888`**: torso & upper arms (neutral SFW, no clothes folds)
- **Lavender `#C288FF`**: pelvis & cleanly separated legs (no skirt/robe)
- **Cobalt Blue `#3D62D6`**: feet / ankles
- **侧身 / 斜向前后肢深浅区分（参考 `nb3-pixel-character-craft` `COL_LEFT` vs `COL_RIGHT`）**：在 `45°` / `90°` / `135°` 等易交叉遮挡的步行/奔跑动作中，采用同色系深浅区分左右肢（避免换脚混乱）：
  - **右肢（亮色标准语义色）**：右腿 `#C288FF`、右脚 `#3D62D6`、右臂 `#70D888`、右手 `#FF77CC`
  - **左肢（深色，降明度约 25%–30%）**：左腿 `#8F57CC`、左脚 `#223C8E`、左臂 `#489E5D`、左手 `#C94698`
- **Outlines**: `1px` Black `#000000` (front/side) vs `1px` Bright Red `#E60000` (back-facing, NO face/eyes)
- **Code-Drawn Red Bounds (`#E12D2D`)**: Handled by `scripts/red_guide.py` — red boxes strictly match actual character width (Column-0 anchor width on migration sheets; tight sprite width on packed sheets) and never exceed the row's top/bottom horizontal guide lines. All guide lines & red boxes are stripped in output.

### Core Workflows

1. **`list`** *(offline)* — Inspect all bundled actions, groups, aliases, and frame counts.
2. **`pack`** *(offline, 0 `libtv` calls)* — Pack selected actions/groups into 1-row × N-col transparent RGBA strips, combined `*_sheet.png`, **red-bordered `*_sheet_guided.png` + `*_sheet_guided.meta.json`** (enabled by default; disable with `--no-red-border`), `*_sheet.json`, and `*_prompt.txt`.
3. **`migrate-actions`** *(LibTV default **`Lib Image 2.6 Pro`**)* — Builds an anchor-guided migration sheet (`9×6` `3:2` / `8×4` `2:1`), runs `Lib Image 2.6 Pro` (or `--model "General Image 3"`), performs Column-0 optical-ruler calibrated 1× transparent RGBA recovery & multi-row slice stitching, and optionally applies (`--apply`) into the local action library.
4. **`new-action`** / **`commit-action`** *(default `General Image 3`, offline commit)* — Generate a brand-new semantic mannequin action into staging (+ looping preview GIFs) and commit once approved.
5. **`unpack`** *(offline)* — Reverse-slice a finished character sprite sheet using `*_sheet.json` into 1× RGBA strips + preview GIFs.
6. **Universal Motion Transfer (`scripts/transfer.py`) & Octopath 72-Frame Preset (`scripts/generate.py`)** *(merged from `octopath-sprite-sheet-72`)* — Transfer any pose strip folder (`--pose-dir`), grid sheet (`--pose-sheet`), or the bundled red-bordered 72-frame Octopath semantic mannequin templates (`resources/tmpl_seg_sheet{A,B}_4x_guided.png`) onto any target character reference (`--ref`).

---

## Bundled Resources (`resources/<skeleton>/`) & Reference Guides

- **Custom Skeleton Upload & Onboarding Guide**: [references/custom-skeleton-guide.md](references/custom-skeleton-guide.md) — 【上传与接入自定义骨架指南】：覆盖 3 类素材（三视图原画/3D灰模、`.aseprite` 动作包、单张像素模板）从锚点制作、语义重着色、10 组基础动作生成、QA 门禁、`presets/<id>.json` 注册到多骨架预览与跨骨架迁移的完整步骤。
- **Clothed Illustration Skeleton Extraction Guide**: [references/skeleton-extraction-guide.md](references/skeleton-extraction-guide.md) — 【带服饰角色立绘提取三视图骨架实战指南】：针对含完整衣物、长发、道具、兽耳/尾巴的 2D 角色原画，采用「四栏水平三线比例尺标法（颅顶/下巴/脚底锁定）+ 投影间隙切分 + HD 抗锯齿抠底」精准提取中性语义三视图，汇总跨体型模板干扰、头身比拉长、等分硬切指尖等核心避坑经验。
- **Prompt Engineering & Battle-Tested Action Templates**: [references/general-image-3-action-prompt-guide.md](references/general-image-3-action-prompt-guide.md) — 8 core visual-anchor & prompt rules + ready-to-copy `General Image 3` templates for roll, dance, 16f weapon attacks, dodge, use_item, back-red climb, diagonal hurt/downed/idle, and neutral-gray vehicles (`ride_moto`, `ride_bike`).
- **Game Engine Import Cheat Sheet**: [references/engine-import-guide.md](references/engine-import-guide.md) — Godot 4 / Unity / Phaser 3 / RPG Maker 导入参数、`footY` 锚点换算与视角行序规范。
- **Style Starters Catalog**: [presets/style_starters.json](presets/style_starters.json) — 内置画风母版与可复制重绘提示词索引（像素/高清/四足）。

Preset naming convention: `<cell_px>px_<head_ratio>h` (currently `64px_3h` = `64×64` cell, 3头身).

- `resources/source/64px_3h_ref.webp`: Original `384×1600` (`6×25`, `64×64`/cell) reference sheet.
- 基础帧条位于 `resources/<骨架ID>/strips/<分类>/`。完整动作清单以 `list` 为准。
- `resources/64px_3h/64px_3h_mannequin_sheet.png`: Full 43-row combined semantic mannequin sheet (`1024×2752`, transparent RGBA).
- `resources/64px_3h/64px_3h_mannequin_full_6x25.png`: Original `6×25` layout semantic mannequin sheet (`384×1600`, transparent RGBA).
- `resources/tmpl_seg_sheet{A,B}_{1x,4x,4x_guided}.png` + `resources/gt_mask_reference.npz`: Bundled Octopath 72-frame semantic mannequin templates (clean + red-bordered guided variants).
- `resources/64px_3h/64px_3h_mannequin_manifest.json`: Full coordinate manifest.

---

## Usage

### Gemini 网页操作（仅本地执行）

上传给 Gemini 的流程文件为 [sprite-outfit-layer-workflow/SKILL.md](sprite-outfit-layer-workflow/SKILL.md)。浏览器操作经验保留在本节。

- 换装批量生成优先固定 8×8。每格 64×64，2K 原图每格 256×256。超出 64 帧时按动作分批，记录每格的来源帧号，重叠帧只用于对照。同一连续动作取自同一批。按本 skill 的语义色块与背面红边规则（`scripts/transfer.py` / `scripts/generate.py`）逐批从红框模板直接生成，避免在上一批成图上连续重绘。
- 职业换装按完整套装处理。每批直接下载透明 PNG，同时保存 Gemini 输出的同名 JSON，不打包。只在明确要求独立部件时拆层。可在同一任务空间为每批新开一个会话并发提交，按表名核对输出，避免同名文件覆盖。
- 使用 `postprocess_grid.py` 按网格恢复 1× 像素并检查深浅底预览。核对 JSON 的实际格宽、有效帧范围和动作映射。导入时一套职业只在 `outfits.json` 占一项，使用完整原图，素体单独切换。
- 复现已有角色时，从原精灵表同一组动作中取比例、造型统一的参考帧，优先选正、侧、背同一相位。以最近邻等倍放大后随素体表和动作说明一同上传。角色外观只由参考图提供，提示词仅说明文件用途、姿势和网格要求。
- 在 Gemini 局部修图时，点击图片右上角「编辑」，在图片编辑工具内提交修改。不要在聊天框发送修图指令。拆层前核对已应用修改的最新版本。
- 换装原图从第一阶段起就要求透明背景 RGBA PNG。每次生成、编辑、拆层后都检查实际 Alpha、空格和深浅底预览。若上传会转成 JPEG，先核对实际下载的 PNG。发现背景不透明、伪透明或白边时退回重做。
- 浏览器扩展可能接管下载。先记录下载目录及分类子目录的状态，监听新增或更新的 PNG、JSON（含带编号的同名文件）。待文件大小稳定并验证可读后再导入，长时间没有变化再提醒用户。

### 1. List Available Skeletons, Actions & Groups / Onboard Custom Skeleton

```bash
# List all registered skeletons
python .agents/skills/sprite-action-studio/scripts/sprite_to_mannequin.py skeletons

# One-shot custom skeleton onboarding (pixel 64x64 default, or --render-style hd for 256x256 smooth 2D lineart):
python .agents/skills/sprite-action-studio/scripts/sprite_to_mannequin.py init-skeleton \
  --skeleton 64px_my_hero --src "path/to/ref_or_aseprite_dir" --label "64px 我的自定义素体"

python .agents/skills/sprite-action-studio/scripts/sprite_to_mannequin.py init-skeleton \
  --skeleton 256px_hd_doll --src "path/to/hd_ref.jpg" --render-style hd --label "256px 高保真2D素体"

# List actions for a specific skeleton (default: 64px_3h)
python .agents/skills/sprite-action-studio/scripts/sprite_to_mannequin.py list --skeleton 64px_chibi_f
```

### 2. Pack Multiple Actions into Strips + Complete Sprite Sheet (Offline, 0 `libtv` Calls)

```bash
# Pack actions from a specific skeleton (e.g. 64px_chibi_f base set or core):
python .agents/skills/sprite-action-studio/scripts/sprite_to_mannequin.py pack \
  --skeleton 64px_chibi_f \
  --actions movement,combat \
  --gif \
  --out-dir gen/mannequin/chibi_f_pack

# Pick specific actions or groups on default 64px_3h skeleton:
python .agents/skills/sprite-action-studio/scripts/sprite_to_mannequin.py pack \
  --skeleton 64px_3h \
  --actions movement,attack,hurt,downed \
  --gif \
  --out-dir gen/mannequin/my_pack

# Or pack the full Octopath 72-frame set (24 actions):
python .agents/skills/sprite-action-studio/scripts/sprite_to_mannequin.py pack \
  --actions octopath72 \
  --out-dir gen/mannequin/octopath72_pack

# Horizontally mirror specific actions per-frame (preserves frame order 0..N-1):
# Option A: --flip <actions|all> flips selected actions in place
python .agents/skills/sprite-action-studio/scripts/sprite_to_mannequin.py pack \
  --actions stand_front,stand_back,idle_breath,diag_se_idle,diag_ne_idle \
  --flip diag_se_idle,diag_ne_idle --sheet-layout rows \
  --out-dir gen/mannequin/idle_5dir_flipped

# Option B: inline ':flip' suffix includes BOTH original and mirrored rows in one sheet
python .agents/skills/sprite-action-studio/scripts/sprite_to_mannequin.py pack \
  --actions idle_breath,idle_breath:flip,walk_left,walk_left:flip \
  --sheet-layout rows --gif --out-dir gen/mannequin/lr_pack
```

Outputs:
- `strips/<action>.png` (1-row × N-col transparent 1× RGBA strip per unique action)
- `64px_3h_mannequin_sheet.png` (complete combined transparent 1× RGBA sprite sheet; `--sheet-layout compact` is default; also supports `rows` and `grid` + `--sheet-cols`)
- `64px_3h_mannequin_sheet_guided.png` + `64px_3h_mannequin_sheet_guided.meta.json` (**enabled by default**, disable via `--no-red-border`; 4× nearest-neighbor white-bg sheet with code-drawn tight character-width `#E12D2D` red bounding boxes and row head/foot horizontal guide lines via `scripts/red_guide.py`)
- `64px_3h_mannequin_sheet.json` (JSON spec exported **by default**, disable via `--no-export-json`)
- `64px_3h_mannequin_prompt.txt` (ready-to-paste 1-based `(row, col)` + semantic color-block + red-border + back-facing prompt guide)
- `64px_3h_mannequin_qa_light.png` & `64px_3h_mannequin_qa_dark.png`
- `gifs/<action>.gif` (when `--gif` is passed)

### 3. Add a New Action via `libtv` General Image 3 (Stage + Preview GIF for User Review)

Only invoke `libtv` when the user needs an action that does not exist yet on the target skeleton (use `--max-snap 0` for jumping/airborne actions so jump arcs are preserved).

`new-action` **automatically searches other skeletons and the local action library** for the same action name (`--name`) to build a **semantic color-coded outer-contour wireframe** pose-reference template (`<name>_pose_ref_auto.png` passed as `{{POSE_NODE}}` — no solid fills, each limb contour keeps its semantic hue to prevent cross-skeleton bobblehead/proportion leakage while keeping part identity clear). Pass `--pose-ref <path>` to override with a specific template, or `--no-auto-pose-ref` to force pure self-style + text generation. Pass **`--loop`** for cyclic actions (walk/run/idle/roll/dance) to emphasize first=last frame closure in the prompt, automatically check `F1 vs F_last` IoU/color match, run an AI infill pass if inconsistent, trim the duplicate last frame (e.g. `6 -> 5` frames), and tag `"loop": true` so Preview shows a green **无缝循环** badge.

```bash
python .agents/skills/sprite-action-studio/scripts/sprite_to_mannequin.py new-action \
  --skeleton 64px_6h_f \
  --name diag_se_walk \
  --label "步行·斜右下" \
  --frames 6 \
  --fps 8 \
  --facing auto \
  --desc "朝右斜45度放松原地步行6帧..." \
  --out-dir outputs/wasd-movement/64px_6h_f/diag_se_walk
```

单图多动作使用 `new-action --rows N --frames F`，每张图一次请求，N 行各 F 帧。默认随机分配动作设计，也可以传 N 个 `--row-desc` 逐行指定。自动拆行并生成 `compare.gif`。可叠加 `--repeat M` 生成 M 张图，每张有独立的 `sheet01/` 等目录。不要同时传 `--grid`、`--split` 或 `--loop`。

多版候选用 `new-action --repeat N`。默认 1 保持单版流程。N 大于 1 时按随机顺序分配动作设计，串行生成，关闭同名姿势自动匹配，显式 `--pose-ref` 仍有效。每版写入独立的 `v01/` 等目录。先看根目录 `compare.gif`，确认后只将选中的子目录用于入库。搭配 `--split` 时在各版子目录查看拆分动图。用相同参数追加 `--repostprocess` 可按原 `variations.json` 重新处理，无需重新生成。示例见 README。

Outputs in staging (preset is **NOT** modified yet):
- `cast_spell.png` (1-row × 6-col native `384×64` RGBA strip)
- `cast_spell_preview.gif` & `cast_spell_preview_dark.gif` (4× nearest-neighbor looping animation GIF at target FPS)
- `cast_spell_qa_light.png` & `cast_spell_qa_dark.png`

### 4. Pre-Commit Sequence Order & QA Check (`scripts/check_sequence_order.py`) + Commit

Before committing any newly generated or regenerated strip into the local action library, run `scripts/check_sequence_order.py` to gate against duplicate stutter frames, cyclic pedaling/rolling direction reversals, head-feet flip-flops, height stretch, and outline leaks (exit code `0` = PASS, `1` = FAIL):

```bash
# Cyclic rotation order check (e.g., bicycle pedaling CCW, roll somersault CCW)
python .agents/skills/sprite-action-studio/scripts/check_sequence_order.py \
  gen/mannequin/ride_bike_new/ride_bike-90.png \
  --track-part feet --mode ccw --y-min 30

# Check raw 3x3 grid BEFORE slicing (auto-prints suggested monotonic slot order if scrambled)
python .agents/skills/sprite-action-studio/scripts/check_sequence_order.py \
  gen/mannequin/ride_bike_new/ride_bike_fix1_raw.png \
  --grid 3x3 --slots 1,2,3,4,5,6,7,8 --track-part feet --mode ccw --y-min 250

# Directional fall/collapse check (catches head-feet horizontal flip-flop)
python .agents/skills/sprite-action-studio/scripts/check_sequence_order.py \
  gen/mannequin/diag_se_downed_regen/downed-45.png \
  --no-loop --mode no-flip --max-foot-drift 0

# Back-facing red-outline + idle breathing height stability check
python .agents/skills/sprite-action-studio/scripts/check_sequence_order.py \
  gen/mannequin/diag_ne_idle_regen/idle-135.png \
  --back --max-height-delta 2 --max-foot-drift 0
```

Once QA passes and the user approves the GIF preview (always encode GIFs with a **single shared global palette** on RGB + `disposal=1` + roundtrip decode check; never call `RGBA.convert("P", palette=ADAPTIVE)` with `disposal=2`), commit into the skill library and refresh the preview page:

```bash
python .agents/skills/sprite-action-studio/scripts/sprite_to_mannequin.py commit-action \
  --staging gen/mannequin/staging/cast_spell \
  --group combat
```

新动作写入本地扩展库并更新 catalog.json。

### 5. Cross-Skeleton Transfer: Default 2-Row Red-Box Infill + Col-0 Optical Ruler (and Batch `migrate-actions`)

**跨骨架单动作默认推荐方案：「两行红框填空 + 第 1 列光学尺切片」（已验证可实现 `0px` 身高漂移、`0` 大头/体型泄漏、模型自清红框并直出原生透明 RGBA）：**
- **引导图布局（`2 rows × (1 + N) cols`，推荐 `ratio=21:9`）**：
  - **第 1 行（参考行，保持不变）**：第 1 格为源骨架同朝向站姿锚点，第 2..`(1+N)` 格为源动作序列 N 帧（**先肉眼确认源动作朝向与步态本身正确**）。
  - **第 2 行（目标行，红框填空）**：第 1 格为目标骨架同朝向站姿锚点（用灰色竖线与右侧序列分隔），第 2..`(1+N)` 格为 N 个等同于目标锚点 bbox 宽高的 `#E12D2D` 红色空框 + 贯通全行的头顶/脚底双红水平线。
- **提示词要点（`General Image 3`，`2K`，`thinking=HIGH`）**：
  - 锁死第 1 行全格与第 2 行第 1 格 100% 不变；仅在第 2 行红框内模仿正上方对应格的动作相位，严格保持目标锚点的头身比/像素颗粒/身高（头顶脚底贴齐双红水平线，摆动肢体可微出左右框）。
  - 背面动作强制红边 `#E60000` + 无黄脸/无眼睛/无耳朵；侧/斜向动作强制左右肢深浅分层（右肢亮色 `#C288FF/#3D62D6/#70D888/#FF77CC`，左肢深色 `#8F57CC/#223C8E/#489E5D/#C94698`）。
  - 明确要求去掉所有红框、水平红线与灰分隔线，输出**原生透明背景 RGBA PNG（`Alpha=0`）**。
- **后处理与验收**：
  - 按第 2 行水平/垂直投影切出 `1 + N` 个角色，**以第 2 行第 1 格目标锚点实测渲染高度作为光学尺**（`scale = target_h / col0_rendered_h`），将第 2..`(1+N)` 格最近邻（HD 用 Lanczos）缩回 1× 原生格并对齐 `footY`。
  - 跑 `check_sequence_order.py` 质检门禁，并同步生成**参考 vs 生成逐帧并排对照 GIF**（共享全局调色板 + `disposal=1`）核对动作一致性。

**多行批量迁移备选（`migrate-actions`, Default: `Lib Image 2.6 Pro`）**：

Migrates legacy or external action strips into the current eye-marked semantic Octopath mannequin (`scripts/red_guide.py`):
- Column 0 of every row holds the facing-matched current semantic Octopath mannequin anchor (`_se_` auto-flips horizontally to match front-right gaze; back actions use the red-outlined `idle-180` anchor);
- Two red horizontal lines extend from Column 0's head top and foot bottom all the way to the right edge;
- Each right-side target frame is auto-slimmed to Column 0's head width, softened to low opacity (`--ghost-opacity`, default `0.22`; raise to `0.45–0.50` for complex multi-hit combos), and framed by a red box whose **width equals Column 0's actual character width** and whose top/bottom never exceed the two horizontal lines (dynamic limbs may freely extend past the red box);
- After generation, `extract_row_migration_sheet_calibrated` uses each row's Column-0 anchor as an optical scale ruler to normalize height (`37–38px`), align foot baseline (`footY=62`, preserving jump arcs), stitch multi-row slices (`action:start:end`), and output crisp 1× transparent RGBA strips.

```bash
# Standard 6-row migration (9x6, 3:2) via default Lib Image 2.6 Pro
python3 .agents/skills/sprite-action-studio/scripts/sprite_to_mannequin.py migrate-actions \
  --actions diag_se_idle,diag_se_run,diag_se_hurt,diag_se_downed,diag_ne_idle,diag_ne_run \
  --min-cols 9 --ratio 3:2 --ghost-opacity 0.22 --gif \
  --out-dir gen/mannequin/migrate_batch1

# Long strip (>6 frames) split across rows (8x4, 2:1) — auto-stitched back into attack-45.png (16f)
python3 .agents/skills/sprite-action-studio/scripts/sprite_to_mannequin.py migrate-actions \
  --actions attack:0:6,attack:6:12,attack:12:16,stretch \
  --min-cols 8 --ratio 2:1 --ghost-opacity 0.50 --gif --apply \
  --out-dir gen/mannequin/migrate_attack_stretch
```

Pass `--build-only` to inspect `migration_input_guided.png` before spending a LibTV call, `--model "General Image 3"` if strict 0-drift pose fidelity is preferred over Lib 2.6 Pro stylization, `--repostprocess` to re-extract without regenerating, or `--apply` to overwrite matched strips directly in the local action library.

### 6. Universal Motion Transfer & Octopath 72-Frame Character Generation (Merged)

```bash
# Universal transfer from any animation strip folder or grid sheet
python3 .agents/skills/sprite-action-studio/scripts/transfer.py \
  --pose-dir "path/to/strips" --ref "path/to/char.png" \
  --name my_char --desc "角色外观描述" --out-dir gen/sprites/my_char

# Octopath 72-frame preset using red-guided semantic mannequin templates
python3 .agents/skills/sprite-action-studio/scripts/generate.py \
  --ref "path/to/char_3view.png" --name my_hero \
  --desc "角色外观描述" --out-dir gen/sprites/my_hero
```

---

## Built-In Action Groups & Presets (`64px_3h`)

| Group | Included Actions | Total Frames |
| --- | --- | ---: |
| `all` | 全部本地动作 | 动态统计 |
| `octopath72` | Rows 0–12 (`hurt`..`walk_up`, 24 actions, exact Octopath 72-frame layout) | 72 |
| `weapon_attacks` | 9 × 16-frame weapon-equip attacks (`sword_slash`, `greatsword_cleave`, `lance_thrust`, `axe_sweep`, `dagger_stab`, `bow_shoot`, `staff_cast`, `hammer_slam`, `shield_bash`) | 144 |
| `movement` | `idle_breath`, `walk_down/left/up`, `run_down/left/up` | 42 |
| `diagonal` | `diag_se_{idle,run,hurt,downed}` + `diag_ne_{idle,run,hurt,downed}` | 50 |
| `combat` | `idle_breath`, `attack_left`, `hurt`, `guard`, `ready`, `crouch`, `downed`, `victory`, `battle_jump`, `battle_dash`, + 9 `weapon_attacks` | 164 |
| `core` | `idle`, `run_down`, `attack` (`attack_left`), `hurt`, `downed` | 20 |

Aliases: `idle` → `idle_breath`, `run` → `run_down`, `idle_down` → `stand_front`, `idle_left` → `idle_breath`, `idle_up` → `stand_back`.
