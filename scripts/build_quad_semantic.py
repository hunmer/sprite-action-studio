"""
100% Clean-Room Original V3 Parametric Quadruped Mannequin Library & Agent CLI (CC0)
====================================================================================
Generates 8-direction 2:1 isometric quadruped mannequins (64x64 cell, idle + walk + run)
with a True 4-Leg 2-Bone IK gait engine AND live Agent-Adaptive Anatomy Sliders!

Bundled Species Presets (4 iconic quadruped archetypes, 12 sheets = 768 frames, 0 clips):
  1. cat_chibi    : Round Fluffy Cat (flat mochi face, wide cat ears, plump body, long J-curved tail)
  2. dog_shiba    : Cozy Dog / Shiba / Wolf (protruding muzzle, upright ears, medium legs, raised tail)
  3. teacup_piggy : Chibi Teacup Pet Piggy (big round head, compact potato body, 5px baby trotters,
                    button snout, floppy ears, springy corkscrew curly pigtail)
  4. fox_spirit   : Agile Spirit Fox / Baby Deer (sleek pointed snout, tall fox ears, agile legs,
                    extra-long plush sweeping fox tail)

Agent-Adaptive Parametric Mode (customize ANY 4-legged animal in 1 second!):
  uv run --with pillow --with numpy python3 tools/build_quad_mannequins.py \\
    --preset dog_shiba --name corgi_custom \\
    --head-scale 1.08 --body-length 1.12 --body-chub 1.10 --leg-length 0.65 \\
    --out-dir ./pixel_chars/corgi/custom_rig

Built-in V3 Biomechanics:
  - True 4-Beat Lateral Walk (RR -> RF -> LR -> LF):
      * Straight weight-bearing front stance (zero awkward backwards knee!)
      * Forward-bent lifting front wrist (`>` fold) on swing phase
      * Smooth digitigrade hind-leg extension & gentle ~2px paw clearance
      * Silky backline glide & strictly 0.00px horizontal head/eye wobble!
  - Playful Rotary Bounding Gallop (RUN) with crisp under-belly clearance
  - Gentle Breathing + Flowing Multi-Segment Tail Wag (IDLE)
  - 5 Canonical Directions (S, SE, E, NE, N) -> 3 Auto-Mirrored (NW, W, SW) = 37.5% NB3 cost saved!
  - Single-shot 4:3 2x4 NB3 pose cards (200x150 virtual grid -> 2200x1650 exact 11x NEAREST)
"""
import argparse
import copy
import json
import math
import os
import numpy as np
from PIL import Image, ImageDraw

OUT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MAN_ROOT = os.path.join(OUT_ROOT, "mannequins")
QUAD_ROOT = os.path.join(MAN_ROOT, "quad_pet_64")

# Unified 4-tone neutral greyscale limb-coding palette
COL_OUTLINE = (18, 18, 22, 255)      # #121216 Pitch Charcoal
COL_LEFT    = (94, 98, 107, 255)     # #5E626B Deep Slate
COL_MID     = (156, 160, 166, 255)   # #9C9FA6 Mid Grey
COL_RIGHT   = (216, 220, 227, 255)   # #D8DCE3 Bright Silver

# sprite-action-studio Semantic Color-Block Standard
SEM_OUTLINE_FRONT = (0, 0, 0, 255)         # #000000 Front/side outline & eyes
SEM_OUTLINE_BACK  = (230, 0, 0, 255)       # #E60000 Back-facing outline (NE / N)
SEM_HEAD          = (102, 184, 255, 255)   # #66B8FF Head & ears
SEM_FACE          = (255, 230, 128, 255)   # #FFE680 Muzzle / face (front/side only)
SEM_TORSO         = (112, 216, 136, 255)   # #70D888 Chest / waist / neck
SEM_PELVIS        = (194, 136, 255, 255)   # #C288FF Rump / tail
SEM_FRONT_LEG     = (255, 119, 204, 255)   # #FF77CC Front legs / paws
SEM_REAR_LEG      = (61, 98, 214, 255)     # #3D62D6 Rear legs / paws


def get_part_palette(palette: str, is_back: bool) -> dict:
    if palette == "greyscale":
        return {
            "outline": COL_OUTLINE,
            "eye": COL_OUTLINE,
            "head": COL_MID,
            "muzzle": COL_RIGHT,
            "r_ear": COL_RIGHT,
            "l_ear": COL_LEFT,
            "chest": COL_RIGHT,
            "waist": COL_MID,
            "rump": COL_RIGHT,
            "neck": COL_RIGHT,
            "tail": COL_MID,
            "rf_leg": COL_RIGHT,
            "lf_leg": COL_LEFT,
            "rr_leg": COL_RIGHT,
            "lr_leg": COL_LEFT,
        }
    return {
        "outline": SEM_OUTLINE_BACK if is_back else SEM_OUTLINE_FRONT,
        "eye": SEM_OUTLINE_FRONT,
        "head": SEM_HEAD,
        "muzzle": SEM_HEAD if is_back else SEM_FACE,
        "r_ear": SEM_HEAD,
        "l_ear": SEM_HEAD,
        "chest": SEM_TORSO,
        "waist": SEM_TORSO,
        "rump": SEM_PELVIS,
        "neck": SEM_TORSO,
        "tail": SEM_PELVIS,
        "rf_leg": SEM_FRONT_LEG,
        "lf_leg": SEM_FRONT_LEG,
        "rr_leg": SEM_REAR_LEG,
        "lr_leg": SEM_REAR_LEG,
    }

PID_NONE   = 0
PID_HEAD   = 1
PID_MUZZLE = 2
PID_R_EAR  = 3
PID_L_EAR  = 4
PID_NECK   = 5
PID_CHEST  = 6
PID_WAIST  = 7
PID_RUMP   = 8
PID_RF_LEG = 9
PID_LF_LEG = 10
PID_RR_LEG = 11
PID_LR_LEG = 12
PID_TAIL   = 13

CELL = 64
PITCH_SIN = 0.4472  # true 2:1 isometric (26.565 deg)
NB3_GRID_2X4 = (200, 150)
NB3_CENTERS_2X4 = [25, 75, 125, 175]
NB3_ROW_BASE_Y_2X4 = [62, 137]

DIRS_8 = [
    (0, "S",  0.0),
    (1, "SE", 45.0),
    (2, "E",  90.0),
    (3, "NE", 135.0),
    (4, "N",  180.0),
    (5, "NW", 225.0),
    (6, "W",  270.0),
    (7, "SW", 315.0),
]

# True 4-Beat Quadruped Walk Curves (uniform ground stance speed = zero foot sliding!)
QUAD_WALK_FWD    = [+1.00, +0.50,  0.00, -0.50, -1.00, -0.45, +0.20, +0.78]
QUAD_WALK_LIFT   = [ 0.00,  0.00,  0.00,  0.00,  0.04,  0.65,  1.00,  0.38]
FRONT_WRIST_FOLD = [ 0.00,  0.00,  0.00,  0.00,  0.15,  0.85,  1.00,  0.25]

