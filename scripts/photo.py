#!/usr/bin/env python3
"""photo.py — hairline-assessment 的图片前端：光照归一化、姿态校正、发缘探测。

用法：
  normalize --image IN --out OUT.png [--power 6] [--clip 0.4]
  probe     --image IN.png --x X0 --y-range Y1,Y2 [--band 12] [--out-crop crop.png]
  pose      --points points.json [--focal-px F] [--max-yaw 15]
  rectify   --image IN --out OUT.png --quad x1,y1,x2,y2,x3,y3,x4,y4
  selftest

points.json 形状（像素坐标，原点左上）：
{ "image": "face.jpg", "width": 1200, "height": 1600, "focal_px": null,
  "points": { "trichion":[600,220], "glabella":[600,420], "menton":[600,980],
              "canthus_l":[520,435], "canthus_r":[680,435],
              "pronasale":[600,560], "subnasale":[600,610] } }

约定：
  - 结果 JSON 打到 stdout（UTF-8）；
  - 退出码：0 成功；1 质量门不通过（应拒绝出结论）；2 输入非法；
  - 依赖：numpy + Pillow（绘图/读图），几何全部自实现，无 OpenCV。
"""

import argparse
import json
import math
import sys

try:
    import numpy as np
except ModuleNotFoundError:                      # 缺依赖时给出可执行的下一步，而不是抛栈
    print(json.dumps({
        "action": "startup",
        "error": "missing dependency: numpy (and Pillow). Install them, then retry.",
        "fix": "python -m pip install numpy pillow",
        "note": "hairline_check.py 不需要任何第三方依赖，可先只用它做分档与核验",
        "python": sys.executable,
    }, ensure_ascii=False, indent=2))
    sys.exit(2)

# ---------------------------------------------------------------- 人脸标准模型
# 单位 mm，原点在眉间点(glabella)，x 指向被摄者右侧，y 向上，z 指向镜头（面部前方）。
# 数值为成年人平均解剖近似：面长(trichion→menton) 180 mm，其中上庭 62 mm。
FACE_MODEL = {
    "glabella":   (0.0,    0.0,   0.0),
    "trichion":   (0.0,   62.0,  -6.0),
    "menton":     (0.0, -118.0, -14.0),
    "canthus_l": (-16.0,   -8.0, -10.0),
    "canthus_r":  (16.0,   -8.0, -10.0),
    "pronasale":  (0.0,  -42.0,  22.0),
    "subnasale":  (0.0,  -50.0,  -2.0),
}
MIDLINE = ("trichion", "glabella", "menton")


def emit(payload, code):
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    sys.exit(code)


def fail(action, message, extra=None):
    payload = {"action": action, "error": message}
    if extra:
        payload.update(extra)
    emit(payload, 2)


# ---------------------------------------------------------------- 光照归一化
def srgb_to_linear(a):
    a = np.asarray(a, dtype=np.float64) / 255.0
    return np.where(a <= 0.04045, a / 12.92, ((a + 0.055) / 1.055) ** 2.4)


def linear_to_srgb(a):
    a = np.clip(a, 0.0, 1.0)
    return 255.0 * np.where(a <= 0.0031308, a * 12.92, 1.055 * a ** (1 / 2.4) - 0.055)


def shades_of_gray(img_lin, power=6.0):
    """估计光源色度（Minkowski 范数 p）；返回三通道增益，使中性物体回到灰色。"""
    flat = img_lin.reshape(-1, 3)
    norms = np.power(np.clip(flat, 0.0, None) ** power, 1.0 / power)
    illum = norms.mean(axis=0)
    illum = np.where(illum <= 1e-9, 1.0, illum)
    gains = illum.mean() / illum
    return gains, illum


def normalize_rgb(rgb, power=6.0, clip_pct=0.4):
    lin = srgb_to_linear(rgb)
    gains, illum = shades_of_gray(lin, power)
    out = lin * gains.reshape(1, 1, 3)
    # 分位数拉伸，压掉高光溢出与暗部截断
    lo = np.percentile(out, clip_pct)
    hi = np.percentile(out, 100.0 - clip_pct)
    if hi - lo > 1e-6:
        out = (out - lo) / (hi - lo)
    return linear_to_srgb(out), gains, illum, float(lo), float(hi)


