# 造裂件：轴令裂口 split-axis-cmd-jia

## 裂口定义（唯一不变量）

对读档上若轴 `J1` 轴态为「空闲」，而指令槽仍留有该轴状态在 `queued / running / held`
的未完令，则对读判「裂」。

## 造法（只用产品自身两列）

`backend/app/services/reconcile.py::inject_split` 走产品路径：

1. 经产品指令槽插入一条 `kind=jog`、`status=running` 的在途令（该轴当前位置作目标）；
2. 把该轴轴态置为 `idle`（产品本就把短点动收口为 idle）。

不使用急停、护罩拒发闸冒充造裂件；不直接改库指针；不手改 SQL 制造「看起来齐」。

## 复跑

```bash
# 起后端（内存/临时库均可）
SAFECUT_DB=/tmp/safecut-fixture.db .venv/bin/python -m uvicorn app.main:app --port 14100 --app-dir backend

# 造裂一次（每次 POST 都可复跑）
curl -sS -X POST localhost:14100/api/造裂 -H 'Content-Type: application/json' -d '{"axis_id":"J1"}'

# 双侧抄录（对读页即抄录入口）
curl -sS localhost:14100/api/对读
```

对读页中 `裂口` 列出轴，`轴态` 与 `指令槽`/`未完令` 双侧并排可抄。

## 产物字段

`/api/对读`：`对读档`（唯一权威）、`轴态`、`指令槽`、`未完令`、`裂口`、`对齐`、`近账`。
`/api/对读/账`：每次预览/落账各留一账，含 `before_*` / `after_*` 双侧抄录。
