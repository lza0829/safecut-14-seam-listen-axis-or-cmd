from __future__ import annotations
import os
from pathlib import Path

PROJECT_NAME = "安切"
DB_PATH = Path(os.environ.get("SAFECUT_DB", str(Path(__file__).resolve().parents[2] / "data" / "safecut.db")))
# 落账飞行窗口：先亮出 committing 档位，再留出一点时间让并发写入暴露，最后按当下实况收束/复核。
RECONCILE_FLIGHT_MS = int(os.environ.get("SAFECUT_RECONCILE_FLIGHT_MS", "120"))
RECONCILE_POSTCHECK_MS = int(os.environ.get("SAFECUT_RECONCILE_POSTCHECK_MS", "20"))