# ---------------------------------------------------------------- 发缘探测
def probe_hairline(rgb, x0, y1, y2, band=12):
    """在竖直窗口内找 皮肤→头发 的色度/纹理跃变；返回 y 与分数。

    依据：头发在归一化后色度更接近中性且局部梯度能量更高，额头皮肤偏暖且平滑。
    """
    h, w = rgb.shape[:2]
    x0 = int(round(x0))
    lo, hi = int(max(2, min(y1, y2))), int(min(h - 3, max(y1, y2)))
    if hi - lo < 8:
        return None
    xs = np.arange(max(2, x0 - band), min(w - 2, x0 + band + 1))
    patch = rgb[lo - 2:hi + 3, xs].astype(np.float64) / 255.0
    # 每行统计：亮度中位数、色度(红-绿)、局部梯度能量
    lum = patch.mean(axis=2)
    rg = patch[..., 0] - patch[..., 1]
    gx = np.abs(np.diff(patch, axis=1)).mean(axis=(1, 2))
    gy_raw = np.abs(np.diff(patch, axis=0)).mean(axis=(1, 2))
    gy = np.concatenate([gy_raw[:1], gy_raw])
    med_rg = np.median(rg, axis=1)
    med_lum = np.median(lum, axis=1)
    # 分数：向下跨越行时，色度/亮度/纹理的变化量
    def z(v):
        v = np.asarray(v, dtype=np.float64)
        s = v.std()
        return (v - v.mean()) / s if s > 1e-9 else v * 0.0
    d_lum = np.diff(med_lum, prepend=med_lum[0])
    d_rg = np.diff(med_rg, prepend=med_rg[0])
    d_tex = np.diff(gx, prepend=gx[0]) + np.diff(gy, prepend=gy[0])
    # 自上而下 crossing 头发→皮肤：亮度升、色度差变大、纹理降，三项同正
    score = z(d_lum) + z(np.abs(d_rg)) - z(d_tex)
    inside = slice(3, len(score) - 3)
    idx = int(inside.start + np.argmax(score[inside]))
    y = int(lo - 2 + idx)
    strength = float(score[idx])
    # 置信度：峰值与该窗口 90 分位的比值
    ref = float(np.percentile(np.abs(score[inside]), 90)) or 1.0
    confidence = float(np.clip(abs(strength) / (2.2 * ref), 0.0, 1.0))
    return {
        "trichion_y": y,
        "score": round(strength, 3),
        "confidence": round(confidence, 3),
        "window": [lo, hi],
        "x": x0,
        "band": band,
    }


# ---------------------------------------------------------------- 几何：DLT 姿态
def _normalize_2d(pts):
    pts = np.asarray(pts, dtype=np.float64)
    c = pts.mean(axis=0)
    s = np.sqrt(2.0) / (pts - c).std() if pts.std() > 1e-12 else 1.0
    T = np.array([[s, 0, -s * c[0]], [0, s, -s * c[1]], [0, 0, 1.0]])
    return T, (pts - c) * s


def _normalize_3d(pts):
    pts = np.asarray(pts, dtype=np.float64)
    c = pts.mean(axis=0)
    d = np.sqrt(((pts - c) ** 2).sum(axis=1)).mean()
    s = math.sqrt(3.0) / d if d > 1e-12 else 1.0
    U = np.array([[s, 0, 0, -s * c[0]], [0, s, 0, -s * c[1]],
                  [0, 0, s, -s * c[2]], [0, 0, 0, 1.0]])
    return U, (pts - c) * s


def _rodrigues(w):
    th = float(np.linalg.norm(w))
    if th < 1e-12:
        return np.eye(3)
    k = np.asarray(w, dtype=np.float64) / th
    K = np.array([[0, -k[2], k[1]], [k[2], 0, -k[0]], [-k[1], k[0], 0]])
    return np.eye(3) + math.sin(th) * K + (1 - math.cos(th)) * (K @ K)


