# -*- coding: utf-8 -*-
"""本轮重看的本地检查点；独立于平台的历史播放状态。"""
from contextlib import closing
import json
from pathlib import Path
import sqlite3


class ReplayProgress:
    def __init__(self, path=None):
        self.path = Path(path) if path is not None else (
            Path(__file__).resolve().parent.parent / "saves" / "replay_progress.sqlite3"
        )

    @staticmethod
    def key(user_id, course, job, job_info):
        video = json.dumps([
            str(job_info.get("knowledgeid", "")), str(job.get("objectid", "")),
            str(job.get("jobid", "")), str(job.get("mid", "")),
        ], ensure_ascii=False)
        return str(user_id), str(course["courseId"]), str(course["clazzId"]), video

    def _connect(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.path, timeout=10)
        try:
            connection.execute("""
                CREATE TABLE IF NOT EXISTS replay_progress (
                    account TEXT NOT NULL, course TEXT NOT NULL, clazz TEXT NOT NULL,
                    video TEXT NOT NULL, duration INTEGER NOT NULL,
                    position INTEGER NOT NULL, completed INTEGER NOT NULL,
                    PRIMARY KEY (account, course, clazz, video)
                )
            """)
        except Exception:
            connection.close()
            raise
        return connection

    def load(self, key, duration):
        with closing(self._connect()) as connection:
            row = connection.execute("""
                SELECT position, completed FROM replay_progress
                WHERE account=? AND course=? AND clazz=? AND video=? AND duration=?
            """, (*key, duration)).fetchone()
        if row is None:
            return 0, False
        return row[0], bool(row[1])

    def save(self, key, duration, position, completed):
        position = max(0, min(int(position), duration))
        completed = bool(completed and position == duration and duration > 0)
        # 每次写入使用独立连接和事务，多章节线程的检查点不会互相覆盖。
        with closing(self._connect()) as connection, connection:
            connection.execute("""
                INSERT INTO replay_progress VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (account, course, clazz, video) DO UPDATE SET
                    duration=excluded.duration,
                    position=CASE WHEN replay_progress.duration=excluded.duration
                        THEN MAX(replay_progress.position, excluded.position)
                        ELSE excluded.position END,
                    completed=CASE WHEN replay_progress.duration=excluded.duration
                        THEN MAX(replay_progress.completed, excluded.completed)
                        ELSE excluded.completed END
            """, (*key, duration, position, int(completed)))

    def reset_courses(self, user_id, courses):
        with closing(self._connect()) as connection, connection:
            connection.executemany("""
                DELETE FROM replay_progress WHERE account=? AND course=? AND clazz=?
            """, {(str(user_id), str(course["courseId"]), str(course["clazzId"]))
                  for course in courses})
