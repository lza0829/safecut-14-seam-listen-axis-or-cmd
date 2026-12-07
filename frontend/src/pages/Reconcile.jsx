import React, { useEffect, useMemo, useState } from "react";
import { api } from "../api";
import { formatResult, stateZh } from "../format";

function dialText(dial) {
  if (!dial) return "…";
  return `${dial["名称"]}（${dial.让路}）`;
}

function laneBadge(a) {
  if (!a) return "";
  return `${a.id} ${a.name} · ${stateZh(a.state)} · 角 ${Number(a.pos).toFixed(1)}`;
}

function openText(cmds) {
  if (!cmds || cmds.length === 0) return "无未完令";
  return cmds.map((c) => `#${c.id} ${c.kind} ${c.status}`).join("，");
}

/**
 * 对读页：唯一权威只见本页顶上的「对读档」。
 * 两拍硬分：预览只声明将让哪一侧，不写库；落账后才按档改变轴态或指令槽。
 */
export default function Reconcile() {
  const [page, setPage] = useState(null);
  const [ledger, setLedger] = useState([]);
  const [preview, setPreview] = useState(null);
  const [previewAt, setPreviewAt] = useState(null);
  const [commitRes, setCommitRes] = useState(null);
  const [msg, setMsg] = useState("");
  const [bad, setBad] = useState(false);
  const [busy, setBusy] = useState(false);

  const load = async () => {
    const [pg, led] = await Promise.all([api.reconcile(), api.reconcileLedger()]);
    setPage(pg);
    setLedger(led);
    return pg;
  };
  useEffect(() => { load(); }, []);

  const pointingAt = useMemo(() => {
    if (!page || !page.对读档) return null;
    const sides = { axis: "指令侧", command: "轴态侧" };
    return sides[page.对读档.authority];
  }, [page]);

  const flip = async (authority) => {
    setBusy(true);
    try {
      const r = await api.setReconcileDial(authority);
      setMsg(formatResult(r));
      setBad(false);
      setPreview(null);
      await load();
    } catch (e) {
      setMsg(String(e.message || e));
      setBad(true);
    } finally {
      setBusy(false);
    }
  };

  const doPreview = async (axisId) => {
    setBusy(true);
    try {
      const r = await api.reconcilePreview(axisId);
      setPreview(r);
      setPreviewAt(new Date().toLocaleTimeString());
      setCommitRes(null);
      setMsg(formatResult(r));
      setBad(r.结果 === "失败");
    } catch (e) {
      setMsg(String(e.message || e));
      setBad(true);
    } finally {
      setBusy(false);
    }
  };

  const doCommit = async () => {
    if (!preview) {
      setMsg("先预览，再落账：两拍不合并");
      setBad(true);
      return;
    }
    setBusy(true);
    try {
      const r = await api.reconcileCommit(preview.预览号);
      setCommitRes(r);
      setMsg(formatResult(r));
      setBad(!r.对齐);
      await load();
    } catch (e) {
      setMsg(String(e.message || e));
      setBad(true);
    } finally {
      setBusy(false);
    }
  };

  const pageReady = page && page.对读档 && Array.isArray(page.轴态) && Array.isArray(page.指令槽);

  return (
    <div className="page">
      <h2>对读页</h2>
      <p className="sub">
        同拍只认一条对读权威。预览只声明将让哪一侧，不写脏库；落账后才改变轴态或指令槽。种子绿灯、策略旁路、停稳拒发闸都不算对读。
      </p>

      {!pageReady ? (
        <div className="panel">
          <div className="flash bad">对读页缺侧（对读档 / 轴态 / 指令槽）——先停，不预览不落账。</div>
          {page && <p className="sub">{formatResult(page)}</p>}
        </div>
      ) : (
        <>
          <div className="panel">
            <h3 style={{ marginTop: 0 }}>对读档</h3>
            <div className="row">
              <span className="tag">{dialText(page.对读档)}</span>
              <span className="sub" style={{ margin: 0 }}>{page.对读档.释义}</span>
            </div>
            <div className="row">
              <button type="button" className={page.对读档.authority === "axis" ? "" : "ghost"} disabled={busy} onClick={() => flip("axis")}>
                拨成以轴为准 · 令让路
              </button>
              <button type="button" className={page.对读档.authority === "command" ? "" : "ghost"} disabled={busy} onClick={() => flip("command")}>
                拨成以令为准 · 轴让路
              </button>
              <span className="sub" style={{ margin: 0 }}>
                本拍将让：{pointingAt} · 只此一条权威
              </span>
            </div>
            <p className="sub" style={{ margin: "8px 0 0" }}>
              档更新于 {page.对读档.updated_at} · 对读结论：{page.对齐 ? "对齐" : `裂口 ${page.裂口.length} 处`}
            </p>
          </div>

          <div className="panel">
            <h3 style={{ marginTop: 0 }}>裂口抄录（造裂后 · 双侧）</h3>
            <table>
              <thead><tr><th>轴</th><th>轴态</th><th>指令槽未完令</th><th>预览（只声明）</th></tr></thead>
              <tbody>
                {page.轴态.map((a) => {
                  const open = page.未完令.filter((c) => c.axis_id === a.id);
                  const gap = page.裂口.find((g) => g.axis_id === a.id);
                  return (
                    <tr key={a.id} style={gap ? { color: "var(--danger)" } : undefined}>
                      <td>{laneBadge(a)}</td>
                      <td>{stateZh(a.state)}</td>
                      <td>{openText(open)}</td>
                      <td>
                        <button type="button" className="ghost" disabled={busy} onClick={() => doPreview(a.id)}>
                          预览 {a.id}
                        </button>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
            {page.裂口.length === 0 && <p className="sub" style={{ marginTop: 10 }}>当前无裂口。</p>}
          </div>

          {preview && (
            <div className="panel">
              <h3 style={{ marginTop: 0 }}>第一拍 · 预览声明（未写库）</h3>
              <p className="sub" style={{ margin: 0 }}>
                预览 #{preview.预览号} · {preview.对读档.名称} · 将{preview.方向} · 让 {preview.将让} · 目标令 {JSON.stringify(preview.目标令)} · {previewAt}
              </p>
              <p className="sub" style={{ margin: "8px 0 0" }}>
                预览时轴态：{preview.轴态 ? stateZh(preview.轴态.state) : "?"}；未完令：{openText(preview.未完令)}；写脏库 {preview.写脏库 === false ? "否" : preview.写脏库}
              </p>
              <div className="row">
                <button type="button" disabled={busy} onClick={doCommit}>落账（第二拍）</button>
              </div>
            </div>
          )}

          {commitRes && (
            <div className="panel">
              <h3 style={{ marginTop: 0 }}>第二拍 · 落账后抄录</h3>
              <p className="sub" style={{ margin: 0 }}>
                落账号 #{commitRes.落账号} · {commitRes.方向} · 变更 {formatResult(commitRes.变更)}
              </p>
              <table>
                <thead><tr><th>轴</th><th>轴态</th><th>指令槽</th></tr></thead>
                <tbody>
                  <tr>
                    <td>{laneBadge(commitRes.轴态)}</td>
                    <td>{commitRes.轴态 ? stateZh(commitRes.轴态.state) : "?"}</td>
                    <td>{(commitRes.指令槽 || []).map((c) => `#${c.id} ${c.status}`).join("，")}</td>
                  </tr>
                </tbody>
              </table>
              <p className="sub" style={{ margin: "8px 0 0" }}>
                再对读：{commitRes.对齐 ? "已齐" : "仍裂"} · 裂口 {commitRes.裂口 ? commitRes.裂口.length : "?"} 处
              </p>
            </div>
          )}

          <div className="panel">
            <h3 style={{ marginTop: 0 }}>对读账（近 12）</h3>
            <table>
              <thead><tr><th>账</th><th>轴</th><th>权威</th><th>让路</th><th>阶段</th><th>对齐</th><th>备注</th></tr></thead>
              <tbody>
                {ledger.slice(0, 12).map((l) => (
                  <tr key={l.id}>
                    <td>#{l.id}</td><td>{l.axis_id}</td><td>{l.authority}</td><td>{l.direction}</td>
                    <td>{l.phase}</td><td>{l.aligned == null ? "—" : l.aligned ? "齐" : "裂"}</td><td>{l.note}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            {ledger.length === 0 && <p className="sub">还没有对读账。</p>}
          </div>

          {msg && <div className={"flash" + (bad ? " bad" : "")}>{msg}</div>}
        </>
      )}
    </div>
  );
}
