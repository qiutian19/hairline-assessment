#!/usr/bin/env python3
"""hairline_check.py — 发际线高度比例 / 头皮密度 / 毛干直径差异的确定性计算与核验。

用法：
  classify    --trichion-to-glabella D --face-length L [--pattern m|diffuse|crown|uniform] [--unit cm]
  verify      --trichion-to-glabella D --face-length L --claim-band BAND
  density     --hairs N --area CM2
  miniaturize --diameters MM[,MM...]
  selftest

约定：
  - 结果以 JSON 打到 stdout（UTF-8）；
  - 退出码：0 = 成功 / 核验接受；1 = 核验驳回或自检失败；2 = 输入非法；
  - 仅使用 Python 标准库；
  - R = D / L，其中 D = 前额正中发缘点(trichion) → 眉间点(glabella)，
    L = trichion → 颏下点(menton)；三庭基准为 L/3。
"""

import argparse
import json
import statistics
import sys

SCOPE = "外观比例指标，不是医学诊断，也不构成治疗建议"

# 上界（含）→ (key, 中文标签, 对应分期)
BANDS = [
    (0.34, "normal", "正常", "Norwood I（三庭均衡）"),
    (0.37, "borderline", "临界偏高", "Norwood II（额角初退）"),
    (0.42, "mild", "轻中度后退", "Norwood III / Sinclair 早期"),
    (0.47, "moderate", "中度后退", "Norwood IV–V"),
]
SEVERE = ("severe", "重度后退", "Norwood VI–VII")

ALIASES = {
    "normal": "normal", "正常": "normal",
    "borderline": "borderline", "临界": "borderline", "临界偏高": "borderline",
    "mild": "mild", "轻度": "mild", "轻中度": "mild", "轻中度后退": "mild",
    "moderate": "moderate", "中度": "moderate", "中度后退": "moderate",
    "severe": "severe", "重度": "severe", "重度后退": "severe",
}


def emit(payload, code):
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    sys.exit(code)


def band_for(ratio):
    for upper, key, label, stage in BANDS:
        if ratio <= upper:
            return {"key": key, "label": label, "stage": stage, "upper_bound": upper}
    key, label, stage = SEVERE
    return {"key": key, "label": label, "stage": stage, "upper_bound": None}


def measure_problem(d, length):
    """返回非法输入的说明，合法时返回 None。"""
    problems = []
    if length <= 0:
        problems.append("face length must be > 0")
    if d < 0:
        problems.append("trichion-to-glabella distance must be >= 0")
    if length > 0 and d >= length:
        problems.append("hairline distance must be smaller than face length (landmark mix-up?)")
    return "; ".join(problems) if problems else None


# ---------------------------------------------------------------- 纯函数层
# 每个计算函数返回 (payload, exit_code)。副作用（打印、退出）只留在 CLI 层，
# 这样 selftest 可以直接调用同一套逻辑，不必起子进程。

def classify(d, length, unit="cm", pattern="unspecified"):
    problem = measure_problem(d, length)
    if problem:
        return {"action": "classify", "error": problem,
                "input": {"trichion_to_glabella": d, "face_length": length,
                          "unit": unit, "pattern": pattern}}, 2
    ratio = d / length
    baseline = length / 3.0
    warnings = []
    if pattern in ("diffuse", "crown"):
        warnings.append(
            "pattern=%s：该模式主要由密度与顶部稀疏决定，R 对此不敏感，"
            "请补 density / miniaturize 证据" % pattern)
    if ratio > 0.55:
        warnings.append("R 明显偏大，请复核发缘点与颏下点是否标注正确")
    return {
        "action": "classify",
        "input": {"trichion_to_glabella": d, "face_length": length,
                  "unit": unit, "pattern": pattern},
        "method": "R = D / L，与三庭基准 L/3 比较后落档",
        "ratio": round(ratio, 4),
        "baseline_distance": round(baseline, 4),
        "recession_vs_baseline": round(d - baseline, 4),
        "band": band_for(ratio),
        "warnings": warnings,
        "scope": SCOPE,
    }, 0


def verify(d, length, claim):
    problem = measure_problem(d, length)
    if problem:
        return {"action": "verify", "error": problem,
                "input": {"trichion_to_glabella": d, "face_length": length,
                          "claim_band": claim}}, 2
    claim_key = ALIASES.get(claim.strip().lower()) or ALIASES.get(claim.strip())
    if claim_key is None:
        return {"action": "verify",
                "error": "unknown claim band; use normal|borderline|mild|moderate|severe "
                         "or 正常|临界偏高|轻中度后退|中度后退|重度后退",
                "input": {"claim_band": claim}}, 2
    ratio = d / length
    actual = band_for(ratio)
    accepted = actual["key"] == claim_key
    payload = {
        "action": "verify",
        "input": {"trichion_to_glabella": d, "face_length": length, "claim_band": claim},
        "method": "独立重算 R 并落档，再与声称的档位比较",
        "ratio": round(ratio, 4),
        "actual": {"band_key": actual["key"], "band_label": actual["label"],
                   "stage": actual["stage"]},
        "accepted": accepted,
        "scope": SCOPE,
    }
    if not accepted:
        payload["reason"] = "claimed %s but R=%.4f falls in %s" % (
            claim_key, ratio, actual["key"])
    return payload, 0 if accepted else 1