# Playful Bounding Gallop (RUN) Curves (balanced front/rear gather with clean under-belly gap!)
QUAD_RUN_F_FWD   = [+1.00, +0.35, -0.45, -1.00, -0.70, -0.05, +0.62, +0.92]
QUAD_RUN_F_LIFT  = [ 0.10,  0.00,  0.00,  0.35,  0.95,  1.00,  0.65,  0.28]
QUAD_RUN_F_FOLD  = [ 0.00,  0.00,  0.00,  0.25,  0.85,  1.00,  0.55,  0.10]
QUAD_RUN_R_FWD   = [-0.95, -0.45, +0.30, +0.95, +0.55, -0.15, -0.78, -1.00]
QUAD_RUN_R_LIFT  = [ 0.45,  0.95,  0.65,  0.00,  0.00,  0.10,  0.55,  0.85]

SPECIES_PRESETS = {
    "cat_chibi": {
        "name": "圆润长尾萌猫",
        "en_name": "Round Fluffy Cat (cat_chibi)",
        "examples": "三花猫 · 灰白小猫 · 橘猫 · 黑猫 · 小熊猫",
        "style_note": "零犬吻部圆滚麻薯脸、宽距三角猫耳、软糯胖肚短萌猫爪、4 段优雅 J 形上翘长猫尾",
        "foot_y": 51.0,
        "chest_y": 15.2, "waist_y": 14.9, "rump_y": 15.2,
        "chest_z": 4.8,  "waist_z": -0.6, "rump_z": -6.2,
        "chest_r": [6.6, 5.8, 6.2],
        "waist_r": [6.1, 5.3, 5.6],
        "rump_r":  [6.7, 5.9, 6.3],
        "head_y": 23.6, "head_z": 8.6,
        "head_r": [8.4, 7.3, 7.6],
        "muzzle_len": 0.0,
        "muzzle_r": [0.0, 0.0, 0.0],
        "ear_x_base": 5.0, "ear_x_tip": 6.0,
        "ear_y_base": 4.4, "ear_y_tip": 9.0,
        "ear_z_base": -0.4, "ear_z_tip": -0.8,
        "ear_ra": 2.9, "ear_rb": 1.25,
        "sh_x": 4.4, "sh_y": 12.6, "sh_z": 6.4,
        "hip_x": 4.5, "hip_y": 12.8, "hip_z": -6.6,
        "ankle_y0": 2.2,
        "L1_f": 5.5, "L2_f": 5.2,
        "L1_r": 5.7, "L2_r": 5.5,
        "leg_ra_f": 2.5, "leg_rb_f": 2.0,
        "leg_ra_r": 2.9, "leg_rb_r": 2.05,
        "stride_f": 4.6, "stride_r": 4.6,
        "lift_f": 2.1, "lift_r": 2.0,
        "run_stride": 5.2, "run_lift": 3.6,
        "tail_pts": [
            [0.0, 1.4, -10.0],
            [0.0, 2.0, -14.8],
            [0.0, 6.2, -18.8],
            [0.0, 12.4, -18.2],
        ],
        "tail_r": [2.4, 2.35, 2.3, 2.05],
        "tail_wag_amp": 3.4,
    },
    "dog_shiba": {
        "name": "柴犬 / 萌犬",
        "en_name": "Cozy Dog / Shiba (dog_shiba)",
        "examples": "柴犬 · 柯基 · 萨摩耶 · 小狼狗 · 哈士奇",
        "style_note": "立体可爱犬吻部、直立尖耳、修长稳健犬腿与清晰前腕折步、上翘蓬松卷尾",
        "foot_y": 51.0,
        "chest_y": 17.6, "waist_y": 17.2, "rump_y": 17.5,
        "chest_z": 5.5,  "waist_z": -0.6, "rump_z": -7.2,
        "chest_r": [6.2, 5.3, 6.0],
        "waist_r": [5.5, 4.6, 5.5],
        "rump_r":  [6.1, 5.2, 5.9],
        "head_y": 25.8, "head_z": 10.6,
        "head_r": [7.4, 6.7, 7.2],
        "muzzle_len": 5.6,
        "muzzle_r": [4.1, 3.0, 3.8],
        "ear_x_base": 4.5, "ear_x_tip": 5.8,
        "ear_y_base": 4.4, "ear_y_tip": 9.0,
        "ear_z_base": -0.8, "ear_z_tip": -1.5,
        "ear_ra": 2.7, "ear_rb": 1.35,
        "sh_x": 4.5, "sh_y": 15.6, "sh_z": 7.4,
        "hip_x": 4.5, "hip_y": 15.8, "hip_z": -7.8,
        "ankle_y0": 2.4,
        "L1_f": 6.7, "L2_f": 6.4,
        "L1_r": 6.8, "L2_r": 6.6,
        "leg_ra_f": 2.65, "leg_rb_f": 2.05,
        "leg_ra_r": 3.1, "leg_rb_r": 2.15,
        "stride_f": 5.2, "stride_r": 5.2,
        "lift_f": 2.4, "lift_r": 2.2,
        "run_stride": 6.0, "run_lift": 4.2,
        "tail_pts": [
            [0.0, 1.8, -11.2],
            [0.0, 4.8, -15.0],
            [0.0, 7.4, -18.0],
        ],
        "tail_r": [2.8, 3.1, 2.0],
        "tail_wag_amp": 2.6,
    },
    "teacup_piggy": {
        "name": "茶杯宠物小香猪",
        "en_name": "Chibi Teacup Pet Piggy (teacup_piggy)",
        "examples": "茶杯小香猪 · 萌系小胖猪 · 短腿小仓鼠/豚鼠",
        "style_note": "圆滚大头 + 紧凑圆土豆胖肚 + 超短 5px 萌蹄 + 扁圆小猪鼻 + 前垂萌耳 + 卷曲弹簧小猪尾",
        "foot_y": 51.0,
        "chest_y": 11.6, "waist_y": 11.4, "rump_y": 11.6,
        "chest_z": 3.4,  "waist_z": -0.6, "rump_z": -4.6,
        "chest_r": [8.2, 7.2, 6.4],
        "waist_r": [8.5, 7.3, 6.2],
        "rump_r":  [8.1, 7.1, 6.4],
        "head_y": 17.6, "head_z": 7.6,
        "head_r": [8.8, 7.9, 7.8],
        "muzzle_len": 4.4,
        "muzzle_r": [3.8, 2.5, 2.1],
        "ear_x_base": 5.8, "ear_x_tip": 7.4,
        "ear_y_base": 4.8, "ear_y_tip": 6.6,
        "ear_z_base": 0.6, "ear_z_tip": 3.2,
        "ear_ra": 3.0, "ear_rb": 1.8,
        "sh_x": 4.8, "sh_y": 7.4, "sh_z": 4.4,
        "hip_x": 4.9, "hip_y": 7.5, "hip_z": -4.8,
        "ankle_y0": 2.1,
        "L1_f": 3.1, "L2_f": 2.9,
        "L1_r": 3.2, "L2_r": 3.0,
        "leg_ra_f": 2.4, "leg_rb_f": 1.85,
        "leg_ra_r": 2.6, "leg_rb_r": 1.9,
        "stride_f": 2.8, "stride_r": 2.8,
        "lift_f": 1.4, "lift_r": 1.35,
        "run_stride": 3.5, "run_lift": 2.4,
        "tail_pts": [
            [0.0, 1.2, -10.2],
            [0.0, 3.0, -13.0],
            [0.0, 4.8, -12.6],
            [0.0, 3.8, -10.8],
        ],
        "tail_r": [1.7, 1.75, 1.6, 1.35],
        "tail_wag_amp": 2.4,
    },
    "fox_spirit": {
        "name": "修长灵狐 / 小鹿",
        "en_name": "Agile Spirit Fox / Deer (fox_spirit)",
        "examples": "仙侠灵狐 · 九尾狐 · 小白鹿 · 森林狐 · 灵狼",
        "style_note": "秀气尖吻、高挑大狐耳、纤细修长灵动四足、超长蓬松曳地大狐尾",
        "foot_y": 51.0,
        "chest_y": 18.8, "waist_y": 18.4, "rump_y": 18.6,
        "chest_z": 5.8,  "waist_z": -0.6, "rump_z": -7.4,
        "chest_r": [5.5, 4.9, 5.8],
        "waist_r": [4.9, 4.2, 5.2],
        "rump_r":  [5.5, 4.9, 5.7],
        "head_y": 27.2, "head_z": 10.4,
        "head_r": [7.0, 6.2, 6.8],
        "muzzle_len": 6.2,
        "muzzle_r": [3.2, 2.4, 4.2],
        "ear_x_base": 4.2, "ear_x_tip": 6.2,
        "ear_y_base": 4.2, "ear_y_tip": 11.2,
        "ear_z_base": -0.6, "ear_z_tip": -1.4,
        "ear_ra": 2.7, "ear_rb": 1.15,
        "sh_x": 4.0, "sh_y": 16.8, "sh_z": 7.6,
        "hip_x": 4.1, "hip_y": 17.0, "hip_z": -8.0,
        "ankle_y0": 2.2,
        "L1_f": 7.5, "L2_f": 7.2,
        "L1_r": 7.6, "L2_r": 7.3,
        "leg_ra_f": 2.35, "leg_rb_f": 1.75,
        "leg_ra_r": 2.75, "leg_rb_r": 1.85,
        "stride_f": 5.4, "stride_r": 5.4,
        "lift_f": 2.4, "lift_r": 2.2,
        "run_stride": 6.4, "run_lift": 4.5,
        "tail_pts": [
            [0.0, 0.8, -11.4],
            [0.0, -0.4, -15.8],
            [0.0, 1.4, -19.8],
            [0.0, 4.6, -22.2],
        ],
        "tail_r": [2.8, 3.8, 3.6, 2.2],
        "tail_wag_amp": 3.8,
    },
}


