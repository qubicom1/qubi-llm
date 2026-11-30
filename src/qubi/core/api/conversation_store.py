"""대화 히스토리 저장소.

ChatGPT/Claude 스타일 사이드바 — 사용자별 대화 목록과 메시지를 SQLite에 영구 저장.
"""

from __future__ import annotations

import json
import sqlite3
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_DB_PATH = Path(__file__).resolve().parents[4] / "data" / "conversations.db"


@dataclass
class Project:
    project_id: str
    user: str
    name: str
    description: str
    icon: str
    color: str
    system_prompt: str
    spec_filter: str
    created_at: float
    updated_at: float
    conversation_count: int = 0


@dataclass
class Conversation:
    conversation_id: str
    user: str
    title: str
    created_at: float
    updated_at: float
    message_count: int = 0
    project_id: str | None = None


@dataclass
class StoredMessage:
    message_id: str
    conversation_id: str
    role: str
    content: str
    created_at: float
    sources: list[dict] = field(default_factory=list)
    validation: dict | None = None
    image_path: str | None = None


class ConversationStore:
    """SQLite 기반 대화/메시지 저장소."""

    _SCHEMA = """
    CREATE TABLE IF NOT EXISTS projects (
        project_id      TEXT PRIMARY KEY,
        user            TEXT NOT NULL,
        name            TEXT NOT NULL,
        description     TEXT NOT NULL DEFAULT '',
        icon            TEXT NOT NULL DEFAULT '📁',
        color           TEXT NOT NULL DEFAULT '#6366f1',
        system_prompt   TEXT NOT NULL DEFAULT '',
        spec_filter     TEXT NOT NULL DEFAULT '',
        created_at      REAL NOT NULL,
        updated_at      REAL NOT NULL
    );
    CREATE INDEX IF NOT EXISTS idx_proj_user_updated
        ON projects(user, updated_at DESC);

    CREATE TABLE IF NOT EXISTS conversations (
        conversation_id TEXT PRIMARY KEY,
        user            TEXT NOT NULL,
        title           TEXT NOT NULL,
        created_at      REAL NOT NULL,
        updated_at      REAL NOT NULL,
        project_id      TEXT,
        FOREIGN KEY (project_id) REFERENCES projects(project_id) ON DELETE SET NULL
    );
    CREATE INDEX IF NOT EXISTS idx_conv_user_updated
        ON conversations(user, updated_at DESC);
    CREATE INDEX IF NOT EXISTS idx_conv_project
        ON conversations(project_id, updated_at DESC);

    CREATE TABLE IF NOT EXISTS messages (
        message_id      TEXT PRIMARY KEY,
        conversation_id TEXT NOT NULL,
        role            TEXT NOT NULL,
        content         TEXT NOT NULL,
        created_at      REAL NOT NULL,
        sources         TEXT,
        validation      TEXT,
        image_path      TEXT,
        FOREIGN KEY (conversation_id) REFERENCES conversations(conversation_id)
            ON DELETE CASCADE
    );
    CREATE INDEX IF NOT EXISTS idx_msg_conv
        ON messages(conversation_id, created_at);
    """

    def __init__(self, db_path: Path | str | None = None) -> None:
        self._db_path = Path(db_path) if db_path else DEFAULT_DB_PATH
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        # 마이그레이션을 스키마 적용 전에 먼저 — _SCHEMA 가 project_id 인덱스를 만들기 때문.
        self._migrate_add_project_id()
        with sqlite3.connect(self._db_path) as conn:
            conn.executescript(self._SCHEMA)
            conn.commit()

    def _migrate_add_project_id(self) -> None:
        with sqlite3.connect(self._db_path) as conn:
            # conversations 테이블이 아직 없으면 마이그레이션 불필요
            row = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='conversations'"
            ).fetchone()
            if not row:
                return
            cols = [r[1] for r in conn.execute("PRAGMA table_info(conversations)").fetchall()]
            if "project_id" not in cols:
                conn.execute("ALTER TABLE conversations ADD COLUMN project_id TEXT")
                conn.commit()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self._db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    # ---------- Project ----------
    def create_project(
        self,
        user: str,
        name: str,
        *,
        description: str = "",
        icon: str = "📁",
        color: str = "#6366f1",
        system_prompt: str = "",
        spec_filter: str = "",
    ) -> Project:
        pid = str(uuid.uuid4())
        now = time.time()
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO projects (project_id, user, name, description, icon, color,"
                " system_prompt, spec_filter, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (pid, user, name[:200], description[:1000], icon[:8], color[:32],
                 system_prompt, spec_filter[:500], now, now),
            )
            conn.commit()
        return Project(pid, user, name, description, icon, color, system_prompt,
                       spec_filter, now, now, 0)

    def list_projects(self, user: str) -> list[Project]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT p.*, "
                "  (SELECT COUNT(*) FROM conversations c WHERE c.project_id = p.project_id) AS cnt "
                "FROM projects p WHERE p.user = ? "
                "ORDER BY p.updated_at DESC",
                (user,),
            ).fetchall()
        return [
            Project(
                project_id=r["project_id"],
                user=r["user"],
                name=r["name"],
                description=r["description"] or "",
                icon=r["icon"] or "📁",
                color=r["color"] or "#6366f1",
                system_prompt=r["system_prompt"] or "",
                spec_filter=r["spec_filter"] or "",
                created_at=r["created_at"],
                updated_at=r["updated_at"],
                conversation_count=r["cnt"] or 0,
            )
            for r in rows
        ]

    def get_project(self, project_id: str, user: str) -> Project | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM projects WHERE project_id = ? AND user = ?",
                (project_id, user),
            ).fetchone()
        if not row:
            return None
        return Project(
            project_id=row["project_id"], user=row["user"], name=row["name"],
            description=row["description"] or "", icon=row["icon"] or "📁",
            color=row["color"] or "#6366f1",
            system_prompt=row["system_prompt"] or "",
            spec_filter=row["spec_filter"] or "",
            created_at=row["created_at"], updated_at=row["updated_at"],
        )

    def update_project(self, project_id: str, user: str, **fields) -> bool:
        allowed = {"name", "description", "icon", "color", "system_prompt", "spec_filter"}
        updates = {k: v for k, v in fields.items() if k in allowed and v is not None}
        if not updates:
            return False
        cols = ", ".join(f"{k} = ?" for k in updates)
        params = list(updates.values()) + [time.time(), project_id, user]
        with self._connect() as conn:
            cur = conn.execute(
                f"UPDATE projects SET {cols}, updated_at = ? WHERE project_id = ? AND user = ?",
                params,
            )
            conn.commit()
            return cur.rowcount > 0

    def delete_project(self, project_id: str, user: str, *, cascade_conversations: bool = False) -> bool:
        with self._connect() as conn:
            if cascade_conversations:
                conn.execute(
                    "DELETE FROM conversations WHERE project_id = ? AND user = ?",
                    (project_id, user),
                )
            cur = conn.execute(
                "DELETE FROM projects WHERE project_id = ? AND user = ?",
                (project_id, user),
            )
            conn.commit()
            return cur.rowcount > 0

    # ---------- Conversation ----------
    def create_conversation(
        self,
        user: str,
        title: str = "새 대화",
        *,
        project_id: str | None = None,
    ) -> Conversation:
        cid = str(uuid.uuid4())
        now = time.time()
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO conversations (conversation_id, user, title, created_at, updated_at, project_id)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (cid, user, title, now, now, project_id),
            )
            if project_id:
                conn.execute(
                    "UPDATE projects SET updated_at = ? WHERE project_id = ?",
                    (now, project_id),
                )
            conn.commit()
        return Conversation(cid, user, title, now, now, 0, project_id)

    def list_conversations(
        self,
        user: str,
        limit: int = 100,
        *,
        project_id: str | None | object = ...,
    ) -> list[Conversation]:
        """project_id 필터:
        - 미지정 (default): 모든 대화
        - None: project_id IS NULL (프로젝트 없음)
        - 문자열: 해당 프로젝트
        """
        with self._connect() as conn:
            if project_id is ...:  # all
                rows = conn.execute(
                    "SELECT c.*, "
                    "  (SELECT COUNT(*) FROM messages m WHERE m.conversation_id = c.conversation_id) AS msg_count "
                    "FROM conversations c WHERE c.user = ? "
                    "ORDER BY c.updated_at DESC LIMIT ?",
                    (user, limit),
                ).fetchall()
            elif project_id is None:
                rows = conn.execute(
                    "SELECT c.*, "
                    "  (SELECT COUNT(*) FROM messages m WHERE m.conversation_id = c.conversation_id) AS msg_count "
                    "FROM conversations c WHERE c.user = ? AND c.project_id IS NULL "
                    "ORDER BY c.updated_at DESC LIMIT ?",
                    (user, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT c.*, "
                    "  (SELECT COUNT(*) FROM messages m WHERE m.conversation_id = c.conversation_id) AS msg_count "
                    "FROM conversations c WHERE c.user = ? AND c.project_id = ? "
                    "ORDER BY c.updated_at DESC LIMIT ?",
                    (user, project_id, limit),
                ).fetchall()
        return [
            Conversation(
                conversation_id=r["conversation_id"],
                user=r["user"],
                title=r["title"],
                created_at=r["created_at"],
                updated_at=r["updated_at"],
                message_count=r["msg_count"] or 0,
                project_id=r["project_id"],
            )
            for r in rows
        ]

    def get_conversation(self, conversation_id: str, user: str) -> Conversation | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM conversations WHERE conversation_id = ? AND user = ?",
                (conversation_id, user),
            ).fetchone()
        if not row:
            return None
        return Conversation(
            conversation_id=row["conversation_id"],
            user=row["user"],
            title=row["title"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            project_id=row["project_id"] if "project_id" in row.keys() else None,
        )

    def move_conversation(self, conversation_id: str, user: str, project_id: str | None) -> bool:
        with self._connect() as conn:
            cur = conn.execute(
                "UPDATE conversations SET project_id = ?, updated_at = ? "
                "WHERE conversation_id = ? AND user = ?",
                (project_id, time.time(), conversation_id, user),
            )
            conn.commit()
            return cur.rowcount > 0

    def rename_conversation(self, conversation_id: str, user: str, title: str) -> bool:
        with self._connect() as conn:
            cur = conn.execute(
                "UPDATE conversations SET title = ?, updated_at = ? "
                "WHERE conversation_id = ? AND user = ?",
                (title[:200], time.time(), conversation_id, user),
            )
            conn.commit()
            return cur.rowcount > 0

    def delete_conversation(self, conversation_id: str, user: str) -> bool:
        with self._connect() as conn:
            cur = conn.execute(
                "DELETE FROM conversations WHERE conversation_id = ? AND user = ?",
                (conversation_id, user),
            )
            conn.commit()
            return cur.rowcount > 0

    def touch(self, conversation_id: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE conversations SET updated_at = ? WHERE conversation_id = ?",
                (time.time(), conversation_id),
            )
            conn.commit()

    # ---------- Messages ----------
    def add_message(
        self,
        *,
        conversation_id: str,
        role: str,
        content: str,
        sources: list[dict] | None = None,
        validation: dict | None = None,
        image_path: str | None = None,
        user: str | None = None,
    ) -> StoredMessage:
        mid = str(uuid.uuid4())
        now = time.time()
        with self._connect() as conn:
            # 부모 conversation 이 존재하는지 먼저 확인. 없으면 — 클라이언트가 stale
            # conversation_id 를 보냈거나, 동시 삭제와 경합한 경우 — 메시지를 잃지 않도록
            # 자동으로 복구한다 (user 가 알려진 경우에만; 모르면 graceful no-op 으로
            # FK 에러 대신 의미있는 경고를 남긴다).
            exists = conn.execute(
                "SELECT 1 FROM conversations WHERE conversation_id = ?",
                (conversation_id,),
            ).fetchone()
            if not exists:
                if user:
                    title_seed = (content or "").strip().splitlines()[:1]
                    title = (title_seed[0][:60] if title_seed else "복구된 대화")
                    conn.execute(
                        "INSERT INTO conversations (conversation_id, user, title,"
                        " created_at, updated_at, project_id) VALUES (?, ?, ?, ?, ?, NULL)",
                        (conversation_id, user, title, now, now),
                    )
                else:
                    import logging as _logging
                    _logging.getLogger("qubi.conversation_store").warning(
                        "add_message: conversation_id %s 없음 — 메시지 저장 생략",
                        conversation_id,
                    )
                    return StoredMessage(
                        message_id=mid,
                        conversation_id=conversation_id,
                        role=role,
                        content=content,
                        created_at=now,
                        sources=sources or [],
                        validation=validation,
                        image_path=image_path,
                    )
            conn.execute(
                "INSERT INTO messages (message_id, conversation_id, role, content,"
                " created_at, sources, validation, image_path) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    mid,
                    conversation_id,
                    role,
                    content,
                    now,
                    json.dumps(sources or [], ensure_ascii=False),
                    json.dumps(validation, ensure_ascii=False) if validation else None,
                    image_path,
                ),
            )
            conn.execute(
                "UPDATE conversations SET updated_at = ? WHERE conversation_id = ?",
                (now, conversation_id),
            )
            conn.commit()
        return StoredMessage(
            message_id=mid,
            conversation_id=conversation_id,
            role=role,
            content=content,
            created_at=now,
            sources=sources or [],
            validation=validation,
            image_path=image_path,
        )

    def list_messages(self, conversation_id: str) -> list[StoredMessage]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM messages WHERE conversation_id = ? ORDER BY created_at ASC",
                (conversation_id,),
            ).fetchall()
        out: list[StoredMessage] = []
        for r in rows:
            try:
                sources = json.loads(r["sources"]) if r["sources"] else []
            except Exception:
                sources = []
            try:
                validation = json.loads(r["validation"]) if r["validation"] else None
            except Exception:
                validation = None
            out.append(StoredMessage(
                message_id=r["message_id"],
                conversation_id=r["conversation_id"],
                role=r["role"],
                content=r["content"],
                created_at=r["created_at"],
                sources=sources,
                validation=validation,
                image_path=r["image_path"],
            ))
        return out

    def delete_last_assistant_message(self, conversation_id: str) -> bool:
        """가장 최근 assistant 메시지 삭제 (재생성용)."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT message_id FROM messages WHERE conversation_id = ? AND role = 'assistant' "
                "ORDER BY created_at DESC LIMIT 1",
                (conversation_id,),
            ).fetchone()
            if not row:
                return False
            conn.execute("DELETE FROM messages WHERE message_id = ?", (row["message_id"],))
            conn.commit()
        return True


conversation_store = ConversationStore()