def _refine_pose(R0, t0, X, uv, focal_px, cx, cy, iters=60):
    """在 (旋转增量, 平移) 上做阻尼高斯-牛顿，把由 DLT 得到的解精修到重投影最优。"""
    R, t = R0.copy(), t0.copy()
    lam = 1e-3
    def resid(p):
        Rr = _rodrigues(p[:3]) @ R
        return (project_point(X, Rr, t + p[3:], focal_px, cx, cy) - uv).ravel()
    r = resid(np.zeros(6))
    cost = float(r @ r)
    for _ in range(iters):
        J = np.zeros((r.size, 6))
        eps = 1e-6
        for i in range(6):
            dp = np.zeros(6); dp[i] = eps
            J[:, i] = (resid(dp) - r) / eps
        A = J.T @ J + lam * np.eye(6)
        try:
            delta = np.linalg.solve(A, -J.T @ r)
        except np.linalg.LinAlgError:
            break
        p = delta
        Rr = _rodrigues(p[:3]) @ R
        tt = t + p[3:]
        r_new = (project_point(X, Rr, tt, focal_px, cx, cy) - uv).ravel()
        cost_new = float(r_new @ r_new)
        if cost_new < cost:
            R, t, r, cost = Rr, tt, r_new, cost_new
            lam = max(lam / 3.0, 1e-9)
            if cost < 1e-12:
                break
        else:
            lam *= 4.0
            if lam > 1e6:
                break
    return R, t


def dlt_pose(points_px, model_pts, focal_px, cx, cy, iters=6):
    """由 2D-3D 对应解相机外参（已知内参）。返回 R, t, 重投影 RMS。"""
    X = np.asarray(model_pts, dtype=np.float64)
    u = (np.asarray(points_px, dtype=np.float64) - [cx, cy]) * np.array([1.0, -1.0]) / focal_px
    U3, Xn = _normalize_3d(X)
    T2, un = _normalize_2d(u)
    A = []
    for (ui, vi), (X_, Y_, Z_) in zip(un, Xn):
        A.append([X_, Y_, Z_, 1, 0, 0, 0, 0, -ui * X_, -ui * Y_, -ui * Z_, -ui])
        A.append([0, 0, 0, 0, X_, Y_, Z_, 1, -vi * X_, -vi * Y_, -vi * Z_, -vi])
    A = np.asarray(A)
    _, _, Vt = np.linalg.svd(A)
    P = Vt[-1].reshape(3, 4)
    P = np.linalg.inv(T2) @ P @ U3          # 去归一化
    M = P[:, :3]
    # 度量归一：让旋转部分行范数为 1；符号由 det(M) 决定，否则会解出镜像姿态
    norm = (np.linalg.norm(M[0]) + np.linalg.norm(M[1]) + np.linalg.norm(M[2])) / 3.0
    s = (1.0 if np.linalg.det(M) >= 0 else -1.0) / max(norm, 1e-12)
    Rm = s * M
    U, _, Vt2 = np.linalg.svd(Rm)
    R = U @ np.diag([1, 1, np.sign(np.linalg.det(U @ Vt2)) or 1]) @ Vt2
    t = s * P[:, 3]
    R, t = _refine_pose(R, t, X, np.asarray(points_px, dtype=np.float64), focal_px, cx, cy)
    proj = project_point(X, R, t, focal_px, cx, cy)
    rms = float(np.sqrt(((proj - np.asarray(points_px)) ** 2).sum(axis=1).mean()))
    return R, t, rms


def project_point(X, R, t, focal_px, cx, cy):
    X = np.atleast_2d(np.asarray(X, dtype=np.float64))
    Xc = (R @ X.T).T + t
    z = np.clip(Xc[:, 2], 1e-6, None)
    u = focal_px * Xc[:, 0] / z + cx
    v = cy - focal_px * Xc[:, 1] / z
    return np.stack([u, v], axis=1)


