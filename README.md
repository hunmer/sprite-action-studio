# Sprite Action Studio · 精灵动作工坊

用浏览器逐帧查看角色动作，用命令行搜索、打包精灵表，或把动作迁移到另一套骨架。工坊内置 9 套骨架，每套有 10 个基础动作。配合 [Sprite Action Library](https://github.com/hunmer/sprite-action-library) 可再加载 51 个扩展动作。

## 启动预览

准备 Git 和 Python 3.10 或更高版本。预览、搜索和列举动作只用 Python 标准库。

```bash
git clone https://github.com/hunmer/sprite-action-studio.git
cd "sprite-action-studio"
python3 "scripts/serve.py"
```

打开 [本地预览](http://127.0.0.1:8765/preview/preview.html)，选择骨架和分类，点击单帧可暂停查看。想试试扩展动作，可直接打开 [GitHub 源](http://127.0.0.1:8765/preview/preview.html#github)，选择 `64px_3h`，搜索「手枪」；也可以在工具栏点击「⬇ 从 GitHub 安装到本地」，把动作库一键下载到本地（有 Git 时浅克隆，没有时自动改用压缩包下载），装好后本地源即可显示扩展动作并用于打包。

服务只监听本机。端口被占用时可加 `--port 8766`，按终端打印的地址访问。按 Ctrl+C 停止服务。直接双击 `preview/preview.html` 无法读取动作索引。

## 武器

选「三头身 → 武器」，选择武器和已绑定动作，或用「绑定动作」添加其他帧条。安装扩展动作库后可使用挥剑、锤击、突刺、射箭、施法等预设。只有基础库时可用徒手攻击和站立动作。

点击时间轴暂停，拖动调整握点，右键拖动旋转。放大后可用画笔和橡皮修改每帧的手部遮罩，白色区域会让素体盖住武器。每件武器的各动作独立保存在当前浏览器的本地存储。

「导出 ZIP」包含当前动作的合成、武器、遮罩 PNG 横向帧条和 `track.json`。每帧 128×128，原 64×64 素体左上角位于 (32, 32)。握点坐标相对素体左上角，角度按顺时针计，遮罩像素编号为 `y * 64 + x`。

## 武器特效

点击顶部素体栏的「特效」浏览动态帧列表。可按 Leira、可调色筛选，搜索名称，点击卡片放大播放或逐帧查看。

在「三头身 → 武器」中，点击武器库上方「切换特效」栏中的预览图即可切换。橙色表示当前选中的特效。这里只展示当前武器和动作绑定的特效，攻击默认启用，待机和背负默认关闭。点击「编辑特效」，用「＋ 绑定特效」添加并启用特效。「关闭特效」保留绑定，「解除绑定」移除当前特效。「恢复预设」会重新绑定并启用该动作的默认特效。

共 12 种特效，包括可调色的「弧光斩」和 11 套 [Leira 图集](resources/leira/LICENSE.txt)，已绑定到各武器的默认攻击和基础向左攻击。点击「Leira ·」开头的按钮切换。图集按释放帧对齐并采样，保留原图的颜色和火花。

| 武器 | Leira 特效 |
| --- | --- |
| 星辉剑 | 破晓斩、交叉斩、烈焰三连斩、凌空重劈、剑步突进 |
| 赤刃斧 | 烈焰月牙、凌空重劈 |
| 雷霆锤 | 凌空重劈 |
| 红缨枪、碧海戟 | 枪刃横扫、破空突刺 |
| 紫晶杖 | 烈焰月牙 |
| 金羽弓 | 疾射、烈焰箭 |
| 冰弯刀 | 破晓斩、烈焰月牙、烈焰三连斩、凌空重劈 |
| 绯匕首 | 匕首连舞、交叉斩 |

所有特效均可调整释放帧、持续帧数和大小。可调色特效还支持主色和火花数量。拖动画布可调整偏移，参数按武器和动作分别保存。释放前的蓄力跟随武器，释放后以出手位置为原点。持续帧数包含蓄力。

「特效 PNG」按从左到右、从上到下排列透明帧，每格 128×128，列数为帧数平方根向上取整。未触发的帧保持透明以对齐原动作。「导出 ZIP」在启用特效时另含独立横向帧条 `effect.png`，合成图保留手部遮挡，参数写入 `track.json` 的 `effect` 字段。

部分像素绘制算法改编自 PixelFX Studio 和 Sprite Fusion，见 [MIT 许可](preview/PIXELFX-LICENSE)。

## 音效

在「三头身 → 武器」或「音效 → 武器动作」的底部时间线点击帧号定位。点击「添加音效」后可试听，点击素材旁的「添加」插入音效。点击「添加特效」后选择特效卡片，即可从当前帧开始叠加特效。素体动作仅支持添加音效。「静音预览」不影响导出。

每个片段独占一行，可拖动色块、输入起始帧或点击 × 删除。音效可单独调节音量。新增特效使用添加时的特效参数，与武器默认特效独立，允许同帧重叠。超出动作末帧的部分会截断。武器 ZIP 的 `track.json` 在 `effectClips` 中记录新增特效，`frame` 从 1 开始。

9 件武器各有独立的攻击音色。烈焰箭、匕首连舞、烈焰三连斩和枪刃横扫会切换到对应的火箭、连击或横扫音效。默认攻击配音跟随特效释放帧，走路和奔跑有脚步声。手动编辑后使用固定帧号，点击「恢复配音」重新跟随预设。动作详情、武器和特效预览共用对应时间线，动作列表不会同时播放所有声音。

有配音的动作导出为 ZIP，含独立 WAV 素材、混音 `mix.wav` 和帧号从 1 开始的 `timeline.json`。混音为 22050 Hz 单声道，长度与一轮动作一致，超出末帧的声音在边界淡出。GIF 本身不含音轨。22 段音效由 LibTV Seed Audio 1.5 生成并剪辑。冰弯刀的「月弧冰斩」提前约 0.2 秒起音，紫晶杖的「魔力凝聚」与「奥术脉冲」分轨播放。

## 搜索动作

在工坊根目录另开终端执行。搜索可匹配动作 ID、中文标签、别名和分类，省略 `--skeleton` 会搜索所有骨架。

```bash
python3 "scripts/sprite_to_mannequin.py" skeletons
python3 "scripts/sprite_to_mannequin.py" list --skeleton 64px_3h
python3 "scripts/sprite_to_mannequin.py" search "idle"
python3 "scripts/sprite_to_mannequin.py" search "手枪" --skeleton 64px_3h --source github
```

| 来源 | 基础动作 | 扩展动作 | 用途 |
| --- | --- | --- | --- |
| 本地（默认） | 工坊内置 | 读取本地动作库，未安装时仅显示基础动作（可在网页一键安装） | 预览、搜索、打包、入库 |
| GitHub | 工坊内置 | 读取公开仓库的索引和 PNG | 在线预览、搜索 |

## 本地打包

在工坊根目录执行以下命令。若已有同级动作库，跳过第一行；也可以直接启动预览后在网页工具栏点击「安装动作库」按钮完成下载。示例使用 macOS 或 Linux 的虚拟环境。

```bash
git clone https://github.com/hunmer/sprite-action-library.git "../sprite-action-library"
python3 -m venv ".venv"
source ".venv/bin/activate"
python3 -m pip install Pillow numpy
python3 "scripts/sprite_to_mannequin.py" pack \
  --skeleton 64px_3h --actions stand_front,sword_slash \
  --gif --out-dir "output/demo"
```

在 `output/demo/` 查看透明精灵表、红框引导图、JSON 布局、独立帧条和 GIF。仅使用基础动作时可以跳过克隆动作库，把 `--actions` 改为 `stand_front,walk_left`。

要分享无需服务器的本地快照，运行 `python3 "scripts/build_preview_html.py"`，打开生成的 `preview_offline.html`。

## 【形象迁移】

传入角色图和目标骨架，一次生成一张原生透明八向 PNG。可选 9 套内置骨架，也可用 `--guide "八向图.png"` 替换 `--skeleton 64px_3h`。

```bash
python3 "scripts/sprite_to_mannequin.py" 形象迁移 --character "角色.png" --skeleton 64px_3h --out-dir "outputs/角色/迁移"
```

使用已绑定的 LibTV 画布或追加 `--project "画布UUID"`。加 `--dry-run` 可离线检查输入并导出提示词。正式运行使用 Lib Image 2.6 Pro，2K 方图，`background=transparent`。每次使用新目录。

详见[形象迁移指南](SKILL.md#形象迁移)。

## 生成多版动作

在已绑定 LibTV 画布的目录运行。下面的命令串行生成三版投掷，每版单独计费。加 `--dry-run` 可以只导出参考图和提示词。

```bash
python3 "scripts/sprite_to_mannequin.py" new-action --skeleton 64px_3h \
  --name throw --label "投掷攻击" --desc "朝右投掷，空手完成蓄力、释放、随挥和回稳" \
  --frames 16 --grid 4x4 --fps 11 --facing right --repeat 3 \
  --resolution 1K --thinking MINIMAL --out-dir "output/throw_trials"
```

打开 `output/throw_trials/compare.gif` 按编号挑选。各版的透明帧条、明暗背景动图和提示词保存在 `v01/`、`v02/` 等目录，选中的子目录可直接传给 `commit-action --staging`。每次新批次请使用新目录。

### 单张图生成多行动作

把上例中的 `--grid 4x4` 和 `--repeat 3` 换成 `--rows 3`。此时只调用一次生图，每行是一套独立动作，`--frames 16` 表示每行 16 帧，整张图共 48 帧。默认随机设计各行，也可逐行指定。

```bash
python3 "scripts/sprite_to_mannequin.py" new-action --skeleton 64px_3h \
  --name throw --label "投掷攻击" --desc "朝右徒手投掷，完成起势、出手、随挥和收势" \
  --rows 3 --frames 16 --fps 11 --facing right \
  --row-desc "低手上抛" --row-desc "抬膝过肩投掷" --row-desc "快速短投" \
  --resolution 1K --thinking MINIMAL --out-dir "output/throw_rows"
```

在输出目录查看 `compare.gif` 和 `v01/`、`v02/`、`v03/`。追加 `--repeat 2` 会生成两张图，分别放入 `sheet01/`、`sheet02/`。多行模式自动排版和拆分，不与 `--grid`、`--split`、`--loop` 同用。保留 `rows.json` 和原图可用 `--repostprocess` 离线重切。


## 更换动作库

默认读取同级的 `sprite-action-library`，网络源使用 [公共动作库的 main 分支](https://github.com/hunmer/sprite-action-library/tree/main)。需要覆盖时，在工坊根目录创建 `config.local.json`，只填写需要修改的字段。

```json
{
  "library": "../sprite-action-library",
  "repository": "https://github.com/hunmer/sprite-action-library",
  "branch": "main"
}
```

`library` 相对工坊根目录解析，也可使用绝对路径。`repository` 和 `branch` 省略或为空时使用默认值。自定义公开仓库需遵循[动作库目录与索引格式](https://github.com/hunmer/sprite-action-library#readme)。本地配置已被 Git 忽略。

## 进阶工作流

- [工坊使用指南](SKILL.md) · 生成动作、质量检查、入库、跨骨架迁移与拆表
- [接入自定义骨架](references/custom-skeleton-guide.md) · 准备三视图、制作锚点与基础动作
- [从立绘提取骨架](references/skeleton-extraction-guide.md) · 处理服装、头发与遮挡
- [角色换装流程](sprite-outfit-layer-workflow/SKILL.md) · 参考图、分层与输出规范
