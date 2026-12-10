from datetime import datetime
from pathlib import Path
import sqlite3
import sys

RUNTIME_DIR = (
    Path(sys.executable).resolve().parent
    if getattr(sys, "frozen", False)
    else Path(__file__).resolve().parent
)
DB_PATH = RUNTIME_DIR / "student_assistant.db"


def _get_connection() -> sqlite3.Connection:
  """Open a SQLite connection with dictionary-style row access."""
  conn = sqlite3.connect(DB_PATH)
  conn.row_factory = sqlite3.Row
  return conn


def init_db() -> None:
  """Create required tables in student_assistant.db if they do not exist."""
  with _get_connection() as conn:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS tasks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            course TEXT NOT NULL DEFAULT '',
            task_type TEXT NOT NULL,
            due_date TEXT NOT NULL,
            priority TEXT NOT NULL DEFAULT 'Medium',
            notes TEXT NOT NULL DEFAULT '',
            completed INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS quiz_results (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            topic TEXT NOT NULL,
            difficulty TEXT NOT NULL,
            score INTEGER NOT NULL,
            total_questions INTEGER NOT NULL,
            percentage REAL NOT NULL,
            taken_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS study_plans (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            daily_hours REAL NOT NULL,
            plan_json TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """
    )
    conn.commit()


def add_task(
    title: str,
    course: str,
    task_type: str,
    due_date: str,
    priority: str = "Medium",
    notes: str = "",
) -> int:
  """Insert a new exam or assignment deadline and return its row ID."""
  created_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
  with _get_connection() as conn:
    cursor = conn.execute(
        """
        INSERT INTO tasks (title, course, task_type, due_date, priority, notes, completed, created_at)
        VALUES (?, ?, ?, ?, ?, ?, 0, ?)
        """,
        (
            title.strip(),
            course.strip(),
            task_type,
            due_date,
            priority,
            notes.strip(),
            created_at,
        ),
    )
    conn.commit()
    return int(cursor.lastrowid)


def get_tasks(include_completed: bool = True) -> list[dict]:
  """Fetch study tasks ordered by completion status and nearest due date."""
  query = "SELECT * FROM tasks"
  if not include_completed:
    query += " WHERE completed = 0"
  query += " ORDER BY completed ASC, due_date ASC, id DESC"

  with _get_connection() as conn:
    rows = conn.execute(query).fetchall()
  return [dict(row) for row in rows]


def toggle_task_completed(task_id: int, completed: bool) -> None:
  """Update the completion state of a task."""
  with _get_connection() as conn:
    conn.execute(
        "UPDATE tasks SET completed = ? WHERE id = ?",
        (1 if completed else 0, task_id),
    )
    conn.commit()


def delete_task(task_id: int) -> None:
  """Delete a task by its ID."""
  with _get_connection() as conn:
    conn.execute("DELETE FROM tasks WHERE id = ?", (task_id,))
    conn.commit()


def save_quiz_result(
    topic: str, difficulty: str, score: int, total_questions: int
) -> int:
  """Persist a completed quiz attempt and return its row ID."""
  percentage = (
      round((score / total_questions) * 100.0, 2) if total_questions else 0.0
  )
  taken_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
  with _get_connection() as conn:
    cursor = conn.execute(
        """
        INSERT INTO quiz_results (topic, difficulty, score, total_questions, percentage, taken_at)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (topic.strip(), difficulty, score, total_questions, percentage, taken_at),
    )
    conn.commit()
    return int(cursor.lastrowid)


def get_quiz_results() -> list[dict]:
  """Return all quiz attempts in chronological order."""
  with _get_connection() as conn:
    rows = conn.execute(
        "SELECT * FROM quiz_results ORDER BY id ASC"
    ).fetchall()
  return [dict(row) for row in rows]


def clear_quiz_results() -> None:
  """Delete all saved quiz history records."""
  with _get_connection() as conn:
    conn.execute("DELETE FROM quiz_results")
    conn.commit()


def save_study_plan(plan_json: str, daily_hours: float) -> int:
  """Persist the latest AI-generated study plan."""
  created_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
  with _get_connection() as conn:
    cursor = conn.execute(
        """
        INSERT INTO study_plans (daily_hours, plan_json, created_at)
        VALUES (?, ?, ?)
        """,
        (daily_hours, plan_json, created_at),
    )
    conn.commit()
    return int(cursor.lastrowid)


def get_latest_study_plan() -> dict | None:
  """Retrieve the most recently generated study plan, if any."""
  with _get_connection() as conn:
    row = conn.execute(
        "SELECT * FROM study_plans ORDER BY id DESC LIMIT 1"
    ).fetchone()
  return dict(row) if row else None
