from __future__ import annotations
import json
import time
from app.config import RECONCILE_FLIGHT_MS, RECONCILE_POSTCHECK_MS
from app.db import db, rows, one, log

OPEN_STATUSES = ("queued", "running", "held")

AUTHORITIES = {
    "axis": {"名称": "以轴为准", "让路": "令让路", "释义": "轴态为权威：空闲轴上的未完令必须被收束"},
    "command": {"名称": "以令为准", "让路": "轴让路", "释义": "指令槽为权威：有未完令的轴不得标空闲"},
}


def _authority(authority: str) -> dict:
    if authority not in AUTHORITIES:
        raise ValueError("对读档只认 axis 或 command")
    return AUTHORITIES[authority]


def _ensure_dial(con):
    if not one(con, "SELECT id FROM reconcile_dial WHERE id=1"):
        con.execute("INSERT OR IGNORE INTO reconcile_dial(id, authority) VALUES (1, 'axis')")
    d = one(con, "SELECT * FROM reconcile_dial WHERE id=1")
    if d["authority"] not in AUTHORITIES:
        con.execute("UPDATE reconcile_dial SET authority='axis' WHERE id=1")
        d = one(con, "SELECT * FROM reconcile_dial WHERE id=1")
    return d


def _dial_payload(d) -> dict:
    a = _authority(d["authority"])
    return {
        "authority": d["authority"],
        "名称": a["名称"],
        "让路": a["让路"],
        "释义": a["释义"],
        "updated_at": d["updated_at"],
    }


def get_dial():
    with db() as con:
        return _dial_payload(_ensure_dial(con))


def set_dial(authority: str):
    _authority(authority)
    with db() as con:
        _ensure_dial(con)
        con.execute("UPDATE reconcile_dial SET authority=?, updated_at=datetime('now') WHERE id=1", (authority,))
        d = _ensure_dial(con)
        log(con, "reconcile.dial", f"对读档拨到 {AUTHORITIES[authority]['名称']} · 让路方向 {AUTHORITIES[authority]['让路']}")
        return {"结果": "对读档已拨", "对读档": _dial_payload(d)}


def _gaps(con):
    axes = rows(con, "SELECT * FROM axes ORDER BY id")
    open_cmds = rows(con, "SELECT * FROM commands WHERE status IN ('queued','running','held') ORDER BY id")
    gaps = []
    for ax in axes:
        ids = [c["id"] for c in open_cmds if c["axis_id"] == ax["id"]]
        if ax["state"] == "idle" and ids:
            gaps.append({"axis_id": ax["id"], "axis_name": ax["name"], "state": ax["state"], "open_ids": ids})
    return gaps, axes, open_cmds


def _page_with(con, dial) -> dict:
    gaps, axes, open_cmds = _gaps(con)
    all_cmds = rows(con, "SELECT * FROM commands ORDER BY id DESC LIMIT 80")
    led = rows(con, "SELECT * FROM reconcile_ledger ORDER BY id DESC LIMIT 12")
    return {
        "对读档": _dial_payload(dial),
        "轴态": axes,
        "指令槽": all_cmds,
        "未完令": open_cmds,
        "裂口": gaps,
        "对齐": len(gaps) == 0,
        "近账": led,
        "权威说明": "对读只认对读档；种子绿灯、策略旁路、停稳拒发闸都不参与对读。",
    }


def page():
    with db() as con:
        dial = _ensure_dial(con)
        return _page_with(con, dial)


def _axis_cmds(con, axis_id):
    return rows(con, "SELECT * FROM commands WHERE axis_id=? ORDER BY id", (axis_id,))


def preview(axis_id: str):
    with db() as con:
        dial = _ensure_dial(con)
        ax = one(con, "SELECT * FROM axes WHERE id=?", (axis_id,))
        if not ax:
            return {"结果": "失败", "说明": "轴不存在", "写库": False}
        auth = dial["authority"]
        a = _authority(auth)
        cmds = _axis_cmds(con, axis_id)
        open_ids = [c["id"] for c in cmds if c["status"] in OPEN_STATUSES]
        note = f"预览声明 · {a['名称']} · {a['让路']}"
        cur = con.execute(
            "INSERT INTO reconcile_ledger(axis_id, authority, direction, phase, target_ids, before_axis, before_commands, note) "
            "VALUES (?,?,?,?,?,?,?,?)",
            (
                axis_id,
                auth,
                a["让路"],
                "preview",
                json.dumps(open_ids),
                json.dumps(ax, ensure_ascii=False),
                json.dumps(cmds, ensure_ascii=False),
                note,
            ),
        )
        lid = cur.lastrowid
        log(con, "reconcile.preview", f"{axis_id} · {a['名称']} · 将{a['让路']} · 目标令 {open_ids}")
        return {
            "结果": "预览已立",
            "预览号": lid,
            "写脏库": False,
            "只记账": True,
            "对读档": _dial_payload(dial),
            "方向": a["让路"],
            "将让": "指令侧" if auth == "axis" else "轴态侧",
            "轴态": ax,
            "未完令": [c for c in cmds if c["status"] in OPEN_STATUSES],
            "目标令": open_ids,
            "有裂口": bool(ax["state"] == "idle" and open_ids),
            "说明": note,
        }