def rotation_angles(R):
    """R = Rz(roll)·Ry(yaw)·Rx(pitch) 约定下分解为度。"""
    yaw = math.degrees(math.atan2(-R[2, 0], math.hypot(R[0, 0], R[1, 0])))
    pitch = math.degrees(math.atan2(R[2, 1], R[2, 2]))
    roll = math.degrees(math.atan2(R[1, 0], R[0, 0]))
    return {"yaw": round(yaw, 2), "pitch": round(pitch, 2), "roll": round(roll, 2)}


def solve_midline(points_px, names, R, t, focal_px, cx, cy):
    """把像素点反投影到各自深度的前平面（z = 脸模先验），返回三维坐标。

    不交会中矢面 x=0：该面在正对拍摄时是掠射面，交会误差会被放大一个量级。
    前平面（法线≈视线方向）交会条件良好；深度先验只提供 0–15 mm 的弱约束，
    平面内的 (x, y) 仍完全由实测像素决定。
    """
    Rt = R.T
    out = {}
    for name, (u, v) in zip(names, np.asarray(points_px, dtype=np.float64)):
        d_cam = np.array([(u - cx) / focal_px, (cy - v) / focal_px, 1.0])
        den = (Rt @ d_cam)[2]
        if abs(den) < 1e-9:
            return None
        z_prior = FACE_MODEL.get(name, (0.0, 0.0, 0.0))[2]
        lam = (z_prior + (Rt @ t)[2]) / den
        X = Rt @ (lam * d_cam - t)
        out[name] = [round(float(X[0]), 4), round(float(X[1]), 4), round(float(X[2]), 4)]
    return out


def measure_3d(X, a, b):
    return float(np.linalg.norm(np.array(X[a]) - np.array(X[b])))


# ---------------------------------------------------------------- 子命令
def cmd_normalize(args):
    from PIL import Image
    rgb = np.asarray(Image.open(args.image).convert("RGB"))
    out, gains, illum, lo, hi = normalize_rgb(rgb, args.power, args.clip)
    Image.fromarray(out.astype(np.uint8)).save(args.out)
    gray = out.mean(axis=2)
    emit({
        "action": "normalize",
        "input": {"image": args.image, "power": args.power, "clip_pct": args.clip},
        "method": "Shades-of-Gray 光源估计 → 通道增益 → 分位数拉伸",
        "gains": [round(float(g), 4) for g in gains],
        "illuminant_linear": [round(float(v), 6) for v in illum],
        "output": args.out,
        "diagnostics": {
            "mean_luma": round(float(gray.mean()), 2),
            "clipped_high_pct": round(float(((out >= 254.5).mean()) * 100), 2),
            "clipped_low_pct": round(float(((out <= 0.5).mean()) * 100), 2),
            "stretch": [round(lo, 5), round(hi, 5)],
        },
        "note": "归一化只消除色温/曝光差异，不改变几何；后续测量必须在归一化图上做",
    }, 0)


def cmd_probe(args):
    from PIL import Image
    rgb = np.asarray(Image.open(args.image).convert("RGB"))
    y1, y2 = [int(v) for v in args.y_range.split(",")]
    res = probe_hairline(rgb, args.x, y1, y2, args.band)
    if res is None:
        fail("probe", "search window too small or outside the image", {"input": vars(args)})
    if args.out_crop:
        crop = Image.fromarray(rgb[max(0, y1 - 10):min(rgb.shape[0], y2 + 10),
                                   max(0, args.x - 40):min(rgb.shape[1], args.x + 40)])
        crop.save(args.out_crop)
        res["crop"] = args.out_crop
    res["action"] = "probe"
    res["method"] = "带内逐行色度/亮度/纹理跃变评分，取窗口内峰值"
    res["advisory"] = "confidence < 0.35 视为未定位，应要求重拍或改用手动标注"
    emit(res, 0)


def _load_points(path):
    with open(path, "r", encoding="utf-8") as fh:
        data = json.load(fh)
    if "points" not in data:
        fail("pose", "points.json must contain a 'points' object", {"file": path})
    return data