def apply_anatomy_sliders(base_cfg, head_scale=1.0, body_length=1.0, body_chub=1.0,
                          leg_length=1.0, muzzle_scale=1.0, ear_scale=1.0, tail_scale=1.0):
    """Agent-Adaptive Parametric Morphs: cleanly scale anatomy while preserving ground contact!"""
    sp = copy.deepcopy(base_cfg)

    # 1) Leg length shift: adjust vertical hip/shoulder height cleanly from ankle_y0
    ay = sp["ankle_y0"]
    old_leg_h = sp["sh_y"] - ay
    new_leg_h = max(4.2, old_leg_h * leg_length)
    dy_leg = new_leg_h - old_leg_h

    sp["sh_y"]    += dy_leg
    sp["hip_y"]   += dy_leg
    sp["chest_y"] += dy_leg
    sp["waist_y"] += dy_leg
    sp["rump_y"]  += dy_leg
    sp["head_y"]  += dy_leg
    sp["L1_f"] *= leg_length
    sp["L2_f"] *= leg_length
    sp["L1_r"] *= leg_length
    sp["L2_r"] *= leg_length
    sp["stride_f"] *= max(0.55, min(1.35, leg_length))
    sp["stride_r"] *= max(0.55, min(1.35, leg_length))
    sp["lift_f"]   *= max(0.60, min(1.30, leg_length))
    sp["lift_r"]   *= max(0.60, min(1.30, leg_length))

    # 2) Body length (Z wheelbase)
    sp["chest_z"] *= body_length
    sp["rump_z"]  *= body_length
    sp["sh_z"]    *= body_length
    sp["hip_z"]   *= body_length
    sp["head_z"]  *= body_length
    # Shift tail base along Z to remain attached to rump
    dz_rump = sp["rump_z"] - base_cfg["rump_z"]
    for pt in sp["tail_pts"]:
        pt[2] += dz_rump

    # 3) Body chubbiness (X/Y girth)
    for k in ("chest_r", "waist_r", "rump_r"):
        sp[k][0] *= body_chub
        sp[k][1] *= body_chub
    sp["sh_x"]  *= (0.5 + 0.5 * body_chub)
    sp["hip_x"] *= (0.5 + 0.5 * body_chub)

    # 4) Head scale
    sp["head_r"] = [v * head_scale for v in sp["head_r"]]
    sp["ear_x_base"] *= head_scale
    sp["ear_x_tip"]  *= head_scale
    sp["ear_y_base"] *= head_scale
    sp["ear_y_tip"]  = sp["ear_y_base"] + (sp["ear_y_tip"] - sp["ear_y_base"]) * ear_scale
    sp["ear_ra"] *= max(0.7, min(1.3, 0.5 + 0.5 * ear_scale))
    sp["ear_rb"] *= max(0.7, min(1.3, 0.5 + 0.5 * ear_scale))

    # 5) Muzzle scale (0.0 turns any rig into a flat mochi cat face!)
    if muzzle_scale <= 0.05:
        sp["muzzle_len"] = 0.0
        sp["muzzle_r"] = [0.0, 0.0, 0.0]
    else:
        if sp["muzzle_len"] <= 0.0:
            sp["muzzle_len"] = 4.6 * muzzle_scale
            sp["muzzle_r"] = [3.8 * muzzle_scale, 2.6 * muzzle_scale, 3.0 * muzzle_scale]
        else:
            sp["muzzle_len"] *= muzzle_scale
            sp["muzzle_r"] = [v * (0.4 + 0.6 * muzzle_scale) for v in sp["muzzle_r"]]

    # 6) Tail scale (around tail root pt[0])
    if len(sp["tail_pts"]) >= 2:
        root = sp["tail_pts"][0]
        for i in range(1, len(sp["tail_pts"])):
            sp["tail_pts"][i] = [
                root[0] + (sp["tail_pts"][i][0] - root[0]) * tail_scale,
                root[1] + (sp["tail_pts"][i][1] - root[1]) * tail_scale,
                root[2] + (sp["tail_pts"][i][2] - root[2]) * tail_scale,
            ]
        sp["tail_wag_amp"] *= max(0.5, min(1.5, tail_scale))

    return sp


def local_to_world(lx, ly, lz, yaw_rad):
    sy, cy = math.sin(yaw_rad), math.cos(yaw_rad)
    return lz * sy + lx * cy, ly, lz * cy - lx * sy


def solve_2bone_ik_yz(top, paw, L1, L2, bend_dir=-1.0):
    """Exact analytic 2-bone IK in sagittal (Y, Z) plane."""
    dy = paw[1] - top[1]
    dz = paw[2] - top[2]
    d = math.hypot(dy, dz)
    max_d = (L1 + L2) * 0.992
    min_d = abs(L1 - L2) + 0.5
    if d > max_d and d > 1e-5:
        sc = max_d / d
        dy *= sc
        dz *= sc
        paw = (paw[0], top[1] + dy, top[2] + dz)
        d = max_d
    elif d < min_d:
        d = min_d
    cos_a = max(-1.0, min(1.0, (L1 * L1 + d * d - L2 * L2) / (2.0 * L1 * d)))
    sin_a = math.sqrt(max(0.0, 1.0 - cos_a * cos_a))
    uy, uz = dy / d, dz / d
    py, pz = uz, -uy
    if pz * bend_dir < 0.0:
        py, pz = -py, -pz
    jy = top[1] + L1 * (uy * cos_a + py * sin_a)
    jz = top[2] + L1 * (uz * cos_a + pz * sin_a)
    jx = 0.5 * (top[0] + paw[0])
    return (jx, jy, jz), paw


