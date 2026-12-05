from __future__ import annotations

import json
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ACTIVE = ("queued", "running", "cancelling")
TERMINAL = ("succeeded", "failed", "cancelled", "needs_attention", "unknown")


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


class Conflict(ValueError):
    pass


class Store:
    def __init__(self, directory: Path):
        self.directory = directory
        directory.mkdir(parents=True, exist_ok=True)
        self.path = directory / "hub.sqlite3"
        with self.connect() as db:
            db.executescript("""
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS profiles (
                    id TEXT PRIMARY KEY, game TEXT NOT NULL, name TEXT NOT NULL,
                    instance_id TEXT NOT NULL UNIQUE, fingerprint TEXT NOT NULL,
                    timeout_seconds INTEGER NOT NULL, enabled INTEGER NOT NULL,
                    tasks TEXT NOT NULL, updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS runs (
                    id TEXT PRIMARY KEY, profile_id TEXT NOT NULL, game TEXT NOT NULL,
                    profile_name TEXT NOT NULL, status TEXT NOT NULL, created_at TEXT NOT NULL,
                    started_at TEXT, finished_at TEXT, message TEXT NOT NULL,
                    request_key TEXT UNIQUE, snapshot TEXT NOT NULL, items TEXT NOT NULL,
                    pid INTEGER, process_created REAL
                );
                CREATE UNIQUE INDEX IF NOT EXISTS one_active_profile ON runs(profile_id)
                    WHERE status IN ('queued','running','cancelling');
                CREATE INDEX IF NOT EXISTS run_queue ON runs(status, created_at);
                CREATE TABLE IF NOT EXISTS requests (
                    key TEXT PRIMARY KEY, run_id TEXT NOT NULL, profile_id TEXT NOT NULL
                );
                INSERT OR IGNORE INTO requests SELECT request_key,id,profile_id FROM runs WHERE request_key IS NOT NULL;
                CREATE TABLE IF NOT EXISTS events (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT NOT NULL,
                    timestamp TEXT NOT NULL, level TEXT NOT NULL, message TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS notifications (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT, event_key TEXT NOT NULL UNIQUE,
                    run_id TEXT, title TEXT NOT NULL, message TEXT NOT NULL,
                    level TEXT NOT NULL, created_at TEXT NOT NULL,
                    desktop_shown INTEGER NOT NULL DEFAULT 0
                );
            """)

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def setting(self, key: str, default=None):
        with self.connect() as db:
            row = db.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return json.loads(row[0]) if row else default

    def set_setting(self, key: str, value: Any):
        with self.connect() as db:
            db.execute("INSERT OR REPLACE INTO settings VALUES (?,?)", (key, json.dumps(value)))

    def profiles(self):
        with self.connect() as db:
            rows = db.execute("SELECT * FROM profiles ORDER BY updated_at, id").fetchall()
        return [self._profile(row) for row in rows]

    @staticmethod
    def _profile(row):
        result = dict(row)
        result["tasks"] = json.loads(result["tasks"])
        result["enabled"] = bool(result["enabled"])
        result["engine"] = "native" if result["instance_id"].startswith("native:") else "maaend" if result["game"] == "endfield" else "onedragon"
        return result

    def profile(self, profile_id: str):
        with self.connect() as db:
            row = db.execute("SELECT * FROM profiles WHERE id=?", (profile_id,)).fetchone()
        if not row:
            raise KeyError("任务配置不存在")
        return self._profile(row)

    def save_profile(self, instance: dict, fingerprint: str, timeout: int, enabled: bool, game: str = "endfield"):
        profile_id = game + "-" + instance["id"]
        with self.connect() as db:
            db.execute("""INSERT INTO profiles VALUES (?,?,?,?,?,?,?,?,?)
                ON CONFLICT(id) DO UPDATE SET name=excluded.name,
                fingerprint=excluded.fingerprint, timeout_seconds=excluded.timeout_seconds,
                enabled=excluded.enabled, tasks=excluded.tasks, updated_at=excluded.updated_at""",
                (profile_id, game, instance["name"], instance["id"], fingerprint,
                 timeout, int(enabled), json.dumps(instance["tasks"], ensure_ascii=False), now()))
        return self.profile(profile_id)

    def existing_request(self, key: str | None):
        if not key:
            return None
        with self.connect() as db:
            row = db.execute("SELECT run_id FROM requests WHERE key=?", (key,)).fetchone()
        return self.run(row[0]) if row else None

    def submit(self, profile: dict, snapshot: dict, request_key: str | None):
        run_id = uuid.uuid4().hex
        timestamp = now()
        items = [{**task, "status": "pending"} for task in profile["tasks"]]
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if request_key:
                existing = db.execute("SELECT run_id AS id, profile_id FROM requests WHERE key=?", (request_key,)).fetchone()
                if existing:
                    if existing["profile_id"] != profile["id"]:
                        raise Conflict("相同请求编号已经用于另一份配置")
                    return self.run(existing["id"]), True
            existing = db.execute("SELECT id FROM runs WHERE profile_id=? AND status IN ('queued','running','cancelling')",
                                  (profile["id"],)).fetchone()
            if existing:
                if request_key:
                    db.execute("INSERT INTO requests VALUES (?,?,?)", (request_key, existing["id"], profile["id"]))
                return self.run(existing["id"]), True
            db.execute("""INSERT INTO runs
                (id,profile_id,game,profile_name,status,created_at,message,request_key,snapshot,items)
                VALUES (?,?,?,?,?,?,?,?,?,?)""",
                (run_id, profile["id"], profile["game"], profile["name"], "queued", timestamp,
                 "已加入队列", request_key, json.dumps(snapshot, ensure_ascii=False), json.dumps(items, ensure_ascii=False)))
            db.execute("INSERT INTO events(run_id,timestamp,level,message) VALUES (?,?,?,?)",
                       (run_id, timestamp, "info", "任务已加入队列；执行范围以选定配置为准"))
            if request_key:
                db.execute("INSERT INTO requests VALUES (?,?,?)", (request_key, run_id, profile["id"]))
        return self.run(run_id), False

    def _run(self, row, internal=False):
        result = dict(row)
        result["items"] = json.loads(result["items"])
        if internal:
            result["snapshot"] = json.loads(result["snapshot"])
        else:
            result.pop("snapshot")
            result.pop("process_created")
        return result

    def run(self, run_id: str, internal=False):
        with self.connect() as db:
            row = db.execute("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone()
        if not row:
            raise KeyError("任务不存在")
        return self._run(row, internal)

    def runs(self, limit=50):
        with self.connect() as db:
            rows = db.execute("SELECT * FROM runs ORDER BY created_at DESC LIMIT ?", (limit,)).fetchall()
        return [self._run(row) for row in rows]

    def claim(self):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            hold = db.execute("SELECT value FROM settings WHERE key='queue_hold'", ()).fetchone()
            if hold and json.loads(hold[0]):
                return None
            if db.execute("SELECT 1 FROM runs WHERE status IN ('running','cancelling')").fetchone():
                return None
            row = db.execute("SELECT id FROM runs WHERE status='queued' ORDER BY created_at,id LIMIT 1").fetchone()
            if not row:
                return None
            db.execute("UPDATE runs SET status='running', started_at=?, message='正在检查运行条件' WHERE id=?", (now(), row[0]))
        return self.run(row[0], internal=True)

    def update(self, run_id, **values):
        allowed = {"items", "message", "pid", "process_created", "snapshot"}
        if not values.keys() <= allowed:
            raise ValueError("Unsupported update")
        for key in ("items", "snapshot"):
            if key in values:
                values[key] = json.dumps(values[key], ensure_ascii=False)
        with self.connect() as db:
            db.execute(f"UPDATE runs SET {','.join(key + '=?' for key in values)} WHERE id=?",
                       (*values.values(), run_id))

    @staticmethod
    def _notification(db, key, run_id, title, message, level):
        from .redact import redact
        db.execute('INSERT OR IGNORE INTO notifications(event_key,run_id,title,message,level,created_at) VALUES (?,?,?,?,?,?)',
                   (key, run_id, title[:100], redact(message)[:1000], level, now()))

    def notifications(self, after=None, pending=False):
        with self.connect() as db:
            cursor = db.execute('SELECT COALESCE(MAX(seq),0) FROM notifications').fetchone()[0]
            if pending:
                rows = db.execute('SELECT * FROM notifications WHERE desktop_shown=0 ORDER BY seq LIMIT 50').fetchall()
            elif after is None:
                rows = []  # Establish a baseline; don't replay historical balloons.
            else:
                rows = db.execute('SELECT * FROM notifications WHERE seq>? ORDER BY seq LIMIT 100', (after,)).fetchall()
                if rows:
                    cursor = rows[-1]['seq']  # More than 100 must be fetched next poll.
        return {'items':[dict(r) for r in rows], 'cursor':cursor}

    def driving_game(self):
        """A run is playing a game right now (running, not paused for the user)."""
        with self.connect() as db:
            rows = db.execute("SELECT items FROM runs WHERE status='running'").fetchall()
        return any(not any(item.get('status') == 'waiting_user' for item in json.loads(row['items']))
                   for row in rows)

    def mark_notification_shown(self, seq):
        with self.connect() as db:
            db.execute('UPDATE notifications SET desktop_shown=1 WHERE seq=?', (seq,))

    def notice(self, title, message, level='info'):
        with self.connect() as db:
            self._notification(db, 'notice:'+uuid.uuid4().hex, None, title, message, level)

    def event(self, run_id, message, level="info", *, notify=True):
        with self.connect() as db:
            cursor = db.execute("INSERT INTO events(run_id,timestamp,level,message) VALUES (?,?,?,?)", (run_id, now(), level, message[:2000]))
            if notify and level in ('warning','error'):
                self._notification(db, f'event:{cursor.lastrowid}', run_id, '任务需要留意' if level=='warning' else '任务出现错误', message, level)

    def events(self, run_id, after=0, limit=200):
        self.run(run_id)
        with self.connect() as db:
            return [dict(row) for row in db.execute("SELECT * FROM events WHERE run_id=? AND seq>? ORDER BY seq LIMIT ?",
                                                   (run_id, after, limit)).fetchall()]

    def cancel(self, run_id):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT status,profile_name FROM runs WHERE id=?", (run_id,)).fetchone()
            if not row:
                raise KeyError("任务不存在")
            if row[0] == "queued":
                items = json.loads(db.execute("SELECT items FROM runs WHERE id=?", (run_id,)).fetchone()[0])
                for item in items:
                    item["status"] = "cancelled"
                db.execute("UPDATE runs SET status='cancelled', finished_at=?, message='排队任务已取消',items=? WHERE id=?",
                           (now(), json.dumps(items, ensure_ascii=False), run_id))
                self._notification(db, f'run:{run_id}:cancelled', run_id, '任务已停止', row['profile_name']+'：排队任务已取消', 'info')
            elif row[0] == "running":
                db.execute("UPDATE runs SET status='cancelling', message='已请求停止，等待执行器确认' WHERE id=?", (run_id,))
        return self.run(run_id)

    def resolve(self, run_id, item_id, action):
        """Record the user's choice for an item paused as waiting_user; the executor applies it."""
        if action not in ("continue", "skip", "stop"):
            raise ValueError("处理方式只能是继续、跳过或停止")
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT status,items FROM runs WHERE id=?", (run_id,)).fetchone()
            if not row:
                raise KeyError("任务不存在")
            items = json.loads(row["items"])
            waiting = [item for item in items if item["id"] == item_id and item["status"] == "waiting_user"]
            if row["status"] != "running" or not waiting:
                raise Conflict("该项目当前没有在等待处理")
            waiting[0]["decision"] = action
            db.execute("UPDATE runs SET items=? WHERE id=?", (json.dumps(items, ensure_ascii=False), run_id))
        return self.run(run_id)

    def finish(self, run_id, status, message, level=None):
        if status not in TERMINAL:
            raise ValueError("Invalid terminal state")
        with self.connect() as db:
            row = db.execute("SELECT items,profile_name FROM runs WHERE id=?", (run_id,)).fetchone()
            items = json.loads(row[0])
            for item in items:
                if item["status"] in ("pending", "running", "idle", "waiting_user"):
                    item["status"] = ("unknown" if status == "unknown" or item["status"] == "running"
                                      else "cancelled" if status == "cancelled" else "skipped")
            db.execute("UPDATE runs SET status=?, message=?, finished_at=?, items=? WHERE id=?",
                       (status, message, now(), json.dumps(items, ensure_ascii=False), run_id))
            if status == "unknown":
                db.execute("INSERT OR REPLACE INTO settings VALUES ('queue_hold',?)", (json.dumps(message),))
            from .preferences import load as preferences
            if preferences(self)['theme'] == 'feiying':
                titles = {'succeeded':'绯英帮你搞定啦～','failed':'呜，绯英这里出错了','cancelled':'任务已停止',
                          'needs_attention':'绯英需要你看一眼','unknown':'任务结果待确认'}
            else:
                titles = {'succeeded':'任务已完成','failed':'任务出错','cancelled':'任务已停止',
                          'needs_attention':'任务需要处理','unknown':'任务结果待确认'}
            level = level or ('success' if status=='succeeded' else 'info' if status=='cancelled' else 'error' if status=='failed' else 'warning')
            self._notification(db, f'run:{run_id}:{status}', run_id, titles[status], row['profile_name']+'：'+message, level)
        self.event(run_id, message, "info" if status in ("succeeded", "cancelled") else "warning", notify=False)

    def recover(self):
        with self.connect() as db:
            rows = db.execute("SELECT id FROM runs WHERE status IN ('running','cancelling')").fetchall()
        for row in rows:
            self.finish(row[0], "unknown", "上次执行被中断。请确认自动化工具已停止后恢复队列；不会自动重试。")

    def resume(self):
        self.set_setting("queue_hold", None)
