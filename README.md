# hairline-assessment

> **一个把"发际线高不高"变成可复算数字的 Skill。**
> R = 发缘点到眉间点的距离 ÷ 面长（发缘点→颏下点），与古典「三庭」基准 1/3 比较后分档；
> 可直接读照片，用三维几何消除拍摄角度、用归一化消除光线差异，并对任何声称的档位做独立核验。

<p align="left">
  <img src="docs/poster.png" alt="海报" width="420">
</p>

> 仓库地址：`<把这一行换成你的 GitHub 链接，例如 https://github.com/<you>/hairline-assessment>`
> 本文档同时说明：**它是什么（Skill 而非 Agent）、凭什么可信（误差预算与自检）、以及它明确不做的事。**

---

## 这是什么：Skill，不是 Agent

| | Agent | 本仓库（Skill） |
|---|---|---|
| 本质 | 运行中的系统：模型 + 目标 + 工具 + 记忆 + 循环 | 静态知识包 + 确定性脚本 |
| 有状态吗 | 有（上下文、迭代历史） | 没有；装一次，反复被调用 |
| 谁写 | 系统设计者（提示词、工具表、权限） | 领域专家（工作流、脚本、参考） |
| 职责 | **决定**什么时候用、用哪个、结果可不可信 | **规定**这类事该怎么做、判据是什么 |

一句话分工：**决策在 agent，方法在 skill**。

所以本仓库不含"会自己做判断的模型"，它提供的是：
1. 一份 `SKILL.md`：纪律、工作流、输出标准、红线（agent 加载它）；
2. 两个确定性脚本：所有数值都由脚本产出，模型不得口算；
3. 两份协议文档：测量点与拍摄条件怎么定；
4. 一个网页工作台：人也能直接上手。

Agent 侧如何接入（本仓库对应的是 DeepSeek Harness / 兼容 `SKILL.md` 约定的宿主）：

```
<技能根目录>/hairline-assessment/
├── SKILL.md            ← 发现入口（frontmatter: name / description）
├── scripts/            ← 被 agent 调用的确定性操作
└── references/         ← 按需读取的长文，不进初始上下文
```

装好后，宿主会把 `name + description` 放进会话技能目录；模型在任务匹配时加载正文，然后按工作流调脚本。
**目录里只有摘要，正文按需加载**——这也是为什么长文档都放在 `references/`。

---

## 它解决什么问题

"额头大不大 / 发量少不少"通常靠肉眼，结论无法复现、也无法反驳。这个 skill 把它变成一个**可重算的比值**：

```
R = D / L      D: 发缘点 → 眉间点      L: 发缘点 → 颏下点
```

三庭等分时 R ≈ 1/3。R 越大，发缘线越靠后。

| R | 档位 | 直观表现 | 大致对应分期 |
|---|---|---|---|
| ≤ 0.34 | 正常 | 三庭均衡 | Norwood I |
| 0.34 – 0.37 | 临界偏高 | 额头偏高，额角初退 | Norwood II |
| 0.37 – 0.42 | 轻中度后退 | M 型明显，前缘后移 1–1.5 cm | Norwood III / Sinclair 早期 |
| 0.42 – 0.47 | 中度后退 | 前额后退明显，顶部开始稀疏 | Norwood IV–V |
| > 0.47 | 重度后退 | 前额与顶部连片 | Norwood VI–VII |

**0.37 是"开始算后退"的经验起点**：面长 18 cm 时，约等于从三庭基准退了 0.7 cm。

---

## 怎么用

### 1) 网页工作台（给人用，零依赖）

双击 `web/index.html`：

1. 拖入一张**正脸照**（头发后梳、光线均匀）；
2. 点「自动识别（需联网）」自动定位七个点，或点「手动点选 7 点」按提示点七下（**完全离线**）；
3. 右侧直接出：R、档位、分期、姿态角、重投影 RMS、门禁裁决，可复制 JSON。

> 自动识别用 MediaPipe FaceLandmarker（首次加载约 3 MB，来自 CDN）；离线或加载失败时手动点选永远可用。
> 照片只在本机 Canvas 里运算，不上传。

### 2) 命令行（给 agent / 批处理）

```bash
# 只有尺子数据
python3 scripts/hairline_check.py classify --trichion-to-glabella 7.6 --face-length 18

# 有照片：先归一化，再找发缘
python3 scripts/photo.py normalize --image face.jpg --out face_norm.png
python3 scripts/photo.py probe --image face_norm.png --x 600 --y-range 120,520

# 七点标注后解姿态、消角度、出三维比值
python3 scripts/photo.py pose --points points.json

# 最后落档 + 核验
python3 scripts/hairline_check.py classify --trichion-to-glabella 71.4 --face-length 206.5
python3 scripts/hairline_check.py verify --trichion-to-glabella 7.6 --face-length 18 --claim-band moderate
```

`points.json` 形状见 [`references/photo-protocol.md`](references/photo-protocol.md)。
退出码语义：`0` 成功/接受 · `1` 核验驳回或门禁不过 · `2` 输入非法。

### 3) 装成 skill

```bash
# 用户级（所有会话可见）
cp -r . ~/.dsh/skills/hairline-assessment
# 或项目级
cp -r . <项目>/.dsh/skills/hairline-assessment
```