class QuadPixelZCanvas:
    def __init__(self, cell=CELL, foot_y=51.0, pitch_sin=PITCH_SIN):
        self.w = cell
        self.h = cell
        self.cx = cell * 0.5
        self.foot_y = foot_y
        self.psin = pitch_sin
        self.pcos = math.sqrt(1.0 - pitch_sin * pitch_sin)
        self.zbuf = np.full((cell, cell), -1e9, dtype=np.float32)
        self.pbuf = np.zeros((cell, cell), dtype=np.int16)
        self.cbuf = np.zeros((cell, cell, 4), dtype=np.uint8)

    def project(self, wx, wy, wz):
        sx = self.cx + wx
        sy = self.foot_y - wy * self.pcos + wz * self.psin
        depth = wz * self.pcos + wy * self.psin
        return sx, sy, depth

    def draw_ellipsoid(self, c_local, rx, ry, rz, yaw_rad, pid, col, z_bias=0.0):
        if rx <= 0.1 or ry <= 0.1 or rz <= 0.1:
            return
        wx, wy, wz = local_to_world(c_local[0], c_local[1], c_local[2], yaw_rad)
        sx0, sy0, d0 = self.project(wx, wy, wz)
        rmax = max(rx, ry, rz) + 2.0
        x0 = max(1, int(math.floor(sx0 - rmax)))
        x1 = min(self.w - 2, int(math.ceil(sx0 + rmax)))
        y0 = max(1, int(math.floor(sy0 - rmax)))
        y1 = min(self.h - 2, int(math.ceil(sy0 + rmax)))
        if x0 > x1 or y0 > y1:
            return

        sy_w, cy_w = math.sin(yaw_rad), math.cos(yaw_rad)
        vx_l = -self.pcos * sy_w
        vy_l = self.psin
        vz_l = self.pcos * cy_w
        inv_rx2, inv_ry2, inv_rz2 = 1.0 / (rx * rx), 1.0 / (ry * ry), 1.0 / (rz * rz)
        A = vx_l * vx_l * inv_rx2 + vy_l * vy_l * inv_ry2 + vz_l * vz_l * inv_rz2

        xs = (np.arange(x0, x1 + 1, dtype=np.float32) + 0.5) - sx0
        ys = (np.arange(y0, y1 + 1, dtype=np.float32) + 0.5) - sy0
        dx_s, dy_s = np.meshgrid(xs, ys)
        dwx = dx_s
        dwy = -dy_s * self.pcos
        dwz = dy_s * self.psin
        ox = dwx * cy_w - dwz * sy_w
        oy = dwy
        oz = dwx * sy_w + dwz * cy_w
        B = 2.0 * (ox * vx_l * inv_rx2 + oy * vy_l * inv_ry2 + oz * vz_l * inv_rz2)
        C = ox * ox * inv_rx2 + oy * oy * inv_ry2 + oz * oz * inv_rz2 - 1.0
        disc = B * B - 4.0 * A * C
        hit = disc >= 0.0
        if not np.any(hit):
            return
        t_hit = np.zeros_like(disc)
        t_hit[hit] = (-B[hit] + np.sqrt(disc[hit])) / (2.0 * A)
        z_hit = d0 + t_hit + z_bias
        sub_z = self.zbuf[y0:y1 + 1, x0:x1 + 1]
        upd = hit & (z_hit > sub_z)
        if np.any(upd):
            sub_z[upd] = z_hit[upd]
            self.pbuf[y0:y1 + 1, x0:x1 + 1][upd] = pid
            self.cbuf[y0:y1 + 1, x0:x1 + 1][upd] = col

    def draw_capsule(self, pa, pb, ra, rb, yaw_rad, pid, col, z_bias=0.0, steps=12):
        for i in range(steps + 1):
            u = i / float(steps)
            px = pa[0] + (pb[0] - pa[0]) * u
            py = pa[1] + (pb[1] - pa[1]) * u
            pz = pa[2] + (pb[2] - pa[2]) * u
            r = ra + (rb - ra) * u
            self.draw_ellipsoid((px, py, pz), r, r, r, yaw_rad, pid, col, z_bias=z_bias)

    def finalize_pixel_art(self, dir_code_num, head_c, yaw_rad, outline_col=COL_OUTLINE, eye_col=COL_OUTLINE):
        mask = self.pbuf > 0
        nb = (
            np.roll(mask, 1, 0).astype(int) + np.roll(mask, -1, 0).astype(int)
            + np.roll(mask, 1, 1).astype(int) + np.roll(mask, -1, 1).astype(int)
        )
        spur = mask & (nb <= 1)
        self.pbuf[spur] = 0
        self.cbuf[spur] = 0
        self.zbuf[spur] = -1e9
        mask = self.pbuf > 0

        out = self.cbuf.copy()
        dil4 = (
            np.roll(mask, 1, 0) | np.roll(mask, -1, 0)
            | np.roll(mask, 1, 1) | np.roll(mask, -1, 1)
        )
        outer_ring = dil4 & (~mask)

        crease = np.zeros((self.h, self.w), dtype=bool)
        dz_thr = 2.6
        torso_pids = (PID_CHEST, PID_WAIST, PID_RUMP, PID_NECK)
        head_pids = (PID_HEAD, PID_MUZZLE)

        for dy, dx in ((0, 1), (1, 0), (0, -1), (-1, 0)):
            p_nb = np.roll(np.roll(self.pbuf, dy, axis=0), dx, axis=1)
            z_nb = np.roll(np.roll(self.zbuf, dy, axis=0), dx, axis=1)
            diff_part = mask & (p_nb > 0) & (p_nb != self.pbuf)
            smooth_torso = np.isin(self.pbuf, torso_pids) & np.isin(p_nb, torso_pids)
            smooth_head = np.isin(self.pbuf, head_pids) & np.isin(p_nb, head_pids)
            ear_head = (
                (np.isin(self.pbuf, (PID_R_EAR, PID_L_EAR)) & (p_nb == PID_HEAD))
                | ((self.pbuf == PID_HEAD) & np.isin(p_nb, (PID_R_EAR, PID_L_EAR)))
            )
            head_chin = (~np.isin(self.pbuf, head_pids)) & np.isin(p_nb, head_pids) & (z_nb > self.zbuf + 1.2)
            limb_sep = diff_part & (~smooth_torso) & (~smooth_head) & (~ear_head) & (z_nb > self.zbuf + dz_thr)
            ear_sep = ear_head & (z_nb > self.zbuf + 3.2)
            crease |= (head_chin | limb_sep | ear_sep)

        # Symmetric inner leg separation on S (Front) and N (Back)
        if dir_code_num in (0, 4):
            for pr_id, pl_id in ((PID_RF_LEG, PID_LF_LEG), (PID_RR_LEG, PID_LR_LEG)):
                rm = (self.pbuf == pr_id)
                seams = np.zeros((self.h, self.w), dtype=bool)
                for dx_l in (-1, 1):
                    nb_r = np.roll(rm, dx_l, axis=1)
                    nb_cr = np.roll(crease, dx_l, axis=1)
                    seams |= (self.pbuf == pl_id) & nb_r & (~crease) & (~nb_cr)
                crease |= seams

        # Crisp 1px front-vs-rear leg separation on E/SE/NE when limbs pass close
        front_legs = (self.pbuf == PID_RF_LEG) | (self.pbuf == PID_LF_LEG)
        rear_legs  = (self.pbuf == PID_RR_LEG) | (self.pbuf == PID_LR_LEG)
        for dy, dx in ((0, 1), (0, -1), (1, 0), (-1, 0)):
            nb_rear = np.roll(np.roll(rear_legs, dy, axis=0), dx, axis=1)
            nb_cr = np.roll(np.roll(crease, dy, axis=0), dx, axis=1)
            crease |= front_legs & nb_rear & (~crease) & (~nb_cr)

        dark_union = outer_ring | crease
        c_nb = np.zeros((self.h, self.w), dtype=int)
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                if dy == 0 and dx == 0:
                    continue
                c_nb += np.roll(np.roll(dark_union, dy, axis=0), dx, axis=1).astype(int)
        crease = crease & (c_nb >= 1)

        out[crease] = outline_col
        out[outer_ring] = outline_col

        # Head-anchored pixel eyes (front S, 3/4 SE, side E; strictly ZERO on back NE/N!)
        eye_map = {0: [(-4, 0), (3, 0)], 1: [(-1, 0), (5, -1)], 2: [(4, -1)]}
        eye_rel = eye_map.get(dir_code_num)
        if eye_rel:
            hwx, hwy, hwz = local_to_world(head_c[0], head_c[1], head_c[2], yaw_rad)
            hsx, hsy, _ = self.project(hwx, hwy, hwz)
            hcx, hcy = int(round(hsx - 0.5)), int(round(hsy - 0.5))
            for dx_e, dy_e in eye_rel:
                ix, iy = hcx + dx_e, hcy + dy_e
                if 2 <= ix < self.w - 3 and 2 <= iy < self.h - 3:
                    region = self.pbuf[iy:iy + 2, ix:ix + 2]
                    if np.all((region == PID_HEAD) | (region == PID_MUZZLE)):
                        out[iy:iy + 2, ix:ix + 2] = eye_col

        nose_map = {0: (0, 2), 1: (3, 1), 2: (7, 0)}
        if dir_code_num in nose_map:
            hwx, hwy, hwz = local_to_world(head_c[0], head_c[1], head_c[2], yaw_rad)
            hsx, hsy, _ = self.project(hwx, hwy, hwz)
            hcx, hcy = int(round(hsx - 0.5)), int(round(hsy - 0.5))
            nx, ny = hcx + nose_map[dir_code_num][0], hcy + nose_map[dir_code_num][1]
            if 2 <= nx < self.w - 3 and 2 <= ny < self.h - 2:
                if self.pbuf[ny, nx] in (PID_MUZZLE, PID_HEAD):
                    out[ny, nx] = eye_col
                    if dir_code_num == 0 and self.pbuf[ny, nx - 1] in (PID_MUZZLE, PID_HEAD):
                        out[ny, nx - 1] = eye_col

        return Image.fromarray(out, "RGBA")


