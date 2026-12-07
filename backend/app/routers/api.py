from __future__ import annotations
from fastapi import APIRouter, Body
from app.services import motion as m
from app.services import reconcile as recon

router = APIRouter()


@router.get("/轴册")
def axes():
    return m.list_axes()


@router.get("/指令槽")
def commands():
    return m.list_commands()


@router.get("/轨迹段")
def segments():
    return m.list_segments()


@router.get("/限幅钉")
def policy_get():
    return m.get_policy()


@router.post("/限幅钉")
def policy_set(body: dict = Body(...)):
    return m.set_policy(
        str(body.get("soft_limit", "clamp")),
        str(body.get("speed_cap", "cap")),
        bool(body.get("estop_clears_queue", True)),
        bool(body.get("require_interlock", True)),
    )


@router.get("/互锁环")
def interlocks():
    return m.list_interlocks()


@router.post("/互锁环/{iid}")
def interlock_set(iid: str, body: dict = Body(...)):
    return m.set_interlock(iid, bool(body.get("closed", True)))


@router.get("/急停柱")
def estop_get():
    return m.get_estop()


@router.post("/急停柱/按下")
def estop_on(body: dict = Body(default={})):
    return m.engage_estop(str(body.get("reason", "手动急停")))


@router.post("/恢复钥")
def estop_off():
    return m.clear_estop()


@router.post("/点动手")
def jog(body: dict = Body(...)):
    return m.enqueue_jog(str(body["axis_id"]), float(body.get("delta", 5)), body.get("speed"))


@router.post("/到位令")
def goto(body: dict = Body(...)):
    return m.enqueue_goto(str(body["axis_id"]), float(body["target"]), body.get("speed"))


@router.post("/半截令/起")
def half_start(body: dict = Body(...)):
    return m.start_half(str(body["axis_id"]), float(body["target"]))


@router.post("/半截令/收")
def half_finish(body: dict = Body(...)):
    return m.finish_half(bool(body.get("commit", True)))


@router.get("/半截令")
def half_list():
    return m.list_half()


@router.post("/轨迹段")
def seg_add(body: dict = Body(...)):
    return m.add_segment(str(body["name"]), str(body["axis_id"]), str(body["waypoints"]))


@router.post("/轨迹段/{sid}/跑")
def seg_run(sid: int):
    return m.run_segment(sid)


@router.get("/事记卷")
def events():
    return m.list_events()


@router.get("/安切合缝")
def verify():
    return m.verify()


# —— 对读页：只认对读档，两拍（预览/落账）——
@router.get("/对读")
def reconcile_page():
    return recon.page()


@router.get("/对读/账")
def reconcile_ledger():
    return recon.ledger()


@router.get("/对读/档")
def reconcile_dial_get():
    return recon.get_dial()


@router.post("/对读/档")
def reconcile_dial_set(body: dict = Body(...)):
    return recon.set_dial(str(body.get("authority", "axis")))


@router.post("/对读/{axis_id}/预览")
def reconcile_preview(axis_id: str):
    try:
        return recon.preview(axis_id)
    except ValueError as exc:
        return {"结果": "失败", "说明": str(exc)}


@router.post("/对读/落账")
def reconcile_commit(body: dict = Body(...)):
    try:
        return recon.commit(int(body["ledger_id"]))
    except (KeyError, TypeError, ValueError):
        return {"结果": "失败", "说明": "落账须给预览号 ledger_id"}


# —— 造裂件专用入口：只用产品自身的指令槽/轴态两列复现裂口 ——
@router.post("/造裂")
def fixture_break(body: dict = Body(...)):
    return recon.inject_split(str(body.get("axis_id", "J1")), body.get("target"))