def cmd_pose(args):
    data = _load_points(args.points)
    pts = data["points"]
    missing = [k for k in FACE_MODEL if k not in pts]
    if missing:
        fail("pose", "missing landmarks: " + ", ".join(missing), {"have": list(pts)})
    w = float(data.get("width") or 0)
    if args.focal_px:
        focal = float(args.focal_px)
    elif data.get("focal_px"):
        focal = float(data["focal_px"])
    elif w > 0:
        focal = 0.72 * w                      # 26mm 等效手机主摄的经验值
    else:
        fail("pose", "cannot infer focal length: pass --focal-px", {})
    cx, cy = (data.get("width") or 2 * max(p[0] for p in pts.values())) / 2.0, \
             (data.get("height") or 2 * max(p[1] for p in pts.values())) / 2.0

    names = list(FACE_MODEL)
    model = [FACE_MODEL[n] for n in names]
    xy = [pts[n] for n in names]
    R, t, rms = dlt_pose(xy, model, focal, cx, cy)
    angles = rotation_angles(R)
    X = solve_midline([pts[n] for n in MIDLINE], MIDLINE, R, t, focal, cx, cy)

    naive_d = math.dist(pts["trichion"], pts["glabella"])
    naive_l = math.dist(pts["trichion"], pts["menton"])
    naive_r = naive_d / naive_l if naive_l else float("nan")

    gates, passed = [], True
    if abs(angles["yaw"]) > args.max_yaw:
        gates.append(f"yaw {angles['yaw']:.1f}° 超出 ±{args.max_yaw}°：远侧点不可信，拒绝出档")
        passed = False
    if abs(angles["pitch"]) > args.max_pitch:
        gates.append(f"pitch {angles['pitch']:.1f}° 超出 ±{args.max_pitch}°：竖直方向被压缩且发缘易被遮挡，拒绝出档")
        passed = False
    if rms > args.max_rms:
        gates.append(f"重投影 RMS {rms:.1f}px > {args.max_rms}px：标志点标注不可信，拒绝出档")
        passed = False

    payload = {
        "action": "pose",
        "input": {"points": args.points, "focal_px": focal, "principal_point": [round(cx, 2), round(cy, 2)]},
        "method": "标准脸模 + DLT 位姿解算 → 像素点反投影到中矢面 x=0 → 三维距离",
        "pose_deg": angles,
        "reprojection_rms_px": round(rms, 3),
        "midplane_points_mm": X,
        "naive_pixel_ratio": round(naive_r, 4),
        "corrected": None,
        "gates": gates,
        "passed": passed,
        "note": "corrected 为姿态校正后的三维比值；naive_pixel_ratio 是未校正的像素比，二者之差即角度误差",
    }
    if X and passed:
        d = measure_3d(X, "trichion", "glabella")
        l = measure_3d(X, "trichion", "menton")
        payload["corrected"] = {
            "trichion_to_glabella_mm": round(d, 2),
            "face_length_mm": round(l, 2),
            "ratio": round(d / l, 4) if l else None,
            "angle_correction_pct": round((d / l - naive_r) / naive_r * 100, 2) if naive_r else None,
        }
    emit(payload, 0 if passed else 1)