def build_front_leg(side_sign, sp, top_y, fwd, lift, wrist_fold, is_idle=False):
    top = (side_sign * sp["sh_x"], top_y, sp["sh_z"])
    foot_x = side_sign * (sp["sh_x"] * (0.88 if not is_idle else 0.96))
    ay = sp["ankle_y0"]
    paw_y = ay + lift
    paw_z = sp["sh_z"] + fwd
    if wrist_fold <= 0.05:
        mid_y = 0.52 * top_y + 0.48 * paw_y
        mid_z = 0.52 * sp["sh_z"] + 0.48 * paw_z - 0.12
        joint = (0.5 * (top[0] + foot_x), mid_y, mid_z)
        paw = (foot_x, paw_y, paw_z)
        toe = (foot_x, max(ay - 0.15, paw_y - 0.15), paw_z + 1.5)
        return top, joint, paw, toe
    tucked_z = paw_z - 1.15 * wrist_fold
    tucked_y = paw_y + 0.30 * wrist_fold
    joint, paw = solve_2bone_ik_yz(top, (foot_x, tucked_y, tucked_z), sp["L1_f"], sp["L2_f"], bend_dir=+1.0)
    toe = (paw[0], max(ay, paw[1] - 0.7 * wrist_fold), paw[2] + 1.2 * (1.0 - 0.5 * wrist_fold))
    return top, joint, paw, toe


def build_hind_leg(side_sign, sp, top_y, fwd, lift, is_idle=False):
    top = (side_sign * sp["hip_x"], top_y, sp["hip_z"])
    foot_x = side_sign * (sp["hip_x"] * (0.88 if not is_idle else 0.96))
    ay = sp["ankle_y0"]
    paw_raw = (foot_x, ay + lift, sp["hip_z"] + fwd)
    joint, paw = solve_2bone_ik_yz(top, paw_raw, sp["L1_r"], sp["L2_r"], bend_dir=-1.0)
    toe = (paw[0], max(ay - 0.15, paw[1] - (0.4 if lift > 0.5 else 0.15)), paw[2] + 1.55)
    return top, joint, paw, toe


