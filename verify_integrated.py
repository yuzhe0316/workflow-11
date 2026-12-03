"""整合版端到端验收：起服务 → 用团队的校园二手交易规格跑通 → 验证报告导出。"""
import json
import sys
import threading
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from app import WorkbenchServer  # noqa: E402
from workflow.engine import WorkflowEngine  # noqa: E402
from workflow.provider import DemoProvider  # noqa: E402
from workflow.store import RunStore  # noqa: E402
import tempfile  # noqa: E402

SPEC = """项目：校园二手交易小程序（第一版）
范围：发布商品、浏览商品、下单联系
功能：
- 发布商品：填标题、价格、图片，提交后进入审核
- 浏览商品：列表 + 搜索 + 详情页
- 下单联系：点"我想要"生成订单占位，展示卖家联系方式
约束：两周内上线第一版；先做 H5，不接支付；并发量按校园规模估
验收：三个功能各自能走通，审核和下单有异常提示"""

engine = WorkflowEngine(RunStore(Path(tempfile.mkdtemp()) / "x.sqlite3"), DemoProvider())
server = WorkbenchServer(0, engine, "demo", {"economy": "demo", "balanced": "demo", "strong": "demo"})
threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
port = server.server_port
BASE = f"http://127.0.0.1:{port}"


def call(method, path, payload=None, raw=False):
    body = json.dumps(payload).encode() if payload is not None else None
    request = urllib.request.Request(
        BASE + path, data=body, method=method,
        headers={"Content-Type": "application/json", "X-Actor": "host"})
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            data = response.read()
            if raw:
                return response.status, data
            return response.status, json.loads(data) if data else None
    except urllib.error.HTTPError as exc:
        payload = exc.read()
        try:
            return exc.code, json.loads(payload)
        except ValueError:
            return exc.code, payload


print("1) 流程模板接口（我们的能力）")
status, catalog = call("GET", "/api/workflows")
print(f"   {status} 模板 {len(catalog['templates'])} 套")

print("2) 建运行（团队规格）")
status, run = call("POST", "/api/runs", {"title": "校园二手交易", "idea": SPEC})
print(f"   {status} {run.get('id')}")

print("3) 推进到底")
steps = 0
for _ in range(60):
    if run["status"] in ("completed", "cancelled"):
        break
    actions = run.get("allowed_actions") or []
    if not actions:
        break
    action = "approve" if run["status"] == "waiting_human" else (
        "advance" if "advance" in actions else actions[0])
    status, run = call("POST", f"/api/runs/{run['id']}/actions", {
        "action": action, "expected_version": run["version"], "note": "推进"})
    steps += 1
    if status not in (200, 202):
        print("   失败:", action, status, run)
        break

print(f"   {steps} 步 → {run['status']} / {run['node']}")
print(f"   门禁: {[(g['id'], g['passed']) for g in run.get('gates', [])]}")

spec_art = next((a for a in run["artifacts"] if a["kind"] == "specification"), None)
if spec_art:
    reqs = spec_art["content"]["requirements"]
    print(f"   需求 {len(reqs)} 条:")
    for row in reqs[:4]:
        print(f"     {row['title']}")

print("4) Word 报告导出（团队能力）")
status, blob = call("GET", f"/api/runs/{run['id']}/report.docx", raw=True)
print(f"   {status}  {len(blob)} 字节  是 docx: {blob[:2] == b'PK'}")

print("5) 门禁 evidence（我们补的）")
gates = run.get("gates", [])
has_evidence = all(c.get("evidence") for g in gates for c in g.get("checks", []))
has_id = all(c.get("id") for g in gates for c in g.get("checks", []))
print(f"   每项有 id: {has_id} | 每项有 evidence: {has_evidence}")
if gates:
    sample = gates[0]["checks"][0]
    print(f"   样例: {sample.get('id')} → {sample.get('evidence')}")

print("6) 事件因果（我们的契约）")
events = run.get("events", [])
with_parent = sum(1 for e in events if e.get("parent_id"))
print(f"   {len(events)} 条事件，{with_parent} 条带 parent_id")

server.shutdown()
print("\n完成")