Windows 上放到 `%USERPROFILE%\.dsh\skills\hairline-assessment\`。新增/改名会在**下一个模型步骤**自动进目录，无需重启。

---

## 算法：角度与光线分别怎么被消掉

```
照片 ──► 光照归一化 ──► 七点标注(自动/手动) ──► 位姿解算 ──► 前平面反投影 ──► 三维 D、L ──► R ──► 分档
         Shades-of-Gray    DLT + GN 精修        像素→三维        距离，不是像素
```

**光线**：Shades-of-Gray(p=6) 估光源色度 → 通道增益 → 分位数拉伸。发缘判据不用亮度阈值，而用
「亮度跃升 + 色度跳变 + 纹理能量下降」**三项同号**，色偏对三项不等量影响，方向不翻。

**角度**：七个标准脸模 3D 点 + 图像点做 DLT 求位姿，按 `det` 定符号后正交化，再用阻尼高斯-牛顿在 SE(3) 上精修（合成数据 RMS ≈ 0.3 px）。
每个点沿视线**反投影到各自深度的前平面**得到三维坐标，最后算**三维距离**。
> 特意不用"交会中矢面 x=0"：正对拍摄时该面是掠射面，交会误差放大一个量级（实测低头 12° 就把比值放大到 0.74）。

**焦距**：从七个点自标定（重投影最小），不需要用户填 EXIF。

---

## 凭什么可信：误差预算

合成真值 R = 0.3457，含 0.35 px 标注噪声：

| 姿态 | 像素直测误差 | 姿态校正后误差 |
|---|---|---|
| 正对 | −1.72% | **−0.52%** |
| 低头 10° | −2.71% | −0.52% |
| 低头 20° | −3.47% | −0.54% |
| 低头 40° | −2.91% | −0.62% |
| 偏航 25° | −1.55% | −0.58% |
| 偏航 35° | −1.42% | −0.61% |

**深度先验敏感度**：脸模 0.00% ／ 全零平面 −1.25% ／ 整体平移 ±10 mm **±0.03%**
→ 相对深度剖面重要，绝对深度无关。

**光照**：同一场景在 3200 K 与 8000 K 两种色温、不同照度梯度下，发缘边界都定位到同一行。

完整原始输出见 [`docs/evidence.md`](docs/evidence.md)。

---

## 先验与自检（改代码后必跑）

```bash
python3 scripts/photo.py selftest          # 5 例：姿态校正 / 光照鲁棒 / 发缘探测
python3 scripts/hairline_check.py selftest # 10 例：分档 / 核验 / 边界
```

期望：`"passed": 5, "failed": 0` 与 `"passed": 10, "failed": 0`。

网页版同样自带自检：打开 `web/index.html?selftest=1`，应显示 `SELFTEST PASS passed=8/8`。

---

## 门禁（不过就拒绝出档）

| 判据 | 阈值 | 理由 |
|---|---|---|
| 重投影 RMS | ≤ 6 px | 超了说明点标错或镜头畸变未校正 |
| pitch | ≤ 15° | 竖直压缩 + 发缘易被遮挡 |
| yaw | ≤ 30° | 远侧内眦 / 鼻尖不可信 |

门禁失败时脚本返回 `passed: false`、退出码 1，**按协议必须拒绝给档位**，而不是给一个"大概几档"。

---

## 明确不做的事

- **不做全自动找点**：本仓库不含人脸检测器，七个点来自模型看图标注 / 人工标注 / 外部检测器导出。
  理由：在纯 NumPy/Pillow 环境里自研检测器的失败率高于人眼，而错点会以"看起来合理的数字"污染结论——**宁可要求标注，也不允许猜**。
  （网页版的自动识别走 MediaPipe，属可选增强，失败即降级到手动。）
- **不做医学诊断**：只输出外观比例；不涉及脱发成因、用药、植发、疗程。医疗判断请交皮肤科医生。
- **不处理疆域外任务**：女性弥漫型稀疏、顶部稀疏不能靠 R 判断（需密度与毛干直径证据）；不做非头皮测量。
- **不承诺分期等价**：Norwood / Ludwig / Sinclair / BASP 都是照片学尺度，R 分档只是其**比例化近似**。

---

## 目录结构

```
hairline-assessment/
├── SKILL.md                     # skill 入口：纪律 / 工作流 / 输出标准 / 红线
├── scripts/
│   ├── hairline_check.py        # 分档、核验、密度、毛干直径（纯标准库）
│   └── photo.py                 # 归一化、发缘探测、姿态解算、透视矫正
├── references/
│   ├── measurement-protocol.md  # 标志点定义、照片条件、参考区间
│   └── photo-protocol.md        # 拍摄与标注协议、误差预算、门禁
├── web/
│   └── index.html               # 单文件网页工作台（离线可用）
└── docs/
    ├── evidence.md              # 自检输出与误差预算原始数据
    ├── poster.pdf               # A4 竖版说明海报（矢量）
    └── poster.png               # 同名位图（384 dpi）
```

## 环境要求

- Python 3.10+
- `photo.py`：`pip install numpy pillow`
- `hairline_check.py`：**零第三方依赖**，只用标准库

缺依赖时 `photo.py` 不会抛栈，而是打印一条 JSON（`fix` 字段给出安装命令）并以退出码 2 结束；
`run-selftest.cmd` 会先探测依赖再决定跑哪些用例。

---

## 免责声明

本项目输出的是**外观比例指标**，不是医学诊断，也不构成治疗建议。
分期系统为照片学尺度，R 分档仅为其比例化近似；测量结果的可靠性取决于标注质量与拍摄条件。

## License

MIT — 见 [LICENSE](LICENSE)。
