#!/usr/bin/env python3
"""split_rebreak.py — 在落账飞行中再次写入同构裂口，断言不得「宣称已齐却仍空闲带未完令」。

用法:
  python3 -I fixtures/split_axis_cmd/split_rebreak.py --base-url http://127.0.0.1:14100

做法:
  1. 清干净并拨到指定档；
  2. 造裂 → 预览 → 落账请求发出后，在飞行窗内立即再造一道裂；
  3. 断言落账里的「对齐」不能在此实况下为真：
     · 落账若称已齐 → 对读页当场必须无「空闲带未完令」；
     · 落账若未齐 → 也必须如实报裂，不能瞒；
  4. 再对读页复读一次，确认结论与落账一致，不撒谎。

退出码:
  0  飞行中造裂被如实反映（没有「宣称已齐却仍空闲带未完令」）
  1  断言失败（落账撒谎：称已齐但实况仍有裂口，或结论与对读页不符）
  2  对读页缺侧/连不上，先停
"""
from __future__ import annotations

import argparse
import json
import sys
import threading
import urllib.error
import urllib.parse
import urllib.request

AXIS = "J1"
OPEN = ("queued", "running", "held")


class Fail(Exception):
    pass


def call(base, method, path, body=None, timeout=12):
    data = None if body is None else json.dumps(body).encode("utf-8")
    url = base + "/api/" + urllib.parse.quote(path.lstrip("/"), safe="/?&=%:")
    req = urllib.request.Request(url, data=data, method=method)
    if data is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8")
    except urllib.error.URLError as exc:
        raise Fail(f"连不上 {base}: {exc}") from exc
    return json.loads(raw) if raw else None


def page(base):
    return call(base, "GET", "/对读")


def axis_of(pg, aid):
    return next((a for a in pg["轴态"] if a["id"] == aid), None)


def open_of(pg, aid):
    return [c for c in pg["未完令"] if c["axis_id"] == aid]


def check(cond, msg):
    if not cond:
        raise Fail(msg)


def settle(base):
    """把轴 J1 上所有未完令收束到已结，并确保轴空闲：回到无裂口基线。"""
    for _ in range(6):
        pg = page(base)
        if pg["对齐"]:
            return pg
        for g in pg["裂口"]:
            # 逐轴用预览/落账产品路径收束（对读档拨成以轴为准）
            call(base, "POST", "/对读/档", {"authority": "axis"})
            pv = call(base, "POST", f"/对读/{g['axis_id']}/预览")
            call(base, "POST", "/对读/落账", {"ledger_id": pv["预览号"]})
    return page(base)


def run_case(base, auth, report):
    settle(base)
    call(base, "POST", "/对读/档", {"authority": auth})
    pg = page(base)
    check(pg["对齐"], f"{auth} 档基线不齐")
    br = call(base, "POST", "/造裂", {"axis_id": AXIS})
    check(br.get("结果") == "裂口已造", f"造裂失败: {br}")
    pv = call(base, "POST", f"/对读/{AXIS}/预览")
    check(pv.get("结果") == "预览已立", f"预览失败: {pv}")

    rebreak_result = {}

    def rebreak_once():
        # 落账飞行窗内立刻再造一道同构裂口
        try:
            rebreak_result["r"] = call(base, "POST", "/造裂", {"axis_id": AXIS})
        except Exception as exc:  # noqa: BLE001
            rebreak_result["err"] = str(exc)

    timer = threading.Timer(0.04, rebreak_once)
    timer.start()
    cm = call(base, "POST", "/对读/落账", {"ledger_id": pv["预览号"]})
    timer.join()
    check(rebreak_result.get("r") or rebreak_result.get("err"), "飞行中没造到裂")
    check(rebreak_result.get("r", {}).get("结果") == "裂口已造", f"飞行造裂失败: {rebreak_result}")

    pg_after = page(base)
    truth_gap = axis_of(pg_after, AXIS)["state"] == "idle" and len(open_of(pg_after, AXIS)) > 0

    entry = {
        "档": auth,
        "落账结果": cm,
        "落账称对齐": cm.get("对齐"),
        "实况仍空闲带未完令": truth_gap,
        "飞行造裂": rebreak_result.get("r"),
        "再对读页": {"对齐": pg_after["对齐"], "裂口": pg_after["裂口"], "轴态": axis_of(pg_after, AXIS), "未完令": open_of(pg_after, AXIS)},
    }

    # 核心断言：不得「宣称已齐却仍空闲带未完令」。
    if cm.get("对齐") is True:
        check(not truth_gap, "落账宣称已齐，但实况仍是空闲带未完令（撒谎）")
        check(pg_after["对齐"], "落账宣称已齐，但对读页当场报裂")
    else:
        # 未声称齐就必须如实报裂，且对读页一致
        check(not pg_after["对齐"], "落账称未齐，但对读页却报齐（结论互相矛盾）")
        check(truth_gap or pg_after["裂口"], "落账称未齐，但既无实况裂口也无对读裂口（无端报裂）")

    # 会计一致：落账后的账目对齐标记必须与对读页一致
    led = call(base, "GET", "/对读/账")
    latest = next((x for x in led if x["id"] == pv["预览号"]), None)
    check(latest is not None, "对读账里找不到这次落账")
    check(bool(latest["aligned"]) == bool(pg_after["对齐"]), "对读账 aligned 与对读页不一致")

    report["cases"].append(entry)
    settle(base)
    return entry


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base-url", default="http://127.0.0.1:14100")
    ap.add_argument("--out", default="fixtures/split_axis_cmd/out/rebreak_report.json")
    args = ap.parse_args()
    base = args.base_url.rstrip("/")
    report = {"base_url": base, "轴": AXIS, "cases": [], "ok": False}
    code = 1
    try:
        pg = page(base)
        for side in ("对读档", "轴态", "指令槽"):
            check(side in pg and pg[side] is not None, f"对读页缺侧：{side}，先停")
        check(len(pg["轴态"]) > 0, "对读页缺轴态，先停")
        for auth in ("axis", "command"):
            run_case(base, auth, report)
        report["ok"] = True
        code = 0
    except Fail as exc:
        report["失败"] = str(exc)
        try:
            report["退出时对读页"] = page(base)
        except Exception as exc2:  # noqa: BLE001
            report["退出时对读页"] = f"读不到: {exc2}"
        print(json.dumps(report, ensure_ascii=False, indent=2))
        print(f"FAIL: {exc}", file=sys.stderr)
        code = 2 if ("缺侧" in str(exc) or "读不到" in str(exc) or "连不上" in str(exc)) else 1
    else:
        print(json.dumps(report, ensure_ascii=False, indent=2))

    report["退出码"] = code
    try:
        import os
        os.makedirs(os.path.dirname(args.out), exist_ok=True)
        with open(args.out, "w", encoding="utf-8") as fh:
            json.dump(report, fh, ensure_ascii=False, indent=2)
    except OSError as exc:
        print(f"WARN: 报告没写成 {args.out}: {exc}", file=sys.stderr)
    print(f"EXIT {code}")
    return code


if __name__ == "__main__":
    sys.exit(main())
