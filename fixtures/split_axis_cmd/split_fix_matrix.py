#!/usr/bin/env python3
"""split_fix_matrix.py — 按对读档逐档走「造裂 → 预览 → 落账 → 再对读断言」。

用法:
  python3 -I fixtures/split_axis_cmd/split_fix_matrix.py --base-url http://127.0.0.1:14100

退出码:
  0  两档均按各自让路方向收束，再对读为真
  1  断言失败
  2  对读页缺侧（对读档/轴态/指令槽）或读不到，按规矩先停
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

AXIS = "J1"
BYSTANDERS = ("J2", "J3")
OPEN = ("queued", "running", "held")


class Fail(Exception):
    pass


def call(base, method, path, body=None):
    data = None if body is None else json.dumps(body).encode("utf-8")
    # 路径含中文段，按 UTF-8 百分号编码，逐段只编码非 ASCII 字节
    safe = "/?&=%:"
    url = base + "/api/" + urllib.parse.quote(path.lstrip("/"), safe=safe)
    req = urllib.request.Request(url, data=data, method=method)
    if data is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            raw = resp.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8")
    except urllib.error.URLError as exc:
        raise Fail(f"连不上 {base}: {exc}") from exc
    return json.loads(raw) if raw else None


def page(base):
    return call(base, "GET", "/对读")


def ledger(base):
    return call(base, "GET", "/对读/账")


def events(base):
    return call(base, "GET", "/事记卷")


def axis_of(pg, aid):
    return next((a for a in pg["轴态"] if a["id"] == aid), None)


def open_of(pg, aid):
    return [c for c in pg["未完令"] if c["axis_id"] == aid]


def gap_of(pg, aid):
    return next((g for g in pg["裂口"] if g["axis_id"] == aid), None)


def snapshot(pg, ids):
    return {aid: {"state": axis_of(pg, aid)["state"], "pos": axis_of(pg, aid)["pos"]} for aid in ids}


def check(cond, msg):
    if not cond:
        raise Fail(msg)


def set_dial(base, auth):
    r = call(base, "POST", "/对读/档", {"authority": auth})
    check(r and r.get("对读档", {}).get("authority") == auth, f"拨档失败: {r}")
    return r


def break_split(base):
    r = call(base, "POST", "/造裂", {"axis_id": AXIS})
    check(r and r.get("结果") == "裂口已造", f"造裂失败: {r}")
    return r


def run_dial(base, auth, report):
    pg = page(base)
    check(pg["对读档"]["authority"] == auth, f"对读档不是 {auth}")
    check(pg["对齐"], f"本档开跑前对读页不齐，先清干净再跑: {pg['裂口']}")

    entry = {"档": auth, "对读档文案": pg["对读档"]}

    # 1) 造裂并双侧抄录
    br = break_split(base)
    pg = page(base)
    gap = gap_of(pg, AXIS)
    check(gap is not None, "造裂后对读页没报裂口（造裂件不生效）")
    entry["造裂前抄录"] = {
        "轴态": axis_of(pg, AXIS),
        "指令槽未完令": open_of(pg, AXIS),
        "裂口": gap,
        "造裂返回": br,
    }
    entry["旁轴造裂前"] = snapshot(pg, BYSTANDERS)

    # 2) 预览：只声明将让哪一侧，不得写脏库
    pv = call(base, "POST", f"/对读/{AXIS}/预览")
    check(pv and pv.get("结果") == "预览已立", f"预览失败: {pv}")
    check(pv.get("写脏库") is False, f"预览声明了写脏库: {pv}")
    entry["预览声明"] = pv
    pg_after_preview = page(base)
    check(
        axis_of(pg_after_preview, AXIS)["state"] == axis_of(pg, AXIS)["state"]
        and open_of(pg_after_preview, AXIS) == open_of(pg, AXIS),
        "预览之后轴态或指令槽变了：预览不得写脏库",
    )
    check(
        ledger(base)[0]["phase"] == "preview",
        "预览账未留在对读账里",
    )

    # 3) 落账
    cm = call(base, "POST", "/对读/落账", {"ledger_id": pv["预览号"]})
    check(cm and cm.get("落账号") == pv["预览号"], f"落账失败: {cm}")
    pg2 = page(base)
    entry["落账后轴态"] = axis_of(pg2, AXIS)
    entry["落账后指令"] = open_of(pg2, AXIS)
    entry["落账备忘"] = {"指令槽该轴全部": cm.get("指令槽"), "变更": cm.get("变更")}

    # 4) 按档断言让路方向
    if auth == "axis":
        check(axis_of(pg2, AXIS)["state"] == "idle", "以轴为准落账后轴不再空闲（禁止把轴改忙碌消裂口）")
        check(len(open_of(pg2, AXIS)) == 0, "以轴为准落账后仍留该轴未完令（令没让路）")
        check(bool(cm.get("变更", {}).get("收束令")), "以轴为准落账没有收束任何未完令")
    else:
        check(len(open_of(pg2, AXIS)) >= 1, "以令为准落账后该轴未完令被删/被清（禁止删令消裂口）")
        check(axis_of(pg2, AXIS)["state"] != "idle", "以令为准落账后轴仍标空闲（轴未让路）")
        check(cm.get("变更", {}).get("令保留") is True, "以令为准落账未声明保留令")

    # 5) 再对读须齐
    check(pg2["对齐"] and not pg2["裂口"], f"落账后再对读仍裂: {pg2['裂口']}")
    entry["再对读"] = {"对齐": pg2["对齐"], "裂口": pg2["裂口"], "未完令": pg2["未完令"]}

    # 6) 旁轴不得被误伤
    entry["旁轴落账后"] = snapshot(pg2, BYSTANDERS)
    check(entry["旁轴造裂前"] == entry["旁轴落账后"], "旁轴在 J1 对读修复前后被改了")

    # 7) 事记留下让路方向迹
    ev = events(base)
    needle = "令让路" if auth == "axis" else "轴让路"
    check(any(needle in (e.get("detail") or "") for e in ev if e.get("kind") == "reconcile.commit"),
          f"事记里没有 {needle} 的落账迹")
    entry["事记让路"] = [e["detail"] for e in ev if needle in (e.get("detail") or "")][:3]

    report["dials"].append(entry)
    return entry


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base-url", default="http://127.0.0.1:14100")
    ap.add_argument("--out", default="fixtures/split_axis_cmd/out/matrix_report.json")
    args = ap.parse_args()
    base = args.base_url.rstrip("/")
    report = {"base_url": base, "轴": AXIS, "dials": [], "ok": False}

    try:
        pg = page(base)
        # 对读页缺轴态或缺指令槽，先停
        check(pg is not None, "对读页读不到")
        for side in ("对读档", "轴态", "指令槽"):
            check(side in pg and pg[side] is not None, f"对读页缺侧：{side}，先停")
        check(isinstance(pg["轴态"], list) and len(pg["轴态"]) > 0, "对读页缺轴态，先停")
        check(isinstance(pg["指令槽"], list), "对读页缺指令槽，先停")
        report["对读档初始"] = pg["对读档"]

        # 可复跑前置：若上一轮残留裂口，按产品路径（预览→落账）先收拾干净
        if not pg["对齐"]:
            report["开跑前残裂"] = pg["裂口"]
            set_dial(base, "axis")
            for gap in pg["裂口"]:
                pv = call(base, "POST", f"/对读/{gap['axis_id']}/预览")
                check(pv.get("结果") == "预览已立", f"收拾残裂预览失败: {pv}")
                call(base, "POST", "/对读/落账", {"ledger_id": pv["预览号"]})
            pg = page(base)
            check(pg["对齐"], f"开跑前残裂没能按产品路径收拾干净: {pg['裂口']}")

        # —— 以轴为准 ——
        set_dial(base, "axis")
        run_dial(base, "axis", report)

        # —— 以令为准（同构再造裂，让路方向反过来）——
        set_dial(base, "command")
        run_dial(base, "command", report)

        # 无裂口时两档再对读都须为真（证明不是永远报裂）
        for auth in ("axis", "command"):
            set_dial(base, auth)
            pg = page(base)
            check(pg["对齐"], f"无裂口时对读档 {auth} 仍报裂: {pg['裂口']}")
        report["无裂口双档对读"] = {a: page(base)["对齐"] for a in ("axis", "command")}

        # 再造裂一次，对读档不得改口
        set_dial(base, "command")
        br = break_split(base)
        pg = page(base)
        check(gap_of(pg, AXIS) is not None, "再造裂后没看到裂口")
        check(pg["对读档"]["authority"] == "command", "再造裂后对读档改口了")
        report["再裂档位"] = pg["对读档"]

        # 收尾：以轴为准把这次再裂收束掉，方便复查
        pv = call(base, "POST", f"/对读/{AXIS}/预览")
        call(base, "POST", "/对读/落账", {"ledger_id": pv["预览号"]})
        pg = page(base)
        check(pg["对齐"], "收尾对读仍裂")

        # 整页重进后对读档还在（重新取页仍同档）
        pg = page(base)
        report["重进对读档"] = pg["对读档"]
        check(pg["对读档"]["authority"] == "command", "重进对读页后对读档丢了")

        report["对读账"] = ledger(base)[:6]
        report["ok"] = True
        code = 0
    except Fail as exc:
        report["ok"] = False
        report["失败"] = str(exc)
        try:
            report["退出时对读页"] = page(base)
        except Exception as exc2:  # noqa: BLE001 - 退出时尽力保留抄录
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
