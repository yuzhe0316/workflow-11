"""Project releases have independent run journals. Switching the default never rewrites one."""
import json
from zipfile import BadZipFile

from .browser_evidence import current_evidence


def install(store):
    """Keep stable numbers even for branches, concurrent starts and deleted versions."""
    with store._write_connection() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS version_projects (
            project TEXT PRIMARY KEY, head TEXT, high INTEGER NOT NULL)""")
        db.execute("""CREATE TABLE IF NOT EXISTS version_entries (
            run_id TEXT PRIMARY KEY REFERENCES runs(id) ON DELETE CASCADE,
            project TEXT NOT NULL REFERENCES version_projects(project),
            serial INTEGER NOT NULL, parent TEXT, UNIQUE(project, serial))""")
        db.execute("""CREATE TABLE IF NOT EXISTS version_protection (
            project TEXT PRIMARY KEY REFERENCES version_projects(project) ON DELETE CASCADE,
            failed TEXT NOT NULL REFERENCES version_entries(run_id) ON DELETE CASCADE,
            safe TEXT NOT NULL REFERENCES version_entries(run_id) ON DELETE CASCADE)""")
        # The failed event and the shortcut change commit together. Never displace a
        # newer branch or a manual selection made while the package was being checked.
        db.execute("""CREATE TRIGGER IF NOT EXISTS protect_project_version AFTER INSERT ON events
            WHEN json_extract(NEW.event,'$.type')='node.failed'
             AND json_extract(NEW.event,'$.details.recovery_base.id') IS NOT NULL
            BEGIN
              INSERT OR REPLACE INTO version_protection(project,failed,safe)
              SELECT p.project,NEW.run_id,v.run_id FROM version_projects p
                JOIN version_entries v ON v.project=p.project JOIN runs r ON r.id=v.run_id
                WHERE p.head=NEW.run_id AND v.run_id=json_extract(NEW.event,'$.details.recovery_base.id')
                AND r.version=json_extract(NEW.event,'$.details.recovery_base.version')
                AND json_extract(r.snapshot,'$.package.sha256')=json_extract(NEW.event,'$.details.recovery_base.sha256');
              UPDATE version_projects SET head=json_extract(NEW.event,'$.details.recovery_base.id')
                WHERE head=NEW.run_id AND changes()=1;
            END""")
        # Only index metadata. Historical run journals, receipts and events stay unchanged.
        rows = db.execute("""SELECT r.id, json_extract(snapshot,'$.budget_parent'),
                  json_extract(snapshot,'$.source_id'), f.family
            FROM runs r LEFT JOIN request_families f ON r.id=f.run_id
            WHERE NOT EXISTS (SELECT 1 FROM version_entries v WHERE v.run_id=r.id)
              AND json_extract(snapshot,'$.flow')='whitebox'
              AND json_extract(snapshot,'$.variant') IN ('custom','resource','finance','rest')
            ORDER BY json_extract(snapshot,'$.created_at'),r.rowid""").fetchall()
        for run, prior, old_source, family in rows:
            parent = prior or old_source or None
            entry = db.execute("SELECT project FROM version_entries WHERE run_id=?", (parent,)).fetchone()
            project = family or (entry[0] if entry else run)
            db.execute("INSERT OR IGNORE INTO version_projects VALUES(?,NULL,0)", (project,))
            db.execute("UPDATE version_projects SET high=high+1,head=? WHERE project=?", (run,project))
            db.execute("INSERT INTO version_entries SELECT ?,project,high,? FROM version_projects WHERE project=?",
                       (run,parent,project))
        # A few older snapshots only stored source_id. Link their recorded usage
        # without inventing requests from the period before metering existed.
        if rows:
            db.execute("""INSERT OR IGNORE INTO request_families(run_id,family,cap,limits)
                SELECT v.run_id,v.project,
                    COALESCE(f.cap,json_extract(r.snapshot,'$.request_limit'),50),
                    COALESCE(f.limits,json_extract(r.snapshot,'$.limits'),'{}')
                FROM version_entries v JOIN version_projects p ON p.project=v.project
                JOIN runs r ON r.id=p.head LEFT JOIN request_families f ON f.run_id=p.head
                WHERE p.high>1""")
        # The parent already exists when a branch is created. Do not depend on trigger ordering.
        db.execute("""CREATE TRIGGER IF NOT EXISTS index_project_version AFTER INSERT ON runs
            WHEN json_extract(NEW.snapshot,'$.flow')='whitebox'
              AND json_extract(NEW.snapshot,'$.variant') IN ('custom','resource','finance','rest')
            BEGIN
              SELECT CASE WHEN json_extract(NEW.snapshot,'$.budget_parent') IS NOT NULL AND
                NOT EXISTS(SELECT 1 FROM version_entries WHERE run_id=json_extract(NEW.snapshot,'$.budget_parent'))
                THEN RAISE(ABORT,'version parent missing') END;
              INSERT OR IGNORE INTO version_projects SELECT NEW.id,NULL,0
                WHERE json_extract(NEW.snapshot,'$.budget_parent') IS NULL;
              UPDATE version_projects SET high=high+1,head=NEW.id WHERE project=COALESCE(
                (SELECT project FROM version_entries WHERE run_id=json_extract(NEW.snapshot,'$.budget_parent')),NEW.id);
              INSERT INTO version_entries SELECT NEW.id,project,high,json_extract(NEW.snapshot,'$.budget_parent')
                FROM version_projects WHERE head=NEW.id;
            END""")
        db.execute("""CREATE TRIGGER IF NOT EXISTS forget_project_version AFTER DELETE ON version_entries
            BEGIN
              UPDATE version_projects SET head=(SELECT run_id FROM version_entries
                WHERE project=OLD.project ORDER BY (run_id=OLD.parent) DESC, serial DESC LIMIT 1)
                WHERE project=OLD.project AND head=OLD.run_id;
              DELETE FROM version_projects WHERE project=OLD.project AND head IS NULL;
            END""")


def index(store, run_id=None):
    sql = """SELECT v.run_id,v.project,v.serial,v.parent,p.head,b.serial
             FROM version_entries v JOIN version_projects p ON p.project=v.project
             LEFT JOIN version_entries b ON b.run_id=v.parent AND b.project=v.project"""
    with store._connection() as db:
        rows = db.execute(sql + (" WHERE v.run_id=?" if run_id else ""), (run_id,) if run_id else ())
        return {r: dict(project=k, number=n, parent=b, head=h, parent_number=m) for r,k,n,b,h,m in rows}


def recovery_base(engine, state):
    """Follow only the selected parent chain and admit independently verifiable archives."""
    from . import experience
    if not state.get("budget_parent"):
        return None
    entries = index(engine.store)
    here = entries.get(state["id"])
    if not here or here["head"] != state["id"]:
        return None
    key, seen = here["parent"], {state["id"]}
    while key and key not in seen:
        seen.add(key)
        entry = entries.get(key)
        if not entry or entry["project"] != here["project"]:
            break
        try:
            prior = engine.store.get(key)
            if (prior and compatible(prior, state) and _delivery(prior) == "verified"
                    and experience.eligible(prior, engine.root)):
                return dict(id=key, version=prior["version"], sha256=prior["package"]["sha256"])
        except (OSError, ValueError, TypeError, AttributeError, KeyError, IndexError, BadZipFile, EOFError, RuntimeError):
            pass  # A damaged candidate cannot supersede the failed branch.
        key = entry["parent"]
    return None


def protection(store, run_id):
    with store._connection() as db:
        row = db.execute("""SELECT f.run_id,f.serial,b.run_id,b.serial FROM version_protection a
            JOIN version_projects p ON p.project=a.project AND p.head=a.safe
            JOIN version_entries f ON f.run_id=a.failed
            JOIN version_entries b ON b.run_id=a.safe
            WHERE a.failed=? OR a.safe=?""", (run_id,run_id)).fetchone()
    if row:
        return dict(failed=row[0], failed_number=row[1], safe=row[2], safe_number=row[3])


def _delivery(state):
    if state["status"] != "completed" or not (state.get("package") or {}).get("verified"):
        return None
    if state["variant"] == "custom":
        return "verified" if current_evidence(state) else "preview"
    return state.get("delivery_status", "preview")


def requirement_delta(old, new, compatible=True):
    """DOM entry points outlive row numbers. Matching a label alone never transfers a test."""
    def index_rows(items, origin):
        return {(origin if not compatible else "", r.get("element") or r["id"]):r for r in items}

    def clause(row):
        return {k:row.get(k) for k in ("title","acceptance","element","priority","api_assertions",
                                        "browser_assertions","http_assertions","catalog")} if row else None

    left, right = index_rows(old,"before"), index_rows(new,"after")
    changes, reusable = [], {}
    for key in dict.fromkeys([*left,*right]):
        before, after = left.get(key), right.get(key)
        same = before and after and clause(before) == clause(after)
        if same:
            reusable[before["id"]] = after["id"]
        if not same or before["id"] != after["id"]:
            labels = dict.fromkeys(r["id"] for r in (before,after) if r)
            changes.append(dict(name=" → ".join(labels), before=clause(before), after=clause(after),
                                renumbered=bool(same)))
    return dict(changes=changes, matching=reusable)


def compatible(old, new):
    return old["variant"] == new["variant"] and all(
        (old.get("architecture") or {}).get(k) == (new.get("architecture") or {}).get(k)
        for k in ("kind","domain","data"))


def _commitments(state):
    proposal = state.get("architecture") or {}
    mapping = {r["expectation"]: sorted(r.get("contracts", []))
               for r in (state.get("spec") or {}).get("mapping", [])
               if isinstance(r, dict) and isinstance(r.get("expectation"), str)}
    result = {}
    for key, label in (("roles", "使用角色"), ("operations", "业务动作"), ("acceptance", "验收预期")):
        for text in proposal.get(key) or []:
            if isinstance(text, str):
                result[label + " · " + text] = dict(contracts=mapping.get(text, []) if key == "acceptance" else [])
    return result


def _diff(old, new):
    # Keep the final registration for each file, including post-review repairs.
    def files(state):
        return {a["path"][9:]:a["sha256"] for a in state["artifacts"]
                if a["path"].startswith("solution/") and a["kind"] == "code"
                and a["path"] != "solution/backend/instance.txt"}

    def delta(left, right):
        return [dict(name=name, before=left.get(name), after=right.get(name))
                for name in sorted(left.keys() | right.keys()) if left.get(name) != right.get(name)]

    same = compatible(old, new)
    requirements = None
    if _done(new, "spec") and _done(old, "spec"):
        requirements = requirement_delta(old["spec"]["requirements"], new["spec"]["requirements"], same)
    return dict(commitments=delta(_commitments(old), _commitments(new)),
                files=delta(files(old), files(new)) if _done(new, "coding") and _done(old, "coding") else None,
                requirements=requirements["changes"] if requirements else None,
                matching=len(requirements["matching"]) if requirements else 0,
                architecture_changed=not same)


def _done(state, stage):
    return any(n["id"] == stage and n["status"] == "completed" for n in state["nodes"])


def history(store, run_id, base=None, target=None):
    """Load only the chosen pair of full snapshots. Summaries never contain source or prompts."""
    with store._connection() as db:
        db.execute("BEGIN")
        rows = db.execute("""SELECT v.run_id,v.serial,v.parent,p.head,
                json_extract(r.snapshot,'$.title'),json_extract(r.snapshot,'$.status'),
                json_extract(r.snapshot,'$.variant'), json_extract(r.snapshot,'$.created_at'),
                json_extract(r.snapshot,'$.package.sha256'), json_extract(r.snapshot,'$.revision'),
                json_extract(r.snapshot,'$.source_id'),json_extract(r.snapshot,'$.baseline.parent')
            FROM version_entries v JOIN version_projects p ON p.project=v.project
            JOIN runs r ON r.id=v.run_id
            WHERE v.project=(SELECT project FROM version_entries WHERE run_id=?)
            ORDER BY v.serial DESC""", (run_id,)).fetchall()
        if not rows:
            raise ValueError("此项目没有可读取的版本记录。")
        entries = [dict(id=r,number=n,parent=b,title=t,status=s,variant=v,created_at=d,sha256=sha,
                        note=note,mode="replan" if b and not source else "increment" if incremental else "reuse" if source else "first")
                   for r,n,b,_,t,s,v,d,sha,note,source,incremental in rows]
        parents = {row["id"]:row["parent"] for row in entries}
        target = target or run_id
        base = base or (parents.get(target) if parents.get(target) in parents else None)
        if target not in parents or (base and base not in parents):
            raise ValueError("仅能比较本项目中仍保留的版本。")
        def load(key):
            return json.loads(db.execute("SELECT snapshot FROM runs WHERE id=?", (key,)).fetchone()[0])
        chosen = load(target)
        return dict(head=rows[0][3], versions=entries, target=target, base=base, delivery=_delivery(chosen),
                    diff=_diff(load(base),chosen) if base else None)


def restore(engine, run_id, data):
    """Move only the project shortcut, with compare-and-swap and a sealed package check."""
    target, expected = data.get("target"), data.get("head")
    if not isinstance(target,str) or not isinstance(expected,str) or len(target)>60 or len(expected)>60:
        raise ValueError("请选择要恢复的版本。")
    with engine._lock(target):
        entry = index(engine.store, run_id).get(run_id)
        other = index(engine.store, target).get(target)
        if not entry or not other or entry["project"] != other["project"]:
            raise ValueError("只能恢复当前项目中的版本。")
        state = engine._load(target)
        if _delivery(state) != "verified" or state["package"]["sha256"] != data.get("sha256"):
            raise ValueError("仅支持恢复已有完整验收记录的正式版本。")
        engine.package_bytes(target)
        with engine.store._write_connection() as db:
            changed = db.execute("""UPDATE version_projects SET head=? WHERE project=? AND head=?
                AND EXISTS(SELECT 1 FROM version_entries v JOIN runs r ON r.id=v.run_id
                  WHERE v.project=version_projects.project AND v.run_id=? AND r.version=?)""",
                (target,entry["project"],expected,target,state["version"])).rowcount
            if not changed:
                raise ValueError("项目或交付状态已更新，请重新打开版本记录。")
    return dict(head=target, previous=expected)