def _state_after_command_authority(open_cmds) -> str:
    if any(c["status"] in ("queued", "running") for c in open_cmds):
        return "moving"
    return "held"


def commit(ledger_id: int):
    # 第一拍：只把预览账推进到 committing，真正改动留到飞行窗之后。
    with db() as con:
        led = one(con, "SELECT * FROM reconcile_ledger WHERE id=?", (ledger_id,))
        if not led:
            return {"结果": "拒落账", "说明": "没有这张预览账"}
        if led["phase"] != "preview":
            return {"结果": "拒落账", "说明": f"预览账 #{ledger_id} 已处于 {led['phase']}，不能重复落账"}
        dial = _ensure_dial(con)
        if dial["authority"] != led["authority"]:
            return {"结果": "拒落账", "说明": "对读档已拨到对面，同拍只许一种对读权威，请重做预览"}
        auth = led["authority"]
        axis_id = led["axis_id"]
        targets = json.loads(led["target_ids"])
        con.execute("UPDATE reconcile_ledger SET phase='committing' WHERE id=?", (ledger_id,))
        log(con, "reconcile.commit", f"账 #{ledger_id} 进入落账飞行 · 权威 {_authority(auth)['名称']}")

    # 落账飞行窗：外侧可能再写入同构裂口；落账只按预览目标收束，不吞并新裂。
    time.sleep(RECONCILE_FLIGHT_MS / 1000.0)

    changed_commands = []
    axis_before = None
    axis_after = None
    direction = _authority(auth)["让路"]

    with db() as con:
        dial = _ensure_dial(con)
        if dial["authority"] != auth:
            con.execute(
                "UPDATE reconcile_ledger SET phase='aborted', note='飞行中档位被拨，拒绝混用两种对读权威' WHERE id=?",
                (ledger_id,),
            )
            log(con, "reconcile.abort", f"账 #{ledger_id} 飞行中被拨档，未落账")
            return {"结果": "拒落账", "说明": "飞行中档位被拨，未落账", "对齐": False}

        ax = one(con, "SELECT * FROM axes WHERE id=?", (axis_id,))
        if not ax:
            con.execute("UPDATE reconcile_ledger SET phase='aborted', note='轴已不存在' WHERE id=?", (ledger_id,))
            return {"结果": "拒落账", "说明": "轴已不存在", "对齐": False}
        axis_before = dict(ax)
        now_cmds = _axis_cmds(con, axis_id)
        open_now = [c for c in now_cmds if c["status"] in OPEN_STATUSES]

        if auth == "axis":
            # 以轴为准：轴仍标空闲时收束其未完令（改状态，不删行）；轴不动。
            if ax["state"] == "idle":
                for cid in targets:
                    c = one(con, "SELECT * FROM commands WHERE id=?", (cid,))
                    if c and c["status"] in OPEN_STATUSES:
                        con.execute(
                            "UPDATE commands SET status='aborted', note=? WHERE id=?",
                            ((c["note"] + " · " if c["note"] else "") + "对读收束 · 令让路（轴保持空闲）", cid),
                        )
                        changed_commands.append(cid)
            # 轴态绝不改成忙碌来消裂口。
        else:
            # 以令为准：未完令保留，轴让路到非空闲；不删任何令。
            if ax["state"] == "idle" and open_now:
                new_state = _state_after_command_authority(open_now)
                con.execute("UPDATE axes SET state=? WHERE id=?", (new_state, axis_id))
            # 指令一律保留原行。

        axis_after = one(con, "SELECT * FROM axes WHERE id=?", (axis_id,))
        after_cmds = _axis_cmds(con, axis_id)
        con.execute(
            "UPDATE reconcile_ledger SET phase='committed', after_axis=?, after_commands=?, note=?, target_ids=? WHERE id=?",
            (
                json.dumps(axis_after, ensure_ascii=False),
                json.dumps(after_cmds, ensure_ascii=False),
                f"已落账 · {_authority(auth)['名称']} · {direction}",
                json.dumps(changed_commands if auth == "axis" else [c["id"] for c in after_cmds if c["status"] in OPEN_STATUSES]),
                ledger_id,
            ),
        )

    # 收束后再留一个很短的复核窗，防止外侧同拍写裂后仍宣称已齐。
    time.sleep(RECONCILE_POSTCHECK_MS / 1000.0)

    with db() as con:
        gaps, axes, open_cmds = _gaps(con)
        aligned = len(gaps) == 0
        axis_now = next((a for a in axes if a["id"] == axis_id), None)
        led = one(con, "SELECT * FROM reconcile_ledger WHERE id=?", (ledger_id,))
        phase = "committed" if aligned else "committed_unresolved"
        con.execute(
            "UPDATE reconcile_ledger SET phase=?, aligned=?, after_axis=?, after_commands=?, committed_at=datetime('now'), "
            "note=? WHERE id=?",
            (
                phase,
                1 if aligned else 0,
                json.dumps(axis_now, ensure_ascii=False),
                json.dumps(_axis_cmds(con, axis_id), ensure_ascii=False),
                f"已落账 · {_authority(auth)['名称']} · {direction}" + (" · 再对读仍裂" if not aligned else " · 再对读已齐"),
                ledger_id,
            ),
        )
        if auth == "axis":
            detail = (
                f"账 #{ledger_id} · 以轴为准 · 令让路 · {axis_id} 收束令 {changed_commands or '无'} · "
                f"轴态保持 {axis_now['state'] if axis_now else '?'}"
            )
        else:
            detail = (
                f"账 #{ledger_id} · 以令为准 · 轴让路 · {axis_id} 轴态 "
                f"{axis_before['state']}→{axis_now['state'] if axis_now else '?'} · "
                f"未完令 {led['target_ids'] if led else '[]'} 保留"
            )
        log(con, "reconcile.commit", detail + (" · 再对读已齐" if aligned else " · 再对读仍裂"))
        return {
            "结果": "落账完成" if aligned else "落账未齐",
            "对齐": aligned,
            "对读档": _dial_payload(_ensure_dial(con)),
            "方向": direction,
            "落账号": ledger_id,
            "变更": {"收束令": changed_commands} if auth == "axis" else {"轴态": [axis_before["state"], axis_now["state"] if axis_now else None], "令保留": True},
            "轴态": axis_now,
            "指令槽": _axis_cmds(con, axis_id),
            "裂口": gaps,
            "未完令": open_cmds,
            "账": one(con, "SELECT * FROM reconcile_ledger WHERE id=?", (ledger_id,)),
        }


