from datetime import date
import os
from pathlib import Path
import sys
import time
from dotenv import load_dotenv
from google import genai
from google.genai import types
from pydantic import BaseModel, Field

RUNTIME_DIR = (
    Path(sys.executable).resolve().parent
    if getattr(sys, "frozen", False)
    else Path(__file__).resolve().parent
)
_env_candidates = [
    RUNTIME_DIR / ".env",
    Path(getattr(sys, "_MEIPASS", RUNTIME_DIR)) / ".env",
]
for _env_path in _env_candidates:
  if _env_path.is_file():
    load_dotenv(dotenv_path=_env_path, override=False)
load_dotenv(override=False)

MAX_NOTES_CHARS = 60000
_MODELS_TO_TRY = [
    "gemini-3.6-flash",
    "gemini-3.5-flash",
    "gemini-3.5-flash-lite",
    "gemini-3.8-flash",
    "gemini-3.7-flash",
]
_NON_RETRYABLE_MARKERS = (
    "API_KEY_INVALID",
    "INVALID_ARGUMENT",
    "PERMISSION_DENIED",
    "401",
    "403",
)
_RETRYABLE_MARKERS = (
    "503",
    "UNAVAILABLE",
    "429",
    "RESOURCE_EXHAUSTED",
    "404",
    "NOT_FOUND",
    "500",
    "INTERNAL",
    "DEADLINE_EXCEEDED",
    "TIMEOUT",
)


# --- Pydantic Schemas ---
class MCQItem(BaseModel):
  question: str = Field(description="The multiple-choice question.")
  options: list[str] = Field(description="Exactly 4 answer choices.")
  correct_answer: str = Field(
      description="The exact text of the correct option from the options list."
  )
  explanation: str = Field(
      description="Brief explanation of why this answer is correct."
  )


class FlashcardItem(BaseModel):
  term: str = Field(description="Topic, subtopic, key concept, protocol, or formula.")
  definition: str = Field(
      description=(
          "Rich, thorough explanation (2-4 sentences) defining the concept,"
          " explaining how or why it works, and noting an example or key"
          " detail from the study notes."
      )
  )


class StudyMaterial(BaseModel):
  title: str = Field(description="A concise title for the study notes.")
  summary_points: list[str] = Field(
      description="8 to 12 key bullet points summarizing all core ideas across the notes."
  )
  flashcards: list[FlashcardItem] = Field(
      description=(
          "Comprehensive set of flashcards covering EVERY distinct topic,"
          " subtopic, protocol, algorithm, formula, and key term in the notes"
          " (generate 15 to 25 flashcards when the notes cover multiple topics)."
      )
  )
  quiz: list[MCQItem] = Field(
      description=(
          "At least 20 distinct multiple-choice questions strictly grounded in"
          " the notes, distributed across all topics."
      )
  )


class StudyDayPlan(BaseModel):
  day_label: str = Field(description="Day label such as 'Day 1 (Today)'.")
  date: str = Field(description="Calendar date in YYYY-MM-DD format.")
  focus_tasks: list[str] = Field(
      description="Upcoming exams or assignments targeted on this day."
  )
  recommended_hours: float = Field(
      description="Planned study hours for this day."
  )
  action_items: str = Field(
      description="Concrete study topics, practice tasks, and revision steps."
  )


class StudyPlan(BaseModel):
  overview: str = Field(
      description="Brief strategy summary explaining how deadlines are prioritized."
  )
  days: list[StudyDayPlan] = Field(
      description="Day-by-day revision schedule covering up to the next 7 days."
  )
  tips: list[str] = Field(
      description="3 practical study or time-management tips tailored to these deadlines."
  )


# --- Shared Gemini Client & Retry Helper ---
def _get_client() -> genai.Client:
  api_key = os.getenv("GEMINI_API_KEY")
  if not api_key:
    raise ValueError(
        "GEMINI_API_KEY not found. Please set it in your .env file."
    )
  return genai.Client(
      api_key=api_key,
      http_options=types.HttpOptions(timeout=90000),
  )


def _is_retryable_error(error: Exception) -> bool:
  """Return True if an API error warrants falling back to the next model."""
  msg = str(error).upper()
  if any(marker in msg for marker in _NON_RETRYABLE_MARKERS):
    return False
  return any(marker in msg for marker in _RETRYABLE_MARKERS)


def _generate_with_retry(
    contents: str | list,
    response_schema: type[BaseModel] | None = None,
    temperature: float = 0.3,
    max_output_tokens: int = 16384,
):
  """Call Gemini with automatic model fallback and transient retry handling."""
  client = _get_client()
  config_kwargs = {
      "temperature": temperature,
      "max_output_tokens": max_output_tokens,
  }
  if response_schema is not None:
    config_kwargs["response_mime_type"] = "application/json"
    config_kwargs["response_schema"] = response_schema

  config = types.GenerateContentConfig(**config_kwargs)
  last_error = None

  for attempt, model_name in enumerate(_MODELS_TO_TRY):
    try:
      response = client.models.generate_content(
          model=model_name,
          contents=contents,
          config=config,
      )
      if response_schema is not None:
        if response.parsed is not None:
          return response.parsed
        raise RuntimeError(f"Empty or truncated structured response from {model_name}")
      if response.text and response.text.strip():
        return response.text
      raise RuntimeError(f"Empty text response from {model_name}")
    except Exception as e:
      last_error = e
      if _is_retryable_error(e) or "EMPTY" in str(e).upper():
        time.sleep(0.5)
        continue
      raise e

  raise RuntimeError(
      f"All Gemini model attempts failed or were unavailable. Last error: {last_error}"
  )


