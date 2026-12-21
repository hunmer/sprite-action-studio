# 坐骑变体与骑乘职业服

每格 64 × 64 像素，保持原版坐骑及动作库的鞍位。方向按南、东南、东、东北、北、西北、西、西南排列。

- horse02、horse03、horse08、horse09 对应赤缨玄甲、栗鬃驮马、霜晶白马、紫金王骑。
- wyvern01、wyvern03、wyvern07、wyvern08 对应赤焰、夜紫、辉金、幽骨。
- 坐骑每张 12 列 × 16 行。前八行为马步行或飞龙待机，后八行为马奔跑或飞龙飞行。每行 12 帧。
- job_ 开头的文件各有 32 个骑姿，按行优先。每八格一组，依次为战马步行、奔跑、飞龙待机、飞行。

在 Tactics 仓库根目录执行以下命令。它会用现有骑手的逐帧位置和坐骑遮罩重建骑乘层，更新游戏素材清单。原始动作库无需更改。

~~~powershell
python tools/import_riding.py --variants ../sprite-action-studio/resources/64px_3h/mounts/variants
~~~