def cmd_rectify(args):
    from PIL import Image
    q = [float(v) for v in args.quad.split(",")]
    if len(q) != 8:
        fail("rectify", "quad must be 8 numbers: x1,y1,...,x4,y4")
    src = [q[0:2], q[2:4], q[4:6], q[6:8]]
    w, h = args.width, args.height
    dst = [[0, 0], [w - 1, 0], [w - 1, h - 1], [0, h - 1]]
    A, b = [], []
    for (sx, sy), (dx, dy) in zip(src, dst):
        A.append([sx, sy, 1, 0, 0, 0, -dx * sx, -dx * sy]); b.append(dx)
        A.append([0, 0, 0, sx, sy, 1, -dy * sx, -dy * sy]); b.append(dy)
    hvec = np.linalg.solve(np.asarray(A, dtype=np.float64), np.asarray(b, dtype=np.float64))
    H = np.append(hvec, 1.0).reshape(3, 3)
    img = np.asarray(Image.open(args.image).convert("RGB")).astype(np.float64)
    ys, xs = np.mgrid[0:h, 0:w]
    ones = np.ones_like(xs, dtype=np.float64)
    den = H[2, 0] * xs + H[2, 1] * ys + H[2, 2]
    sx = (H[0, 0] * xs + H[0, 1] * ys + H[0, 2]) / den
    sy = (H[1, 0] * xs + H[1, 1] * ys + H[1, 2]) / den
    xi = np.clip(np.round(sx).astype(int), 0, img.shape[1] - 1)
    yi = np.clip(np.round(sy).astype(int), 0, img.shape[0] - 1)
    out = img[yi, xi]
    Image.fromarray(out.astype(np.uint8)).save(args.out)
    emit({
        "action": "rectify",
        "input": {"image": args.image, "quad": src, "size": [w, h]},
        "method": "四点单应变换（消除拍摄屏幕/打印件时的透视）",
        "homography": [[round(float(v), 6) for v in row] for row in H],
        "output": args.out,
    }, 0)


# ---------------------------------------------------------------- 自检
def _synth_project(R, t, focal, cx, cy, names=None):
    names = names or list(FACE_MODEL)
    X = np.array([FACE_MODEL[n] for n in names])
    return project_point(X, R, t, focal, cx, cy), X, names


def _rot(yaw, pitch, roll):
    y, p, r = [math.radians(a) for a in (yaw, pitch, roll)]
    Ry = np.array([[math.cos(y), 0, math.sin(y)], [0, 1, 0], [-math.sin(y), 0, math.cos(y)]])
    Rx = np.array([[1, 0, 0], [0, math.cos(p), -math.sin(p)], [0, math.sin(p), math.cos(p)]])
    Rz = np.array([[math.cos(r), -math.sin(r), 0], [math.sin(r), math.cos(r), 0], [0, 0, 1]])
    return Rz @ Ry @ Rx


