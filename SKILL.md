---
name: hairline-assessment
description: 由发缘点到眉间点的距离除以面长（R）量化发际线高度：可直接吃照片，先做光照归一化、再解算头部姿态消除角度/透视，最后分档并独立核验，同时给密度与毛干直径评分。适用于发际线高度、上庭比例、额头偏高、发量稀疏的量化判断与 Norwood/Sinclair 分期的比例依据。不用于医学诊断或治疗建议，也不能仅凭发际线位置判断女性弥漫型稀疏。
---

# 发际线高度与头部比例计算（hairline-assessment）

一切数值必须由脚本产出。模型不得目测比例、不得凭印象分档，也不得在门禁未通过时给出档位。

## Core Rules

1. **Never estimate by eye.** R 值、档位、密度、姿态角，一律来自 `scripts/`，引用其 JSON 原文。
2. **照片必须先归一化再测量。** 原图不许直接判发缘：`photo.py normalize` → `probe` → `pose`，顺序不可颠倒。
3. **角度由数学消除，不靠"看着正"。** 像素直测在低头 40° 时可偏 −3.7%；`pose` 校正后残差约 −0.6%。必须报告 `pose_deg` 与 `reprojection_rms_px`。
4. **门禁不过就拒绝。** `pose.py` 返回 `passed: false`（退出码 1）时，只能说"这张拍不了，请重拍"，不得降级给出"大概几档"。
5. **R 不是诊断。** 只描述发际线位置，不给用药、植发、疗程建议；医疗判断转交皮肤科医生。
6. **疆域边界。** 女性弥漫型、顶部稀疏不能只用 R 判断，须补 `density` 与 `miniaturize`；不处理非头皮测量、不做全自动人脸检测。

## Workflow

### A. 有照片（推荐）
1. 光照归一化（消除色温与曝光差异，输出诊断）：
   ```bash
   python3 scripts/photo.py normalize --image face.jpg --out face_norm.png
   ```
2. 定位发缘 y 坐标（在给定竖直窗口内找"头发→皮肤"跃变；`confidence < 0.35` 视为未定位）：
   ```bash
   python3 scripts/photo.py probe --image face_norm.png --x 600 --y-range 120,520
   ```
3. 标注 7 个点，把 `probe` 得到的 trichion 用进去（其余 6 点需确定；标注协议见 `references/photo-protocol.md`），写 `points.json`。
4. 姿态解算 + 角度校正 + 门禁：
   ```bash
   python3 scripts/photo.py pose --points points.json
   ```
   通过则取 `corrected.ratio` 与 `corrected.face_length_mm`。
5. 落档（把上一步的 `trichion_to_glabella_mm` / `face_length_mm` 喂进来）：
   ```bash
   python3 scripts/hairline_check.py classify --trichion-to-glabella 71.4 --face-length 206.5
   ```
6. 需要时补并发证据：`density`、`miniaturize`；用户声称档位时用 `verify` 核验。

### B. 只有尺子数据（无照片）
直接 `hairline_check.py classify --trichion-to-glabella D --face-length L`（同单位即可）。

### C. 拍的是屏幕/打印件（有透视）
先用四点单应拉正，再走 A：
```bash
python3 scripts/photo.py rectify --image shot.jpg --out flat.png \
  --quad 120,80,980,95,1000,1180,105,1160 --width 1200 --height 1600
```

### D. 网页工作台（给人用，不是给模型）
`hairline-lab.html` 是同一套算法的单文件网页版：拖照片 → 自动识别或手动点选 7 点 → 直接出 R、档位、姿态角、门禁。离线可用（手动路径），全部计算在本机。模型不需要调用它，但可以向用户推荐。

### E. 自检（改脚本后必跑）
```bash
python3 scripts/photo.py selftest          # 5 例：姿态校正 / 光照鲁棒 / 发缘探测
python3 scripts/hairline_check.py selftest # 10 例：分档 / 核验 / 边界
```

## Output Standards

- 必须引用脚本的**真实 JSON**；跑不了就明说，不许编造。
- **三类结论分开写：** 测量（D、L、R、姿态角、RMS）／分档裁决（band + 分期）／并发证据（密度、直径差异）。
- **必须报三个诊断：** `pose_deg`（yaw/pitch/roll）、`reprojection_rms_px`、`normalize` 的 `gains` 与 `clipped_*_pct`。
- **必须报误差预算：** 姿态校正残差约 ±0.6%（合成验证）；`naive_pixel_ratio` 与 `corrected.ratio` 的差值就是这次拍摄的角度代价。
- **必须声明局限：** 不做自动找点；大角度、遮挡、镜面高光、强逆光下即使门禁通过也要注明置信度下降。

## Prohibited Behavior

- 不跑脚本就给 R 值、档位或姿态角。
- 门禁失败（`passed: false` / 退出码 1）时仍给档位，或把 `naive_pixel_ratio` 当结论。
- 跳过 `normalize` 直接在原图上调 `probe`（色偏会让"头发→皮肤"跃变方向翻转）。
- 把比例分档写成医学诊断，或给出治疗/用药/疗程建议。
- 核验被驳回时改写成"基本符合""大致正常"。
