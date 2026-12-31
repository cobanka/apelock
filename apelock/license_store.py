# -*- coding: utf-8 -*-
"""授权中心存储适配器（P1）：SQLite 主存 + JSONL 兼容导出/导入。

设计目标：
* ``sqlite``（默认）： tenants / licenses / events / revocations / usage /
  audit_chain 六张表，按 tenant_id 隔离，10k 级统计走索引；
* ``jsonl``：完全沿用 state/ 下的 JSONL + 行文件，单进程千级兼容；
* 两种后端共享同一套方法，licserver 只依赖接口；
* JSONL 导入是**单向追加**，永不改写老文件（升级可回滚）。

审计链沿用 licserver 的 prev/hash 语义：body = json.dumps(记录除 prev/hash
外的字段, sort_keys=True)，hash = sha256(prev + body)。
"""
import datetime
import hashlib
from contextlib import closing, contextmanager
import json
import os
import shutil
import sqlite3
import threading

from .telemetry import aggregate, sanitize

BACKENDS = ("sqlite", "jsonl")


class StoreError(Exception):
    """存储层错误。"""


def _now() -> str:
    return datetime.datetime.now().isoformat(timespec="seconds")


def _digest(prev: str, body: str) -> str:
    return hashlib.sha256((prev + body).encode("utf-8")).hexdigest()


def _body(rec: dict) -> str:
    return json.dumps({k: v for k, v in rec.items()
                       if k not in ("prev", "hash", "tenant")},
                      ensure_ascii=False, sort_keys=True)