def density(hairs, area):
    if hairs <= 0 or area <= 0:
        return {"action": "density", "error": "hair count and area must both be > 0",
                "input": {"hairs": hairs, "area_cm2": area}}, 2
    value = hairs / area
    if value >= 100:
        band = "typical（亚洲成人常见约 100–150 根/cm2）"
    elif value >= 80:
        band = "mild reduction"
    elif value >= 60:
        band = "moderate reduction"
    else:
        band = "marked reduction"
    return {
        "action": "density",
        "input": {"hairs": hairs, "area_cm2": area},
        "method": "毛发数 / 面积",
        "density_per_cm2": round(value, 2),
        "reference_band": band,
        "warnings": ["采样部位、性别、年龄差异大；单点密度不能外推到全头"],
        "scope": "参考区间，不是诊断标准",
    }, 0


def miniaturize(values):
    if len(values) < 2:
        return {"action": "miniaturize",
                "error": "need at least two hair diameters from the same scalp region",
                "input": {"diameters_mm": values}}, 2
    if any(v <= 0 for v in values):
        return {"action": "miniaturize", "error": "diameters must all be > 0",
                "input": {"diameters_mm": values}}, 2
    hi, lo = max(values), min(values)
    variation = (hi - lo) / hi * 100.0
    cv = statistics.pstdev(values) / statistics.fmean(values) * 100.0
    return {
        "action": "miniaturize",
        "input": {"diameters_mm": values},
        "method": "(max - min) / max 与变异系数 CV（同一区域采样）",
        "max_mm": hi,
        "min_mm": lo,
        "variation_pct": round(variation, 2),
        "cv_pct": round(cv, 2),
        "flagged": variation >= 20.0,
        "criterion": "同一区域毛干直径差异 >= 20% 提示毛囊微型化（参考口径）",
        "warnings": ["替代口径：直径 < 0.03 mm 的毛发占比；两种口径不可混用"],
        "scope": "参考区间，不是诊断标准",
    }, 0


# ---------------------------------------------------------------- 自检
CASES = [
    ("三庭基准落正常档", lambda: classify(6.0, 18.0), 0, "normal"),
    ("7.6/18 落中度（并发额度 1.6cm）", lambda: classify(7.6, 18.0, pattern="m"), 0, "moderate"),
    ("8.6/18 弥漫型落重度并给警告", lambda: classify(8.6, 18.0, pattern="diffuse"), 0, "severe"),
    ("核验正确的声称：接受", lambda: verify(7.6, 18.0, "中度后退"), 0, None),
    ("核验错误的声称：驳回", lambda: verify(7.6, 18.0, "轻度"), 1, None),
    ("密度 4200/42 = 100", lambda: density(4200, 42), 0, None),
    ("直径差异 62.5% 触发标记", lambda: miniaturize([0.08, 0.07, 0.05, 0.03]), 0, None),
    ("非法输入：面长 0", lambda: classify(6.0, 0.0), 2, None),
    ("非法输入：D >= L", lambda: classify(18.0, 18.0), 2, None),
    ("非法输入：未知档位名", lambda: verify(7.6, 18.0, "大概还行"), 2, None),
]


def selftest():
    results, failed = [], 0
    for name, run, want_code, want_band in CASES:
        payload, code = run()
        ok = code == want_code
        if ok and want_band is not None:
            ok = payload.get("band", {}).get("key") == want_band
        if ok and name.startswith("核验错误的声称"):
            ok = payload.get("accepted") is False and "reason" in payload
        if not ok:
            failed += 1
        results.append({"case": name, "ok": ok, "exit_code": code,
                        "want_exit_code": want_code})
    emit({"action": "selftest", "passed": len(CASES) - failed, "failed": failed,
          "cases": results}, 0 if failed == 0 else 1)


# ---------------------------------------------------------------- CLI 层
def main():
    # Windows 控制台默认 GBK：强制 UTF-8，否则中文与 "²" 之类字符会直接崩。
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

    parser = argparse.ArgumentParser(
        description="Compute and verify hairline-height ratio, scalp density and hair-diameter variation."
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("classify", help="classify hairline height ratio R = D / L")
    p.add_argument("--trichion-to-glabella", dest="d", type=float, required=True)
    p.add_argument("--face-length", dest="length", type=float, required=True)
    p.add_argument("--unit", default="cm")
    p.add_argument("--pattern", default="unspecified",
                   choices=["m", "c", "diffuse", "crown", "uniform", "unspecified"])

    p = sub.add_parser("verify", help="independently verify a claimed band")
    p.add_argument("--trichion-to-glabella", dest="d", type=float, required=True)
    p.add_argument("--face-length", dest="length", type=float, required=True)
    p.add_argument("--claim-band", dest="claim", required=True)

    p = sub.add_parser("density", help="hairs per cm2 from a sampled area")
    p.add_argument("--hairs", type=float, required=True)
    p.add_argument("--area", type=float, required=True)

    p = sub.add_parser("miniaturize", help="hair-diameter variation from one scalp region")
    p.add_argument("--diameters", type=lambda s: [float(x) for x in s.split(",")], required=True)

    sub.add_parser("selftest", help="run the built-in acceptance cases")

    args = parser.parse_args()
    if args.command == "classify":
        emit(*classify(args.d, args.length, args.unit, args.pattern))
    elif args.command == "verify":
        emit(*verify(args.d, args.length, args.claim))
    elif args.command == "density":
        emit(*density(args.hairs, args.area))
    elif args.command == "miniaturize":
        emit(*miniaturize(args.diameters))
    else:
        selftest()


if __name__ == "__main__":
    main()
