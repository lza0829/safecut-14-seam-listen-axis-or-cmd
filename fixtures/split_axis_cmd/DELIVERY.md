# 交付核对 · split-axis-cmd-jia

## 交付物

| 项 | 位置 |
| --- | --- |
| 对读档（唯一权威） | `GET/POST /api/对读/档`；表 `reconcile_dial` |
| 对读页（含预览/落账两拍） | `frontend/src/pages/Reconcile.jsx`，路由 `/reconcile` |
| 预览 | `POST /api/对读/{axis_id}/预览`（只写对读账 `phase=preview`，不碰轴态/指令槽） |
| 落账 | `POST /api/对读/落账` body `{"ledger_id": N}` |
| 对读账 | `GET /api/对读/账`；表 `reconcile_ledger`（含 before/after 双侧抄录） |
| 造裂件 | `POST /api/造裂` → `reconcile.inject_split`，fixtures `fixtures/split_axis_cmd/` |
| 逐档矩阵 | `fixtures/split_axis_cmd/split_fix_matrix.py`（退出码 0/1/2） |
| 飞行再裂 | `fixtures/split_axis_cmd/split_rebreak.py`（退出码 0/1/2） |

## 权威钉法（同拍只认一条）

- 拨成「以轴为准」：轴态为权威；落账后 J1 仍 `idle`，该轴未完令被收束为 `aborted`（改状态、不删行）；**不改轴为忙碌**。
- 拨成「以令为准」：指令槽为权威；落账后未完令原样保留，J1 由 `idle→moving`（轴让路）；**不删令**。
- 预览阶段 `写脏库=false`，业务表轴态/指令槽不动；只有落账拍才改变其中一侧。
- 飞行中档位被拨 → 落账 `aborted`，拒绝混用两权威。

## 验证结果（干净库复跑）

- `split_fix_matrix.py` → EXIT 0
  - 以轴为准：落账后轴 `idle`、该轴未完令 `[]`、再对读 `对齐`。
  - 以令为准：落账后轴 `moving`、未完令仍在（`running`）、再对读 `对齐`。
  - 无裂口时两档再对读均为真；再造裂档位仍为 `command`；整页重进/冷起后对读档仍在。
  - 旁轴 J2/J3 修复前后状态与位置一致。
- `split_rebreak.py` → EXIT 0
  - 落账飞行中再造同构裂：以轴为准落账如实报「未齐」，`对齐=false`；以令为准落账后实况无裂、`对齐=true`。
  - 断言核心：不存在「宣称已齐却仍空闲带未完令」。

## 复跑方式

```bash
SAFECUT_DB=/tmp/x.db .venv/bin/python -m uvicorn app.main:app --port 14100 --app-dir backend
python3 -I fixtures/split_axis_cmd/split_fix_matrix.py
python3 -I fixtures/split_axis_cmd/split_rebreak.py
```

报告落 `fixtures/split_axis_cmd/out/`。