class LicenseStore:
    """多租户授权中心存储层。"""

    def __init__(self, state_dir: str = ".", backend: str = "sqlite",
                 tenant_id: str = "default", db_path: str = ""):
        if backend not in BACKENDS:
            raise StoreError("未知存储后端 %r（可选 %s）"
                             % (backend, "/".join(BACKENDS)))
        self.state_dir = os.path.abspath(state_dir or ".")
        os.makedirs(self.state_dir, exist_ok=True)
        self.backend = backend
        self.default_tenant = tenant_id or "default"
        self.db_path = db_path or os.path.join(self.state_dir, "center.db")
        self.lock = threading.RLock()
        self._jsonl_paths()
        if backend == "sqlite":
            self._init_sqlite()

    # ---------------------------------------------------------------- 路径

    def _jsonl_paths(self):
        self.events_path = os.path.join(self.state_dir, "events.jsonl")
        self.usage_path = os.path.join(self.state_dir, "usage.jsonl")
        self.revoke_path = os.path.join(self.state_dir, "revoke.txt")
        self.tenants_path = os.path.join(self.state_dir, "tenants.json")

    def _init_sqlite(self):
        self._db = sqlite3.connect(self.db_path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        # WAL + NORMAL：私有化中心是单进程追加写，避免每次事件都做
        # 全盘 fsync（Windows 上默认模式实测 ~40ms/条，1 万条不可接受）。
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute("PRAGMA synchronous=NORMAL")
        with self._db:
            self._db.executescript(
                "CREATE TABLE IF NOT EXISTS tenants ("
                " id TEXT PRIMARY KEY, name TEXT, token_hash TEXT, created TEXT);"
                "CREATE TABLE IF NOT EXISTS licenses ("
                " tenant TEXT, id TEXT, product TEXT, bind TEXT, expiry TEXT,"
                " not_before TEXT, features TEXT, ts TEXT,"
                " PRIMARY KEY (tenant, id));"
                "CREATE TABLE IF NOT EXISTS events ("
                " seq INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, tenant TEXT,"
                " action TEXT, payload TEXT, prev TEXT, hash TEXT);"
                "CREATE INDEX IF NOT EXISTS events_tenant_action"
                " ON events(tenant, action);"
                "CREATE TABLE IF NOT EXISTS revocations ("
                " seq INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, tenant TEXT,"
                " lic_id TEXT, reason TEXT);"
                "CREATE INDEX IF NOT EXISTS revocations_lic"
                " ON revocations(tenant, lic_id);"
                "CREATE TABLE IF NOT EXISTS usage ("
                " seq INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, tenant TEXT,"
                " license_id TEXT, product TEXT, event TEXT, feature TEXT,"
                " version TEXT, machine TEXT, day TEXT, cnt INTEGER);"
                "CREATE INDEX IF NOT EXISTS usage_tenant_day"
                " ON usage(tenant, day);"
                "CREATE TABLE IF NOT EXISTS audit_chain ("
                " tenant TEXT PRIMARY KEY, tail TEXT, updated TEXT);"
            )
            self._db.execute("INSERT OR IGNORE INTO tenants VALUES (?,?,?,?)",
                             (self.default_tenant, "default", "", _now()))
            self._db.execute(
                "INSERT OR IGNORE INTO audit_chain VALUES (?,?,?)",
                (self.default_tenant, "", _now()))

    @contextmanager
    def _tx(self):
        """SQLite 单连接事务（避免每次事件都开连接，Windows 上极慢）。"""
        with self.lock:
            try:
                yield self._db
                self._db.commit()
            except Exception:
                self._db.rollback()
                raise

    def close(self):
        if getattr(self, "_db", None) is not None:
            try:
                self._db.commit()
                self._db.close()
            finally:
                self._db = None

    # ---------------------------------------------------------------- 租户

    def create_tenant(self, tenant_id: str, name: str = "",
                      token: str = "") -> dict:
        if not tenant_id:
            raise StoreError("tenant_id 不能为空")
        token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest() \
            if token else ""
        row = {"id": tenant_id, "name": name or tenant_id,
               "token_hash": token_hash, "created": _now()}
        with self.lock:
            if self.backend == "sqlite":
                with self._tx() as db:
                    db.execute("INSERT OR REPLACE INTO tenants VALUES (?,?,?,?)",
                               (row["id"], row["name"], row["token_hash"],
                                row["created"]))
                    db.execute("INSERT OR IGNORE INTO audit_chain VALUES (?,?,?)",
                               (tenant_id, "", _now()))
            else:
                rows = self._read_json(self.tenants_path)
                rows = [r for r in rows if r.get("id") != tenant_id]
                rows.append(row)
                self._write_json(self.tenants_path, rows)
        return {k: v for k, v in row.items() if k != "token_hash"}

    def tenants(self) -> list:
        if self.backend == "sqlite":
            with self._tx() as db:
                return [{"id": r[0], "name": r[1], "created": r[3]}
                        for r in db.execute(
                            "SELECT id,name,token_hash,created FROM tenants"
                            " ORDER BY id")]
        return [{k: v for k, v in r.items() if k != "token_hash"}
                for r in self._read_json(self.tenants_path)] or [
                    {"id": self.default_tenant, "name": "default",
                     "created": ""}]

    def token_tenant(self, token: str) -> str:
        if not token:
            return ""
        digest = hashlib.sha256(token.encode("utf-8")).hexdigest()
        if self.backend == "sqlite":
            with self._tx() as db:
                row = db.execute(
                    "SELECT id FROM tenants WHERE token_hash=? AND token_hash!=''"
                    " ORDER BY id LIMIT 1", (digest,)).fetchone()
            return row[0] if row else ""
        for row in self._read_json(self.tenants_path):
            if row.get("token_hash") == digest:
                return row.get("id", "")
        return ""

    # ---------------------------------------------------------------- 事件

    def _tail(self, tenant: str) -> str:
        if self.backend == "sqlite":
            with self._tx() as db:
                row = db.execute(
                    "SELECT tail FROM audit_chain WHERE tenant=?",
                    (tenant,)).fetchone()
            return row[0] if row else ""
        tail = ""
        for r in self._read_json(self.tenants_path):
            if r.get("id") == tenant:
                return r.get("tail", "")
        return tail

    def _set_tail(self, tenant: str, tail: str):
        if self.backend == "sqlite":
            with self._tx() as db:
                db.execute("INSERT OR REPLACE INTO audit_chain VALUES (?,?,?)",
                           (tenant, tail, _now()))
            return
        rows = self._read_json(self.tenants_path)
        hit = False
        for r in rows:
            if r.get("id") == tenant:
                r["tail"] = tail
                hit = True
        if not hit:
            rows.append({"id": tenant, "name": tenant, "token_hash": "",
                         "created": _now(), "tail": tail})
        self._write_json(self.tenants_path, rows)

    def add_event(self, action: str, fields: dict,
                  tenant: str = None) -> dict:
        tenant = tenant or self.default_tenant
        rec = dict(fields or {})
        rec["action"] = action
        rec["ts"] = _now()
        body = _body(rec)
        with self.lock:
            prev = self._tail(tenant)
            rec["prev"] = prev
            rec["hash"] = _digest(prev, body)
            if self.backend == "sqlite":
                with self._tx() as db:
                    db.execute(
                        "INSERT INTO events(ts,tenant,action,payload,prev,hash)"
                        " VALUES (?,?,?,?,?,?)",
                        (rec["ts"], tenant, action,
                         json.dumps(rec, ensure_ascii=False, sort_keys=True),
                         prev, rec["hash"]))
                    if action == "issue":
                        db.execute(
                            "INSERT OR REPLACE INTO licenses VALUES (?,?,?,?,"
                            "?,?,?,?)",
                            (tenant, str(rec.get("id", "")),
                             str(rec.get("product", "")),
                             str(rec.get("bind", "")),
                             str(rec.get("expiry", "")),
                             str(rec.get("not_before", "")),
                             str(rec.get("features", "")), rec["ts"]))
                    if action == "revoke":
                        db.execute(
                            "INSERT INTO revocations(ts,tenant,lic_id,reason)"
                            " VALUES (?,?,?,?)",
                            (rec["ts"], tenant, str(rec.get("id", "")),
                             str(rec.get("reason", ""))))
                self._set_tail(tenant, rec["hash"])
            else:
                self._append_jsonl(
                    self.events_path,
                    {"tenant": tenant, **rec})
                if action == "revoke":
                    self._append_line(self.revoke_path,
                                      str(rec.get("id", "")))
                self._set_tail(tenant, rec["hash"])
        return rec

    def events(self, tenant: str = None, action: str = None,
               limit: int = 0) -> list:
        if self.backend == "sqlite":
            sql = "SELECT payload FROM events WHERE 1=1"
            args = []
            if tenant:
                sql += " AND tenant=?"
                args.append(tenant)
            if action:
                sql += " AND action=?"
                args.append(action)
            sql += " ORDER BY seq"
            if limit:
                sql += " LIMIT ?"
                args.append(int(limit))
            with self._tx() as db:
                rows = [json.loads(r[0]) for r in db.execute(sql, args)]
            return rows
        rows = self._read_jsonl(self.events_path)
        if tenant:
            rows = [r for r in rows if r.get("tenant") == tenant]
        if action:
            rows = [r for r in rows if r.get("action") == action]
        return rows[-int(limit):] if limit else rows

    def issued_rows(self, tenant: str = None) -> list:
        rows = self.events(tenant, "issue")
        if self.backend == "sqlite":
            return rows
        return [r for r in rows if r.get("action") == "issue"]

    def chain_ok(self, tenant: str = None) -> bool:
        tenants = [tenant] if tenant else [t["id"] for t in self.tenants()]
        for t in tenants:
            prev = ""
            for rec in self.events(t):
                if "hash" not in rec or "prev" not in rec:
                    return False
                if rec["prev"] != prev or rec["hash"] != _digest(
                        prev, _body(rec)):
                    return False
                prev = rec["hash"]
            if prev != self._tail(t):
                return False
        return True

    # ---------------------------------------------------------------- 吊销

    def is_revoked(self, lic_id: str, tenant: str = None) -> bool:
        if not lic_id:
            return False
        if self.backend == "sqlite":
            sql = "SELECT 1 FROM revocations WHERE lic_id=?"
            args = [lic_id]
            if tenant:
                sql += " AND tenant=?"
                args.append(tenant)
            with self._tx() as db:
                return db.execute(sql + " LIMIT 1", args).fetchone() \
                    is not None
        ids = set()
        for r in self._read_jsonl(self.events_path):
            if r.get("action") == "revoke" and (not tenant
                    or r.get("tenant") == tenant):
                ids.add(str(r.get("id", "")))
        if os.path.isfile(self.revoke_path):
            with open(self.revoke_path, encoding="utf-8") as f:
                for ln in f:
                    ln = ln.strip()
                    if ln and not ln.startswith("#"):
                        ids.add(ln.split()[0])
        return lic_id in ids

    def revoke(self, lic_id: str, reason: str = "",
               tenant: str = None) -> dict:
        return self.add_event("revoke", {"id": lic_id, "reason": reason},
                              tenant)

    # ---------------------------------------------------------------- 埋点

    def add_usage(self, rows, tenant: str = None):
        tenant = tenant or self.default_tenant
        clean = []
        for ev in rows or []:
            row = sanitize(ev)
            if not row.get("event"):
                continue
            row.setdefault("day", datetime.date.today().isoformat())
            clean.append(row)
        if not clean:
            return 0
        with self.lock:
            if self.backend == "sqlite":
                with self._tx() as db:
                    for row in clean:
                        db.execute(
                            "INSERT INTO usage(ts,tenant,license_id,product,"
                            "event,feature,version,machine,day,cnt)"
                            " VALUES (?,?,?,?,?,?,?,?,?,?)",
                            (_now(), tenant, row.get("license_id", ""),
                             row.get("product", ""), row.get("event", ""),
                             row.get("feature", ""), row.get("version", ""),
                             row.get("machine", ""), row.get("day", ""),
                             int(row.get("count") or 1)))
            else:
                self._append_jsonl(self.usage_path,
                                   {"tenant": tenant, **row},
                                   rows=clean)
        return len(clean)

    def usage(self, tenant: str = None) -> list:
        if self.backend == "sqlite":
            sql = ("SELECT license_id,product,event,feature,version,machine,"
                   "day,cnt FROM usage WHERE 1=1")
            args = []
            if tenant:
                sql += " AND tenant=?"
                args.append(tenant)
            with self._tx() as db:
                return [dict(zip(("license_id", "product", "event", "feature",
                                  "version", "machine", "day", "count"), r))
                        for r in db.execute(sql, args)]
        rows = self._read_jsonl(self.usage_path)
        return [r for r in rows if not tenant or r.get("tenant") == tenant]

    # ---------------------------------------------------------------- 报表

    def stats(self, tenant: str = None) -> dict:
        if self.backend == "sqlite":
            return self._stats_sqlite(tenant)
        issued = self.events(tenant, "issue")
        renewed = self.events(tenant, "renew")
        revoked = self.events(tenant, "revoke")
        revoked_ids = {str(r.get("id", "")) for r in revoked}
        issued_ids = [str(r.get("id", "")) for r in issued]
        active = [x for x in issued_ids if x not in revoked_ids]
        usage = self.usage(tenant)
        agg = aggregate(usage)
        churn = (round(100.0 * len(revoked_ids) / max(1, len(issued_ids)), 1)
                 if issued_ids else 0.0)
        return {
            "issued": len(issued),
            "renewed": len(renewed),
            "revoked": len(revoked_ids),
            "active_licenses": len(active),
            "churn_percent": churn,
            "usage": agg,
            "audit_rows": len(self.events(tenant)),
            "by_tenant": (self._tenant_breakdown()
                          if tenant is None else {tenant: {
                              "issued": len(issued),
                              "active": len(active)}}),
        }

    def _stats_sqlite(self, tenant: str) -> dict:
        """SQL 聚合路径：1 万条许可证不做逐行 JSON 解析。"""
        suffix = " AND tenant=?" if tenant else ""
        args = [tenant] if tenant else []

        def scalar(sql, extra=()):
            with self._tx() as db:
                row = db.execute(sql, list(args) + list(extra)).fetchone()
            return int(row[0]) if row else 0

        issued = scalar("SELECT COUNT(*) FROM events WHERE 1=1"
                        + suffix + " AND action='issue'")
        renewed = scalar("SELECT COUNT(*) FROM events WHERE 1=1"
                         + suffix + " AND action='renew'")
        revoked = scalar("SELECT COUNT(DISTINCT lic_id) FROM revocations"
                         " WHERE 1=1" + suffix)
        active_sql = ("SELECT COUNT(*) FROM licenses l WHERE 1=1"
                      + (" AND l.tenant=?" if tenant else "")
                      + " AND NOT EXISTS (SELECT 1 FROM revocations r"
                        " WHERE r.tenant=l.tenant AND r.lic_id=l.id)")
        active = scalar(active_sql)
        agg = {"total": 0, "by_event": {}, "by_feature": {},
               "by_license": {}, "by_day": {}, "machines": 0,
               "licenses": 0, "first_day": "", "last_day": ""}
        with self._tx() as db:
            for name, field in (("by_event", "event"),
                                ("by_feature", "feature"),
                                ("by_license", "license_id"),
                                ("by_day", "day")):
                for key, cnt, machines in db.execute(
                        "SELECT %s, SUM(cnt), COUNT(DISTINCT machine)"
                        " FROM usage WHERE 1=1%s GROUP BY %s"
                        % (field, suffix, field), args):
                    if not key:
                        continue
                    agg[name][key] = int(cnt or 0)
                    if field == "event":
                        agg["machines"] = max(agg["machines"],
                                              int(machines or 0))
            row = db.execute("SELECT SUM(cnt), COUNT(DISTINCT license_id),"
                             " MIN(day), MAX(day) FROM usage WHERE 1=1"
                             + suffix, args).fetchone()
            agg["total"] = int(row[0] or 0)
            agg["licenses"] = int(row[1] or 0)
            agg["first_day"] = row[2] or ""
            agg["last_day"] = row[3] or ""
        churn = (round(100.0 * revoked / max(1, issued), 1)
                 if issued else 0.0)
        return {
            "issued": issued, "renewed": renewed, "revoked": revoked,
            "active_licenses": active, "churn_percent": churn,
            "usage": agg, "audit_rows": scalar(
                "SELECT COUNT(*) FROM events WHERE 1=1" + suffix),
            "by_tenant": (self._tenant_breakdown()
                          if tenant is None else {tenant: {
                              "issued": issued, "active": active}}),
        }

    def _tenant_breakdown(self) -> dict:
        out = {}
        for t in self.tenants():
            tid = t["id"]
            rows = self.events(tid, "issue")
            revoked = {str(r.get("id", "")) for r in self.events(tid, "revoke")}
            out[tid] = {
                "issued": len(rows),
                "active": sum(1 for r in rows
                              if str(r.get("id", "")) not in revoked),
            }
        return out

    # ------------------------------------------------------------ 导入导出

    def export_jsonl(self, path: str) -> int:
        """把当前状态导出为单一 JSONL（每条带 _kind）。"""
        parent = os.path.dirname(os.path.abspath(path))
        if parent:
            os.makedirs(parent, exist_ok=True)
        rows = []
        for r in self.events():
            rows.append({"_kind": "event", **r})
        for r in self.usage():
            rows.append({"_kind": "usage", **r})
        for r in self.events(None, "revoke"):
            rows.append({"_kind": "revocation", "id": r.get("id", ""),
                         "reason": r.get("reason", ""),
                         "tenant": r.get("tenant", "")})
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            for row in rows:
                f.write(json.dumps(row, ensure_ascii=False, sort_keys=True)
                        + "\n")
        return len(rows)

    def import_jsonl(self, path: str) -> dict:
        """单向导入导出文件；按 hash 去重，绝不改写源文件。"""
        result = {"events": 0, "usage": 0, "skipped": 0}
        seen = {r.get("hash") for r in self.events() if r.get("hash")}
        with open(path, encoding="utf-8") as f:
            for ln in f:
                if not ln.strip():
                    continue
                try:
                    row = json.loads(ln)
                except ValueError:
                    result["skipped"] += 1
                    continue
                kind = row.get("_kind")
                if kind == "event":
                    if row.get("hash") in seen:
                        result["skipped"] += 1
                        continue
                    fields = {k: v for k, v in row.items()
                              if k not in ("_kind", "tenant", "prev", "hash")}
                    self.add_event(row.get("action", "import"), fields,
                                   row.get("tenant") or None)
                    seen.add(row.get("hash"))
                    result["events"] += 1
                elif kind == "usage":
                    self.add_usage([row], row.get("tenant") or None)
                    result["usage"] += 1
                else:
                    result["skipped"] += 1
        return result

    def backup(self, path: str) -> str:
        """备份为 SQLite 单文件 / JSONL 目录副本。"""
        path = os.path.abspath(path)
        parent = os.path.dirname(path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        if self.backend == "sqlite":
            with self.lock:
                self._db.commit()
                with closing(sqlite3.connect(path)) as dst:
                    self._db.backup(dst)
                    dst.commit()
        else:
            if os.path.exists(path):
                shutil.rmtree(path)
            shutil.copytree(self.state_dir, path)
        return path

    def restore(self, path: str) -> None:
        """从备份恢复（覆盖当前状态，先自动备份当前为 .pre-restore）。"""
        path = os.path.abspath(path)
        if not os.path.exists(path):
            raise StoreError("备份不存在: %s" % path)
        if self.backend == "sqlite":
            with self.lock:
                self.backup(self.db_path + ".pre-restore")
                self.close()
                shutil.copyfile(path, self.db_path)
                self._init_sqlite()
        else:
            dest = self.state_dir + ".pre-restore"
            if os.path.exists(dest):
                shutil.rmtree(dest)
            shutil.copytree(self.state_dir, dest)
            for name in os.listdir(self.state_dir):
                p = os.path.join(self.state_dir, name)
                if os.path.isfile(p):
                    os.remove(p)
            for name in os.listdir(path):
                shutil.copyfile(os.path.join(path, name),
                                os.path.join(self.state_dir, name))

    # ---------------------------------------------------------------- 工具

    @staticmethod
    def _read_json(path: str) -> list:
        if not os.path.isfile(path):
            return []
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            return data if isinstance(data, list) else []
        except (OSError, ValueError):
            return []

    @staticmethod
    def _write_json(path: str, rows: list) -> None:
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            json.dump(rows, f, ensure_ascii=False, indent=2, sort_keys=True)
            f.write("\n")
        os.replace(tmp, path)

    @staticmethod
    def _read_jsonl(path: str) -> list:
        if not os.path.isfile(path):
            return []
        out = []
        with open(path, encoding="utf-8", errors="replace") as f:
            for ln in f:
                if not ln.strip():
                    continue
                try:
                    out.append(json.loads(ln))
                except ValueError:
                    continue
        return out

    @staticmethod
    def _append_jsonl(path: str, row: dict, rows=None):
        with open(path, "a", encoding="utf-8") as f:
            for item in (rows if rows is not None else [row]):
                f.write(json.dumps(item, ensure_ascii=False, sort_keys=True)
                        + "\n")

    @staticmethod
    def _append_line(path: str, line: str):
        with open(path, "a", encoding="utf-8") as f:
            f.write(line + "\n")