def inject_split(axis_id: str, target: float | None = None):
    """造裂件专用：按产品路径复现「轴报空闲、指令槽仍留未完令」的裂口。

    只用产品自身的指令槽与轴态两列，不碰急停/互锁拒发闸，也不直接改库。
    """
    with db() as con:
        ax = one(con, "SELECT * FROM axes WHERE id=?", (axis_id,))
        if not ax:
            return {"结果": "失败", "说明": "轴不存在"}
        tgt = float(ax["pos"] if target is None else target)
        cur = con.execute(
            "INSERT INTO commands(axis_id, kind, target, speed, status, note) VALUES (?,?,?,?, 'running', ?)",
            (axis_id, "jog", tgt, ax["vel_limit"], "造裂件 · 在途令未收而轴已报空闲"),
        )
        cid = cur.lastrowid
        con.execute("UPDATE axes SET state='idle' WHERE id=?", (axis_id,))
        gaps, axes, open_cmds = _gaps(con)
        log(con, "fixture.break", f"造裂 · {axis_id} 令 #{cid} 在途 · 轴态 idle · 双侧抄录见对读页")
        return {
            "结果": "裂口已造",
            "轴": axis_id,
            "指令号": cid,
            "轴态": one(con, "SELECT * FROM axes WHERE id=?", (axis_id,)),
            "未完令": [c for c in open_cmds if c["axis_id"] == axis_id],
            "裂口": [g for g in gaps if g["axis_id"] == axis_id],
            "对读页": _page_with(con, _ensure_dial(con)),
        }


def ledger():
    with db() as con:
        return rows(con, "SELECT * FROM reconcile_ledger ORDER BY id DESC LIMIT 50")