def build_quad_frame(sp, kind, f_idx, dir_code_num, yaw_deg, palette="semantic"):
    yaw_rad = math.radians(yaw_deg)
    ang = 2.0 * math.pi * (f_idx / 8.0)

    bob_front = bob_rear = head_bob = 0.0
    rf_fwd = lf_fwd = rr_fwd = lr_fwd = 0.0
    rf_lift = lf_lift = rr_lift = lr_lift = 0.0
    rf_fold = lf_fold = 0.0
    tail_bob_y = 0.0
    ear_perk = 0.0

    if kind == "idle":
        breath = 0.5 - 0.5 * math.cos(ang)
        bob_front = 0.55 * breath
        bob_rear  = 0.40 * breath
        head_bob  = 0.60 * breath
        tail_bob_y = 0.5 * math.cos(2.0 * ang)
        ear_perk = 0.35 * breath
        rf_fwd, lf_fwd = +0.6, -0.3
        rr_fwd, lr_fwd = -0.4, +0.4

    elif kind == "walk":
        fs = 0.60 if dir_code_num in (0, 4) else 1.0
        fl = 0.68 if dir_code_num in (0, 4) else 1.0
        stride_f = sp["stride_f"] * fs
        stride_r = sp["stride_r"] * fs
        lift_f = sp["lift_f"] * fl
        lift_r = sp["lift_r"] * fl

        # True 4-beat lateral walk: RR -> RF -> LR -> LF
        p_rr = (f_idx + 0) % 8
        p_rf = (f_idx + 6) % 8
        p_lr = (f_idx + 4) % 8
        p_lf = (f_idx + 2) % 8

        rr_fwd, rr_lift = stride_r * QUAD_WALK_FWD[p_rr], lift_r * QUAD_WALK_LIFT[p_rr]
        rf_fwd, rf_lift, rf_fold = stride_f * QUAD_WALK_FWD[p_rf], lift_f * QUAD_WALK_LIFT[p_rf], FRONT_WRIST_FOLD[p_rf]
        lr_fwd, lr_lift = stride_r * QUAD_WALK_FWD[p_lr], lift_r * QUAD_WALK_LIFT[p_lr]
        lf_fwd, lf_lift, lf_fold = stride_f * QUAD_WALK_FWD[p_lf], lift_f * QUAD_WALK_LIFT[p_lf], FRONT_WRIST_FOLD[p_lf]

        bob_front = 0.40 * math.sin(2.0 * ang)
        bob_rear  = 0.40 * math.sin(2.0 * ang - 0.6)
        head_bob  = 0.45 * math.sin(2.0 * ang + 0.2)
        tail_bob_y = 0.60 * math.sin(2.0 * ang - 0.8)
        ear_perk = 0.20 * math.sin(2.0 * ang - 0.3)

    elif kind == "run":
        fs = 0.58 if dir_code_num in (0, 4) else 1.0
        fl = 0.64 if dir_code_num in (0, 4) else 1.0
        stride_f = sp.get("run_stride", sp["stride_f"] * 1.15) * fs
        stride_r = sp.get("run_stride", sp["stride_r"] * 1.15) * fs
        lift_f = sp.get("run_lift", sp["lift_f"] * 1.6) * fl
        lift_r = sp.get("run_lift", sp["lift_r"] * 1.6) * fl

        p_rf = f_idx % 8
        p_lf = (f_idx + 1) % 8
        p_rr = f_idx % 8
        p_lr = (f_idx + 1) % 8

        rf_fwd, rf_lift, rf_fold = stride_f * QUAD_RUN_F_FWD[p_rf], lift_f * QUAD_RUN_F_LIFT[p_rf], QUAD_RUN_F_FOLD[p_rf]
        lf_fwd, lf_lift, lf_fold = stride_f * QUAD_RUN_F_FWD[p_lf], lift_f * QUAD_RUN_F_LIFT[p_lf], QUAD_RUN_F_FOLD[p_lf]
        rr_fwd, rr_lift = stride_r * QUAD_RUN_R_FWD[p_rr], lift_r * QUAD_RUN_R_LIFT[p_rr]
        lr_fwd, lr_lift = stride_r * QUAD_RUN_R_FWD[p_lr], lift_r * QUAD_RUN_R_LIFT[p_lr]

        bob_front = 1.35 * math.sin(ang - 0.6) + 0.45
        bob_rear  = 1.35 * math.sin(ang + 1.8) + 0.45
        head_bob  = 1.10 * math.sin(ang - 0.8) + 0.35
        tail_bob_y = 1.20 * math.sin(ang + 2.4)
        ear_perk = -0.55 * math.sin(ang - 0.5)

    chest_c = (0.0, sp["chest_y"] + bob_front, sp["chest_z"])
    waist_c = (0.0, sp["waist_y"] + 0.5 * (bob_front + bob_rear), sp["waist_z"])
    rump_c  = (0.0, sp["rump_y"]  + bob_rear, sp["rump_z"])

    head_c = (0.0, sp["head_y"] + head_bob, sp["head_z"])
    neck_a = (0.0, sp["chest_y"] + 1.2 + bob_front, sp["chest_z"] + 1.0)
    neck_b = (0.0, sp["head_y"] - 2.6 + head_bob, sp["head_z"] - 1.2)

    r_ear_a = (-sp["ear_x_base"], sp["head_y"] + sp["ear_y_base"] + head_bob, sp["head_z"] + sp["ear_z_base"])
    r_ear_b = (-sp["ear_x_tip"],  sp["head_y"] + sp["ear_y_tip"] + head_bob + ear_perk, sp["head_z"] + sp["ear_z_tip"])
    l_ear_a = (+sp["ear_x_base"], sp["head_y"] + sp["ear_y_base"] + head_bob, sp["head_z"] + sp["ear_z_base"])
    l_ear_b = (+sp["ear_x_tip"],  sp["head_y"] + sp["ear_y_tip"] + head_bob + ear_perk, sp["head_z"] + sp["ear_z_tip"])

    t_pts = []
    n_t = len(sp["tail_pts"])
    for idx, (bx, by, bz) in enumerate(sp["tail_pts"]):
        u = idx / float(max(1, n_t - 1))
        wag_x = sp["tail_wag_amp"] * (u ** 1.35) * math.sin(ang - 0.55 * u)
        sway_y = tail_bob_y * u
        sway_z = 0.75 * u * math.cos(2.0 * ang - 0.5 * u)
        t_pts.append((bx + wag_x, sp["rump_y"] + by + bob_rear + sway_y, bz + sway_z))

    is_idle = (kind == "idle")
    rf_top, rf_j, rf_paw, rf_toe = build_front_leg(-1.0, sp, sp["sh_y"] + bob_front, rf_fwd, rf_lift, rf_fold, is_idle)
    lf_top, lf_j, lf_paw, lf_toe = build_front_leg(+1.0, sp, sp["sh_y"] + bob_front, lf_fwd, lf_lift, lf_fold, is_idle)
    rr_top, rr_j, rr_paw, rr_toe = build_hind_leg (-1.0, sp, sp["hip_y"] + bob_rear, rr_fwd, rr_lift, is_idle)
    lr_top, lr_j, lr_paw, lr_toe = build_hind_leg (+1.0, sp, sp["hip_y"] + bob_rear, lr_fwd, lr_lift, is_idle)

    is_back = dir_code_num in (3, 4)
    pal = get_part_palette(palette, is_back)
    cv = QuadPixelZCanvas(CELL, sp["foot_y"], PITCH_SIN)
    cv.draw_ellipsoid(chest_c, *sp["chest_r"], yaw_rad, PID_CHEST, pal["chest"])
    cv.draw_ellipsoid(waist_c, *sp["waist_r"], yaw_rad, PID_WAIST, pal["waist"], z_bias=0.05)
    cv.draw_ellipsoid(rump_c,  *sp["rump_r"],  yaw_rad, PID_RUMP,  pal["rump"])
    cv.draw_capsule(neck_a, neck_b, 4.6, 4.2, yaw_rad, PID_NECK, pal["neck"], z_bias=0.06, steps=10)

    cv.draw_ellipsoid(head_c, *sp["head_r"], yaw_rad, PID_HEAD, pal["head"], z_bias=0.35)
    if sp["muzzle_len"] > 0.0:
        muzzle_c = (0.0, sp["head_y"] - 1.9 + head_bob, sp["head_z"] + sp["muzzle_len"])
        cv.draw_ellipsoid(muzzle_c, *sp["muzzle_r"], yaw_rad, PID_MUZZLE, pal["muzzle"], z_bias=0.38)
    cv.draw_capsule(r_ear_a, r_ear_b, sp["ear_ra"], sp["ear_rb"], yaw_rad, PID_R_EAR, pal["r_ear"], z_bias=0.25, steps=10)
    cv.draw_capsule(l_ear_a, l_ear_b, sp["ear_ra"], sp["ear_rb"], yaw_rad, PID_L_EAR, pal["l_ear"], z_bias=0.25, steps=10)

    for i in range(n_t - 1):
        cv.draw_capsule(t_pts[i], t_pts[i + 1], sp["tail_r"][i], sp["tail_r"][i + 1], yaw_rad, PID_TAIL, pal["tail"], z_bias=0.10 + 0.02 * i, steps=10)

    for (top, jnt, paw, toe, pid, col) in (
        (rf_top, rf_j, rf_paw, rf_toe, PID_RF_LEG, pal["rf_leg"]),
        (lf_top, lf_j, lf_paw, lf_toe, PID_LF_LEG, pal["lf_leg"]),
        (rr_top, rr_j, rr_paw, rr_toe, PID_RR_LEG, pal["rr_leg"]),
        (lr_top, lr_j, lr_paw, lr_toe, PID_LR_LEG, pal["lr_leg"]),
    ):
        is_rear = pid in (PID_RR_LEG, PID_LR_LEG)
        ra = sp["leg_ra_r"] if is_rear else sp["leg_ra_f"]
        rb = sp["leg_rb_r"] if is_rear else sp["leg_rb_f"]
        cv.draw_capsule(top, jnt, ra, rb, yaw_rad, pid, col, z_bias=0.14, steps=10)
        cv.draw_capsule(jnt, paw, rb, 1.9, yaw_rad, pid, col, z_bias=0.16, steps=10)
        cv.draw_capsule(paw, toe, 2.05, 1.85, yaw_rad, pid, col, z_bias=0.18, steps=6)

    return cv.finalize_pixel_art(dir_code_num, head_c, yaw_rad, outline_col=pal["outline"], eye_col=pal["eye"])