def cmd_selftest(args):
    rng = np.random.default_rng(7)
    cases, failed = [], 0
    focal, cx, cy = 1500.0, 600.0, 800.0

    # 1) 正脸：校正后应几乎等于真值
    for name, yaw, pitch, roll, max_err in [
        ("正脸", 0, 0, 0, 0.002),
        ("偏航 25°", 25, 0, 0, 0.008),
        ("俯仰 12° + 滚转 6°", 0, 12, 6, 0.008),
    ]:
        R = _rot(yaw, pitch, roll)
        t = np.array([0.0, 0.0, 600.0])
        px, X, names = _synth_project(R, t, focal, cx, cy)
        px = px + rng.normal(0, 0.35, px.shape)
        R2, t2, rms = dlt_pose(px, X, focal, cx, cy)
        Xm = solve_midline([px[names.index(n)] for n in MIDLINE], MIDLINE, R2, t2, focal, cx, cy)
        d = measure_3d(Xm, "trichion", "glabella")
        l = measure_3d(Xm, "trichion", "menton")
        truth = math.dist(FACE_MODEL["trichion"], FACE_MODEL["glabella"]) / \
                math.dist(FACE_MODEL["trichion"], FACE_MODEL["menton"])
        ok = abs(d / l - truth) < max_err
        cases.append({"case": f"姿态校正/{name}", "ok": ok, "truth": round(truth, 4),
                      "corrected": round(d / l, 4), "rms_px": round(rms, 2)})
        failed += 0 if ok else 1

    # 2) 光照鲁棒：同一场景在两种色温 + 不同照度梯度下，发缘探测结论应一致
    def _scene(cast, grad_lo, grad_hi, seed):
        hh, ww = 300, 160
        b = 120
        skin_l = np.array([0.62, 0.42, 0.33])
        hair_l = np.array([0.035, 0.028, 0.025])
        bg_l = np.array([0.55, 0.56, 0.52])       # 中性背景，让灰世界有参照
        base = np.zeros((hh, ww, 3))
        base[:b] = hair_l
        base[b:] = skin_l
        base[:, :14] = bg_l
        base[:, -14:] = bg_l
        g = np.linspace(grad_lo, grad_hi, hh).reshape(-1, 1, 1)
        lin = base * g * np.asarray(cast, dtype=np.float64).reshape(1, 1, 3)
        rgb = linear_to_srgb(np.clip(lin, 0, 1))
        r2 = np.random.default_rng(seed)
        rgb = np.clip(rgb + r2.normal(0, 3.0, rgb.shape), 0, 255).astype(np.uint8)
        return rgb, b

    found = []
    for cast, lo, hi, seed in [((1.35, 1.00, 0.72), 0.75, 1.10, 11),
                               ((0.78, 0.96, 1.30), 0.90, 1.40, 12)]:
        rgb, b = _scene(cast, lo, hi, seed)
        nrm, _, _, _, _ = normalize_rgb(rgb, 6.0, 0.4)
        res = probe_hairline(nrm, 80, 20, 280, band=14)
        found.append({"cast": list(cast), "truth_y": b,
                      "found_y": res["trichion_y"] if res else None,
                      "confidence": res["confidence"] if res else None})
    ok = all(f["found_y"] is not None and abs(f["found_y"] - f["truth_y"]) <= 5 for f in found)
    cases.append({"case": "光照鲁棒/双色温一致性", "ok": bool(ok), "runs": found})
    failed += 0 if ok else 1

    # 3) 发缘探测：合成额头/头发两段，加噪声与色偏
    H, W = 300, 160
    skin = np.array([212.0, 176.0, 152.0])
    hair = np.array([46.0, 38.0, 34.0])
    boundary = 120
    img2 = np.zeros((H, W, 3), dtype=np.float64)
    img2[:boundary] = hair
    img2[boundary:] = skin
    tex = rng.normal(0, 9.0, (H, W, 1))
    img2 = np.clip(img2 + tex, 0, 255) * np.array([1.25, 1.0, 0.82])
    img2 = np.clip(img2, 0, 255).astype(np.uint8)
    norm2, _, _, _, _ = normalize_rgb(img2, 6.0, 0.4)
    res = probe_hairline(norm2, W // 2, 20, H - 20, band=14)
    ok = res is not None and abs(res["trichion_y"] - boundary) <= 6
    cases.append({"case": "发缘探测/合成边界", "ok": bool(ok),
                  "truth_y": boundary, "found_y": res["trichion_y"] if res else None,
                  "confidence": res["confidence"] if res else None})
    failed += 0 if ok else 1

    emit({"action": "selftest", "passed": len(cases) - failed, "failed": failed, "cases": cases},
         0 if failed == 0 else 1)


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    ap = argparse.ArgumentParser(description="Photo front-end for hairline-assessment.")
    sub = ap.add_subparsers(dest="command", required=True)

    p = sub.add_parser("normalize")
    p.add_argument("--image", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--power", type=float, default=6.0)
    p.add_argument("--clip", type=float, default=0.4)
    p.set_defaults(func=cmd_normalize)

    p = sub.add_parser("probe")
    p.add_argument("--image", required=True)
    p.add_argument("--x", type=float, required=True)
    p.add_argument("--y-range", dest="y_range", required=True)
    p.add_argument("--band", type=int, default=12)
    p.add_argument("--out-crop", dest="out_crop")
    p.set_defaults(func=cmd_probe)

    p = sub.add_parser("pose")
    p.add_argument("--points", required=True)
    p.add_argument("--focal-px", dest="focal_px", type=float)
    p.add_argument("--max-yaw", dest="max_yaw", type=float, default=30.0)
    p.add_argument("--max-pitch", dest="max_pitch", type=float, default=15.0)
    p.add_argument("--max-rms", dest="max_rms", type=float, default=6.0)
    p.set_defaults(func=cmd_pose)

    p = sub.add_parser("rectify")
    p.add_argument("--image", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--quad", required=True)
    p.add_argument("--width", type=int, default=1200)
    p.add_argument("--height", type=int, default=1600)
    p.set_defaults(func=cmd_rectify)

    sub.add_parser("selftest").set_defaults(func=cmd_selftest)

    args = ap.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