def extract_notes_from_images(images: list[tuple[str, bytes, str]]) -> str:
  """Transcribe text, formulas, and diagrams from uploaded study note images."""
  if not images:
    raise ValueError("Please provide at least one image.")

  sections = []
  for idx, (filename, image_bytes, mime_type) in enumerate(images, start=1):
    prompt = (
        "Transcribe all printed or handwritten study notes, headings, bullet"
        " points, code, and mathematical formulas shown in this image accurately."
        " If the image contains diagrams, charts, or labeled figures, include a"
        " concise bullet summary of what they depict. Output clean plain text /"
        " Markdown only."
    )
    image_part = types.Part.from_bytes(data=image_bytes, mime_type=mime_type)
    extracted = _generate_with_retry(
        [prompt, image_part], response_schema=None, temperature=0.1
    )
    cleaned = (extracted or "").strip()
    if cleaned:
      sections.append(f"--- Image {idx}: {filename} ---\n{cleaned}")

  return "\n\n".join(sections)


# --- Module 1: Automated Study Kit Generator ---
def generate_study_kit(
    notes_text: str, num_questions: int = 20, difficulty: str = "Medium"
) -> StudyMaterial:
  """Generate comprehensive summary points, topic-wide flashcards, and >=20 MCQs."""
  target_questions = max(num_questions, 20)
  prompt = f"""
    You are an expert academic tutor. Analyze the ENTIRE provided student notes from start to finish and generate a thorough, complete study kit.

    REQUIREMENTS:
    1. KEY SUMMARY: Provide 8 to 12 clear bullet points covering every major section and idea in the notes.
    2. FLASHCARDS (COMPREHENSIVE): Look up EVERY distinct topic, subtopic, concept, protocol, algorithm, formula, and key term across the entire notes. Do NOT stop at 6 flashcards—create as many flashcards as needed to cover all topics (aim for 15 to 25 flashcards when the material has many topics). Each flashcard definition MUST be rich and detailed (2-4 sentences explaining what it is, how/why it works, and an example or key comparison from the notes).
    3. PRACTICE QUIZ: Generate EXACTLY {target_questions} non-repetitive, high-quality MCQ questions at {difficulty} difficulty, spread evenly across all topics in the notes. Each question must have 4 options and a clear explanation.
    4. Ground all content strictly in the provided study notes.

    STUDY NOTES:
    {notes_text[:MAX_NOTES_CHARS]}
    """
  return _generate_with_retry(prompt, response_schema=StudyMaterial)


# --- Module 2: Interactive AI Doubt Solver (Grounded Tutor Q&A) ---
def answer_student_doubt(
    notes_text: str,
    question: str,
    chat_history: list[dict] | None = None,
    attached_images: list[tuple[str, bytes, str]] | None = None,
) -> str:
  """Answer a student's follow-up question grounded in their notes and optional images."""
  recent_turns = (chat_history or [])[-8:]
  history_block = "\n".join(
      f"{turn['role'].upper()}: {turn['content']}" for turn in recent_turns
  )

  notes_block = (
      notes_text[:MAX_NOTES_CHARS]
      if notes_text.strip()
      else "No background notes uploaded; rely on the attached image(s) and student question."
  )

  prompt = f"""
    You are the Intelligent Student Assistant System (ISAS) AI Doubt Tutor.
    Answer the student's question clearly, step by step, and in simple student-friendly language.

    STRICT GROUNDING RULES:
    - Base your explanation primarily on the provided STUDY NOTES and any attached image(s).
    - If page or image markers like "--- Page X ---" or "--- Image X ---" appear in the notes, cite the relevant page/image in your answer.
    - If the student asks about something not covered in the notes (and no attached image shows it), clearly state what is missing from the uploaded notes before giving brief helpful context.
    - Use short examples or analogies when helpful.

    STUDY NOTES:
    {notes_block}

    RECENT CONVERSATION:
    {history_block or "None"}

    STUDENT QUESTION:
    {question or "Please explain the attached image(s) in simple terms."}
    """

  contents: str | list = prompt
  if attached_images:
    contents = [prompt] + [
        types.Part.from_bytes(data=img_bytes, mime_type=mime_type)
        for _, img_bytes, mime_type in attached_images
    ]

  answer = _generate_with_retry(contents, response_schema=None, temperature=0.3)
  return (answer or "").strip()


# --- Module 3: Smart Study Planner & Revision Schedule Generator ---
def generate_study_plan(
    tasks: list[dict],
    daily_hours: float = 3.0,
    current_date: str | None = None,
) -> StudyPlan:
  """Create a prioritized day-by-day revision schedule from upcoming deadlines."""
  if not tasks:
    raise ValueError("Please add at least one active deadline before generating a study plan.")

  today_str = current_date or date.today().isoformat()
  task_lines = []
  for idx, task in enumerate(tasks, start=1):
    course_part = f" [{task['course']}]" if task.get("course") else ""
    notes_part = f" | Notes: {task['notes']}" if task.get("notes") else ""
    task_lines.append(
        f"{idx}. {task['title']}{course_part} | Type: {task['task_type']} | "
        f"Due: {task['due_date']} | Priority: {task['priority']}{notes_part}"
    )

  formatted_tasks = "\n".join(task_lines)

  prompt = f"""
    You are an academic coach creating a realistic, day-by-day revision schedule for a student.
    - Today's date: {today_str}
    - Daily study budget: {daily_hours} hours per day
    - Prioritize exams and assignments that are due soonest and marked High priority.
    - Generate a practical schedule covering up to the next 7 days starting from {today_str} (or fewer days if all deadlines finish sooner).
    - Keep total recommended_hours per day within {daily_hours} hours.

    ACTIVE DEADLINES:
    {formatted_tasks}
    """
  return _generate_with_retry(prompt, response_schema=StudyPlan, temperature=0.2)