def export_species_bundle(species_name, sp, out_dir, palette="semantic"):
    """Export full 8-dir idle/walk/run PNG sheets + ref1_pose_SE.png + 5x canonical 2x4 cards."""
    os.makedirs(out_dir, exist_ok=True)
    card_dir = os.path.join(out_dir, "cards")
    os.makedirs(card_dir, exist_ok=True)

    gw, gh = NB3_GRID_2X4
    foot_cell = int(round(sp["foot_y"]))
    total_clips = 0

    se_idle = build_quad_frame(sp, "idle", 0, 1, 45.0, palette=palette)
    bg_col = (255, 255, 255, 255) if palette == "semantic" else (255, 0, 255, 255)
    c1 = Image.new("RGBA", (CELL, CELL), bg_col)
    c1.alpha_composite(se_idle, (0, 0))
    c1.convert("RGB").resize((512, 512), Image.NEAREST).save(os.path.join(out_dir, "ref1_pose_SE.png"))

    for kind in ("idle", "walk", "run"):
        canon_frames = {}
        for r_i in range(5):
            dnum, dcode, yaw = DIRS_8[r_i]
            frs = [build_quad_frame(sp, kind, f_i, dnum, yaw, palette=palette) for f_i in range(8)]
            canon_frames[dcode] = frs

            canvas = Image.new("RGBA", (gw, gh), bg_col)
            for f_i, im in enumerate(frs):
                arr = np.array(im)
                a = arr[:, :, 3] > 0
                if a[0, :].any() or a[-1, :].any() or a[:, 0].any() or a[:, -1].any():
                    total_clips += 1
                ys, xs = np.where(arr[:, :, 3] >= 180)
                if len(ys) == 0:
                    continue
                cr = arr[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
                fh, fw = cr.shape[:2]
                r_f, c_f = f_i // 4, f_i % 4
                tx = max(1, min(gw - 1 - fw, int(round(NB3_CENTERS_2X4[c_f] - 32 + int(xs.min())))))
                ty = max(1, min(gh - 1 - fh, int(round(NB3_ROW_BASE_Y_2X4[r_f] - foot_cell + int(ys.min())))))
                canvas.alpha_composite(Image.fromarray(cr, "RGBA"), (tx, ty))
            up = canvas.convert("RGB").resize((gw * 11, gh * 11), Image.NEAREST)
            up.save(os.path.join(card_dir, f"ref2_{kind}_{dcode}_2x4.png"))

        all_dirs = dict(canon_frames)
        all_dirs["NW"] = [im.transpose(Image.FLIP_LEFT_RIGHT) for im in canon_frames["NE"]]
        all_dirs["W"]  = [im.transpose(Image.FLIP_LEFT_RIGHT) for im in canon_frames["E"]]
        all_dirs["SW"] = [im.transpose(Image.FLIP_LEFT_RIGHT) for im in canon_frames["SE"]]

        sheet = Image.new("RGBA", (CELL * 8, CELL * 8), (0, 0, 0, 0))
        for r_i, (_, dcode, _) in enumerate(DIRS_8):
            for f_i, im in enumerate(all_dirs[dcode]):
                sheet.paste(im, (f_i * CELL, r_i * CELL))
        sheet.save(os.path.join(out_dir, f"{kind}.png"))
        print(f"[OK] {species_name:14s} / {kind:4s} ({palette}) -> 512x512 (clips={total_clips})")

    return total_clips


def register_studio_skeleton(skeleton_id, species_name, sp, label=None, palette="semantic"):
    """Register generated quadruped strips directly into sprite-action-studio resources/ & presets/."""
    res_dir = os.path.join(OUT_ROOT, "resources", skeleton_id)
    strips_root = os.path.join(res_dir, "strips")
    view_dir = os.path.join(res_dir, "3view")
    os.makedirs(view_dir, exist_ok=True)

    # Save 3-view (S, E, N)
    v3 = Image.new("RGBA", (CELL * 3, CELL), (0, 0, 0, 0))
    for i, (dnum, yaw) in enumerate([(0, 0.0), (2, 90.0), (4, 180.0)]):
        v3.paste(build_quad_frame(sp, "idle", 0, dnum, yaw, palette=palette), (i * CELL, 0))
    v3_path = os.path.join(view_dir, f"{skeleton_id}_3view_1x.png")
    v3.save(v3_path)

    dir_specs = [
        (0, "0", "front", "正面", False),
        (1, "45", "se", "斜前45°", False),
        (2, "90", "side", "侧面", False),
        (3, "135", "ne", "斜背135°", True),
        (4, "180", "back", "背面", True),
    ]
    kind_specs = [
        ("idle", "待机呼吸", 6),
        ("walk", "步行", 9),
        ("run", "奔跑", 12),
    ]

    actions = {}
    groups = {"core": [], "idle": [], "movement": [], "diagonal": [], "base": []}
    for kind, kind_zh, fps in kind_specs:
        kdir = os.path.join(strips_root, kind)
        os.makedirs(kdir, exist_ok=True)
        for dnum, deg_str, dir_key, dir_zh, is_back in dir_specs:
            yaw = float(deg_str)
            strip = Image.new("RGBA", (CELL * 8, CELL), (0, 0, 0, 0))
            for f_i in range(8):
                fr = build_quad_frame(sp, kind, f_i, dnum, yaw, palette=palette)
                strip.paste(fr, (f_i * CELL, 0))
            fname = f"{kind}-{deg_str}.png"
            strip.save(os.path.join(kdir, fname))

            if kind == "idle" and dir_key == "front":
                act_id = "stand_front"
            elif kind == "idle" and dir_key == "side":
                act_id = "idle_left"
            elif kind == "idle" and dir_key == "back":
                act_id = "stand_back"
            elif kind == "walk" and dir_key == "front":
                act_id = "walk_down"
            elif kind == "walk" and dir_key == "side":
                act_id = "walk_left"
            elif kind == "walk" and dir_key == "back":
                act_id = "walk_up"
            elif kind == "run" and dir_key == "side":
                act_id = "run_left"
            else:
                act_id = f"{kind}_{dir_key}"

            entry = {
                "label": f"{kind_zh}·{dir_zh}",
                "frame_count": 8,
                "fps": fps,
                "strip": f"{kind}/{fname}",
            }
            if is_back:
                entry["back"] = True
            actions[act_id] = entry
            groups["base"].append(act_id)
            if kind == "idle":
                groups["idle"].append(act_id)
            if dir_key in ("se", "ne"):
                groups["diagonal"].append(act_id)
            else:
                groups["movement"].append(act_id)

    groups["core"] = ["stand_front", "idle_left", "walk_down", "walk_left", "run_left"]
    preset = {
        "preset_id": skeleton_id,
        "name": skeleton_id,
        "label": label or f"64px 四足参数化语义素体（{sp['name']}）",
        "bundled_cache": f"resources/{skeleton_id}",
        "three_view": f"resources/{skeleton_id}/3view/{skeleton_id}_3view_1x.png",
        "default_ref_action": "idle_left",
        "foot_y": int(round(sp["foot_y"])),
        "species_preset": species_name,
        "style_desc": f"64px 2-Bone IK 四足语义色块素体（{sp['name']}：{sp['style_note']}；头耳天蓝 #66B8FF、正侧吻部亮黄 #FFE680、胸腰薄荷绿 #70D888、臀尾薰衣草紫 #C288FF、前腿粉红 #FF77CC、后腿钴蓝 #3D62D6；正侧面1px纯黑描边、背面1px亮红 #E60000 描边无眼）",
        "grid": {"cell_width": CELL, "cell_height": CELL, "cols": 8, "rows": 15},
        "groups": groups,
        "actions": actions,
        "aliases": {
            "idle": "idle_left",
            "idle_down": "stand_front",
            "idle_up": "stand_back",
            "walk": "walk_left",
            "run": "run_left",
        },
    }
    preset_path = os.path.join(OUT_ROOT, "presets", f"{skeleton_id}.json")
    os.makedirs(os.path.dirname(preset_path), exist_ok=True)
    with open(preset_path, "w", encoding="utf-8") as f:
        json.dump(preset, f, ensure_ascii=False, indent=2)
    print(f"[OK] Registered studio skeleton '{skeleton_id}' -> {preset_path} ({len(actions)} strips)")
    return preset_path


def update_catalog():
    cat_path = os.path.join(MAN_ROOT, "MANNEQUIN_CATALOG.json")
    if os.path.exists(cat_path):
        with open(cat_path, "r", encoding="utf-8") as f:
            cat = json.load(f)
    else:
        cat = {"perspectives": {}, "archetypes": {}}
    cat.setdefault("perspectives", {})
    cat.setdefault("archetypes", {})

    cat["perspectives"]["quad_iso8"] = {
        "label": "四足非人类等距 8 向 (Non-Human Quadruped Isometric 2:1 · V3 Parametric)",
        "dirs": [{"code": dc, "dirNum": dn, "yaw": yw} for dn, dc, yw in DIRS_8],
        "canonicalCount": 5,
        "framesPerCycle": 8,
        "recommendedWalkMs": 115,
    }
    cat["archetypes"]["quad_pet_64"] = {
        "id": "quad_pet_64",
        "name": "四足萌宠 / 灵兽（V3 参数化物种）",
        "enName": "Parametric Quadruped Pet (64×64)",
        "cell": 64,
        "footY": 51,
        "targetH": "31–44px (species-adaptive)",
        "ratio": "Parametric Species Morph (Agent CLI Tunable!)",
        "games": "Witchbrook · Stardew Valley · Pokémon · 仙侠灵宠/坐骑",
        "styleNote": "一套 CC0 真四足 4-Leg 2-Bone IK 引擎 + 4 大内置物种预设（cat_chibi / dog_shiba / teacup_piggy / fox_spirit），支持 Agent 实时调参（头/身长/胖瘦/腿长/吻部/耳/尾）适配任意四足生物",
        "nb3Grid": None,
        "nb3Grid2x4": list(NB3_GRID_2X4),
        "speciesPresets": {
            sid: {
                "name": cfg["name"],
                "enName": cfg["en_name"],
                "examples": cfg["examples"],
                "styleNote": cfg["style_note"],
                "dir": f"mannequins/quad_pet_64/{sid}/iso8",
            }
            for sid, cfg in SPECIES_PRESETS.items()
        },
    }

    with open(cat_path, "w", encoding="utf-8") as f:
        json.dump(cat, f, ensure_ascii=False, indent=2)
    print(f"[OK] Updated {cat_path}")


def main():
    parser = argparse.ArgumentParser(description="Parametric 2-Bone IK Quadruped Semantic Mannequin Generator")
    parser.add_argument("--preset", choices=list(SPECIES_PRESETS.keys()), default="dog_shiba",
                        help="Species preset (default: dog_shiba)")
    parser.add_argument("--name", default=None, help="Output species name (for custom Agent-adapted rigs)")
    parser.add_argument("--out-dir", default=None, help="Output directory for custom rig bundle (sheets + cards)")
    parser.add_argument("--palette", choices=["semantic", "greyscale"], default="semantic",
                        help="Color palette: semantic (studio 6-color + back red) or greyscale")
    parser.add_argument("--register-skeleton", default=None,
                        help="Register directly into studio presets/<id>.json & resources/<id>/strips/")
    parser.add_argument("--label", default=None, help="Display label when using --register-skeleton")
    parser.add_argument("--head-scale", type=float, default=1.0, help="Head size multiplier")
    parser.add_argument("--body-length", type=float, default=1.0, help="Body wheelbase length multiplier")
    parser.add_argument("--body-chub", type=float, default=1.0, help="Body roundness/girth multiplier")
    parser.add_argument("--leg-length", type=float, default=1.0, help="Leg length multiplier")
    parser.add_argument("--muzzle-scale", type=float, default=1.0, help="Muzzle length multiplier (0.0 = flat cat face)")
    parser.add_argument("--ear-scale", type=float, default=1.0, help="Ear height multiplier")
    parser.add_argument("--tail-scale", type=float, default=1.0, help="Tail length multiplier")
    args = parser.parse_args()

    sp = apply_anatomy_sliders(
        SPECIES_PRESETS[args.preset],
        head_scale=args.head_scale,
        body_length=args.body_length,
        body_chub=args.body_chub,
        leg_length=args.leg_length,
        muzzle_scale=args.muzzle_scale,
        ear_scale=args.ear_scale,
        tail_scale=args.tail_scale,
    )
    name = args.name or args.preset

    if args.register_skeleton:
        register_studio_skeleton(
            skeleton_id=args.register_skeleton,
            species_name=args.preset,
            sp=sp,
            label=args.label,
            palette=args.palette,
        )

    if args.out_dir or not args.register_skeleton:
        out_dir = args.out_dir or os.path.join(".", "outputs", "quad_rig", name)
        clips = export_species_bundle(name, sp, out_dir, palette=args.palette)
        meta = {
            "basePreset": args.preset,
            "name": name,
            "palette": args.palette,
            "sliders": {
                "headScale": args.head_scale,
                "bodyLength": args.body_length,
                "bodyChub": args.body_chub,
                "legLength": args.leg_length,
                "muzzleScale": args.muzzle_scale,
                "earScale": args.ear_scale,
                "tailScale": args.tail_scale,
            },
            "boundaryClips": clips,
            "nb3Grid2x4": list(NB3_GRID_2X4),
        }
        with open(os.path.join(out_dir, "rig_params.json"), "w", encoding="utf-8") as f:
            json.dump(meta, f, ensure_ascii=False, indent=2)
        print(f"CUSTOM RIG READY -> {out_dir} (clips={clips})")


if __name__ == "__main__":
    main()
