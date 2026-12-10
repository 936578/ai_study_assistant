from datetime import date
import io
import mimetypes
import os
import socket
import altair as alt
import pandas as pd
import streamlit as st

from ai_engine import (
    RUNTIME_DIR,
    StudyPlan,
    answer_student_doubt,
    extract_notes_from_images,
    generate_study_kit,
    generate_study_plan,
)
from database import (
    add_task,
    clear_quiz_results,
    delete_task,
    get_latest_study_plan,
    get_quiz_results,
    get_tasks,
    init_db,
    save_quiz_result,
    save_study_plan,
    toggle_task_completed,
)
from drive_utils import download_from_google_drive
from pdf_utils import extract_text_from_pdf

st.set_page_config(
    page_title="Intelligent Student Assistant System (ISAS)",
    page_icon="🎓",
    layout="wide",
    initial_sidebar_state="auto",
)

# Mobile-friendly responsive spacing & touch targets
st.markdown(
    """
    <style>
    @media (max-width: 768px) {
        .block-container { padding: 1rem 0.75rem 2.5rem 0.75rem; }
        h1 { font-size: 1.55rem !important; }
        .stButton > button { min-height: 2.75rem; }
    }
    </style>
    """,
    unsafe_allow_html=True,
)

# Ensure SQLite database & tables exist on startup
init_db()


def _get_mobile_url() -> str:
  """Return the local Wi-Fi URL so phones on the same network can open ISAS."""
  port = os.getenv("ISAS_PORT", "8501")
  lan_ip = os.getenv("ISAS_LAN_IP")
  if not lan_ip:
    try:
      with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.connect(("8.8.8.8", 80))
        lan_ip = sock.getsockname()[0]
    except OSError:
      lan_ip = "127.0.0.1"
  return f"http://{lan_ip}:{port}"


def _init_session_state() -> None:
  """Initialize Streamlit session state keys cleanly."""
  defaults = {
      "study_kit": None,
      "quiz_submitted": False,
      "last_quiz_answers": {},
      "chat_messages": [],
      "notes_content": "",
      "source_name": "",
      "cached_pdf_key": None,
      "study_plan": None,
      "study_plan_meta": None,
  }
  for key, value in defaults.items():
    if key not in st.session_state:
      st.session_state[key] = value

  if st.session_state.study_plan is None:
    latest = get_latest_study_plan()
    if latest:
      try:
        st.session_state.study_plan = StudyPlan.model_validate_json(
            latest["plan_json"]
        )
        st.session_state.study_plan_meta = {
            "daily_hours": latest["daily_hours"],
            "created_at": latest["created_at"],
        }
      except Exception:
        pass


def _guess_image_mime(uploaded_file) -> str:
  """Return a valid MIME type for an uploaded or camera-captured image."""
  file_type = getattr(uploaded_file, "type", None)
  if file_type and file_type.startswith("image/"):
    return "image/jpeg" if file_type == "image/jpg" else file_type
  guessed, _ = mimetypes.guess_type(getattr(uploaded_file, "name", ""))
  if guessed and guessed.startswith("image/"):
    return guessed
  return "image/png"


def _render_sidebar() -> tuple[int, str]:
  """Render shared study material uploader and quiz settings in the sidebar."""
  with st.sidebar:
    st.header("📚 Study Material")
    input_mode = st.radio(
        "Input Source:",
        ["Upload PDF", "Upload Image(s)", "Google Drive", "Paste Text"],
        key="input_mode_radio",
    )

    if input_mode == "Upload PDF":
      uploaded_pdf = st.file_uploader(
          "Upload Lecture Notes (PDF)", type=["pdf"]
      )
      if uploaded_pdf is not None:
        file_key = (uploaded_pdf.name, uploaded_pdf.size)
        if st.session_state.cached_pdf_key != file_key:
          with st.spinner("Extracting text from PDF..."):
            extracted = extract_text_from_pdf(uploaded_pdf)
          st.session_state.notes_content = extracted
          st.session_state.source_name = uploaded_pdf.name
          st.session_state.cached_pdf_key = file_key

    elif input_mode == "Upload Image(s)":
      uploaded_images = st.file_uploader(
          "Upload Note Images (PNG, JPG, WEBP)",
          type=["png", "jpg", "jpeg", "webp"],
          accept_multiple_files=True,
      )
      use_camera = st.checkbox("Snap a photo with camera", value=False)
      camera_photo = (
          st.camera_input("Capture notes photo") if use_camera else None
      )

      image_files = list(uploaded_images or [])
      if camera_photo is not None:
        image_files.append(camera_photo)

      if image_files:
        st.image(
            [img.getvalue() for img in image_files],
            caption=[img.name for img in image_files],
            width="stretch",
        )
        if st.button("🔍 Extract Notes from Image(s)", width="stretch"):
          payload = [
              (img.name, img.getvalue(), _guess_image_mime(img))
              for img in image_files
          ]
          with st.spinner("Reading text, formulas & diagrams from image(s)..."):
            try:
              extracted = extract_notes_from_images(payload)
              if not extracted.strip():
                st.warning("No readable notes found in the uploaded image(s).")
              else:
                st.session_state.notes_content = extracted
                st.session_state.source_name = (
                    image_files[0].name
                    if len(image_files) == 1
                    else f"{len(image_files)} Note Images"
                )
                st.session_state.cached_pdf_key = None
            except Exception as e:
              st.error(f"Error reading image(s): {e}")

    elif input_mode == "Google Drive":
      drive_url = st.text_input(
          "Google Drive / Docs / Slides Link or ID",
          placeholder="https://drive.google.com/file/d/.../view",
      )
      with st.expander("Private file? (Optional OAuth Token)"):
        drive_token = st.text_input(
            "Google Drive Access Token",
            type="password",
            help="Required only if the file is not shared publicly.",
        )
      if st.button("☁️ Import from Google Drive", width="stretch"):
        if not drive_url.strip():
          st.warning("Please paste a Google Drive link or file ID.")
        else:
          with st.spinner("Downloading file from Google Drive..."):
            try:
              file_bytes, filename, mime_type = download_from_google_drive(
                  drive_url, access_token=drive_token
              )
              if mime_type == "application/pdf":
                extracted = extract_text_from_pdf(io.BytesIO(file_bytes))
              elif mime_type.startswith("image/"):
                extracted = extract_notes_from_images(
                    [(filename, file_bytes, mime_type)]
                )
              else:
                extracted = file_bytes.decode("utf-8", errors="replace")

              if not extracted.strip():
                st.warning("Downloaded file did not contain readable text.")
              else:
                st.session_state.notes_content = extracted
                st.session_state.source_name = f"Drive: {filename}"
                st.session_state.cached_pdf_key = None
            except Exception as e:
              st.error(f"Google Drive import failed: {e}")

    else:
      pasted = st.text_area(
          "Paste your notes or textbook text:",
          value=(
              st.session_state.notes_content
              if st.session_state.source_name == "Pasted Notes"
              else ""
          ),
          height=160,
          placeholder="Paste lecture notes, definitions, or chapter text...",
      )
      if pasted.strip():
        st.session_state.notes_content = pasted
        st.session_state.source_name = "Pasted Notes"
        st.session_state.cached_pdf_key = None

    if st.session_state.notes_content.strip():
      st.success(
          f"Loaded **{st.session_state.source_name}** "
          f"({len(st.session_state.notes_content):,} chars)"
      )
    else:
      st.info(
          "Upload a PDF, upload/snap note images, import from Google Drive, or"
          " paste notes."
      )

    st.divider()
    st.header("⚙️ Quiz Settings")
    num_questions = st.slider(
        "Number of Quiz Questions", min_value=20, max_value=40, value=20
    )
    difficulty = st.selectbox("Quiz Difficulty", ["Easy", "Medium", "Hard"])

    st.divider()
    with st.expander("📱 Mobile Access (Same Wi-Fi)"):
      mobile_url = _get_mobile_url()
      st.caption(
          "Open this link on your Android/iPhone browser (same Wi-Fi) and tap"
          " **Add to Home Screen** for an app-like experience:"
      )
      st.code(mobile_url, language=None)

    if not os.getenv("GEMINI_API_KEY"):
      with st.expander("🔑 Set Gemini API Key", expanded=True):
        api_key_input = st.text_input("GEMINI_API_KEY", type="password")
        if st.button("Save API Key", width="stretch"):
          if api_key_input.strip():
            os.environ["GEMINI_API_KEY"] = api_key_input.strip()
            env_file = RUNTIME_DIR / ".env"
            env_file.write_text(
                f"GEMINI_API_KEY={api_key_input.strip()}\n", encoding="utf-8"
            )
            st.success("API key saved! You can now use all AI modules.")
            st.rerun()

    st.divider()
    st.markdown(
        "**Tech Stack:** Python • Streamlit • Google Gemini API • SQLite • Pydantic"
    )

  return num_questions, difficulty


def _render_study_kit_tab(num_questions: int, difficulty: str) -> None:
  """Module 1: Automated Study Kit Generator (Summary, Flashcards, MCQ Quiz)."""
  st.subheader("📘 Automated Study Kit Generator")
  notes_content = st.session_state.notes_content

  if len(notes_content.strip()) < 100:
    st.info(
        "Upload a PDF, upload/snap note images, import from Google Drive, or"
        " paste at least 100 characters of study notes in the sidebar to"
        " generate summaries, flashcards, and quizzes."
    )

  if st.button(
      "✨ Generate Study Kit",
      type="primary",
      width="stretch",
      key="btn_generate_kit",
  ):
    if len(notes_content.strip()) < 100:
      st.warning("Please provide at least 100 characters of study material.")
    else:
      with st.spinner("AI is analyzing your notes and crafting your study kit..."):
        try:
          st.session_state.study_kit = generate_study_kit(
              notes_text=notes_content,
              num_questions=num_questions,
              difficulty=difficulty,
          )
          st.session_state.quiz_submitted = False
          st.session_state.last_quiz_answers = {}
          st.session_state.last_quiz_difficulty = difficulty
        except Exception as e:
          st.error(f"Error generating study kit: {e}")

  if st.session_state.study_kit:
    kit = st.session_state.study_kit
    st.divider()
    st.markdown(f"### 📖 {kit.title}")

    sub_summary, sub_cards, sub_quiz = st.tabs([
        f"📝 Key Summary ({len(kit.summary_points)})",
        f"🗂️ Flashcards ({len(kit.flashcards)})",
        f"🧠 Practice Quiz ({len(kit.quiz)})",
    ])

    with sub_summary:
      st.markdown("#### Core Takeaways")
      for point in kit.summary_points:
        st.markdown(f"- {point}")

    with sub_cards:
      st.markdown("#### Click any card to reveal the definition")
      cols = st.columns(2)
      for idx, card in enumerate(kit.flashcards):
        with cols[idx % 2]:
          with st.expander(f"📌 **{card.term}**"):
            st.write(card.definition)

    with sub_quiz:
      with st.form("quiz_form"):
        user_answers = {}
        for i, q in enumerate(kit.quiz):
          st.markdown(f"**Q{i + 1}. {q.question}**")
          user_answers[i] = st.radio(
              label=f"Select answer for Q{i + 1}:",
              options=q.options,
              key=f"q_{i}",
              index=None,
              label_visibility="collapsed",
          )
          st.write("")

        submitted = st.form_submit_button(
            "Submit & Grade Quiz", type="primary"
        )
        if submitted:
          score = sum(
              1
              for i, q in enumerate(kit.quiz)
              if user_answers.get(i) == q.correct_answer
          )
          quiz_difficulty = st.session_state.get(
              "last_quiz_difficulty", difficulty
          )
          save_quiz_result(
              topic=kit.title,
              difficulty=quiz_difficulty,
              score=score,
              total_questions=len(kit.quiz),
          )
          st.session_state.last_quiz_answers = dict(user_answers)
          st.session_state.quiz_submitted = True
          st.toast("Quiz score saved to Progress Tracker!", icon="✅")

      if st.session_state.quiz_submitted:
        score = 0
        st.divider()
        st.markdown("#### 📊 Quiz Results")
        saved_answers = st.session_state.last_quiz_answers

        for i, q in enumerate(kit.quiz):
          chosen = saved_answers.get(i)
          if chosen == q.correct_answer:
            score += 1
            st.success(f"**Q{i + 1}: Correct!** ({chosen})")
          else:
            st.error(
                f"**Q{i + 1}: Incorrect.** You chose: `{chosen}` | Correct:"
                f" `{q.correct_answer}`"
            )
          st.info(f"💡 **Explanation:** {q.explanation}")

        percentage = (score / len(kit.quiz)) * 100 if kit.quiz else 0
        st.metric(
            label="Final Score",
            value=f"{score} / {len(kit.quiz)}",
            delta=f"{percentage:.0f}%",
        )


def _render_tutor_tab() -> None:
  """Module 2: Interactive AI Doubt Solver grounded in notes & optional images."""
  header_col, action_col = st.columns([5, 1])
  with header_col:
    st.subheader("💬 AI Doubt Tutor (Chat with Your Notes & Images)")
    st.caption(
        "Ask follow-up questions grounded in your loaded notes (PDF, Image,"
        " Drive, or Text), or attach an image directly in chat."
    )
  with action_col:
    if st.button("🗑️ Clear Chat", width="stretch"):
      st.session_state.chat_messages = []
      st.rerun()

  notes_content = st.session_state.notes_content.strip()
  if not st.session_state.chat_messages:
    if len(notes_content) >= 20:
      st.info(
          f"Ready to help with **{st.session_state.source_name}**! Ask a"
          " question or attach a question/diagram image below."
      )
    else:
      st.info(
          "Load notes in the sidebar (PDF, Image, Google Drive, or Text), or"
          " attach an image directly in the chat bar below to ask a question."
      )

  chat_container = st.container()
  with chat_container:
    for msg in st.session_state.chat_messages:
      with st.chat_message(msg["role"]):
        if msg.get("images"):
          st.image(
              [img_bytes for _, img_bytes, _ in msg["images"]],
              caption=[name for name, _, _ in msg["images"]],
              width=280,
          )
        if msg.get("content"):
          st.markdown(msg["content"])

  submission = st.chat_input(
      "Ask a doubt or attach an image (PNG, JPG, WEBP)...",
      accept_file="multiple",
      file_type=["png", "jpg", "jpeg", "webp"],
  )
  if submission:
    question_text = (submission.text or "").strip()
    attached_files = list(submission.files or [])
    attached_images = [
        (f.name, f.getvalue(), _guess_image_mime(f)) for f in attached_files
    ]

    if not notes_content and not attached_images:
      st.warning(
          "Please load study notes in the sidebar or attach an image so I can"
          " help!"
      )
      return

    display_text = (
        question_text
        if question_text
        else "Please explain the attached image(s)."
    )
    st.session_state.chat_messages.append({
        "role": "user",
        "content": display_text,
        "images": attached_images,
    })
    with chat_container:
      with st.chat_message("user"):
        if attached_images:
          st.image(
              [img_bytes for _, img_bytes, _ in attached_images],
              caption=[name for name, _, _ in attached_images],
              width=280,
          )
        st.markdown(display_text)

      with st.chat_message("assistant"):
        with st.spinner("Analyzing your notes/image and preparing an explanation..."):
          try:
            reply = answer_student_doubt(
                notes_text=notes_content,
                question=display_text,
                chat_history=st.session_state.chat_messages[:-1],
                attached_images=attached_images,
            )
          except Exception as e:
            reply = f"Sorry, I ran into an error while answering: {e}"
        st.markdown(reply)

    st.session_state.chat_messages.append(
        {"role": "assistant", "content": reply}
    )


def _format_due_badge(due_date_str: str, completed: bool) -> str:
  """Return a human-readable due-date countdown label."""
  if completed:
    return "Completed"
  try:
    days_left = (date.fromisoformat(due_date_str) - date.today()).days
  except ValueError:
    return due_date_str

  if days_left < 0:
    return f"Overdue by {abs(days_left)}d"
  if days_left == 0:
    return "Due today"
  if days_left == 1:
    return "Due tomorrow"
  return f"In {days_left} days"


def _render_planner_tab() -> None:
  """Module 3: Smart Study Planner & SQLite Deadline Tracker."""
  st.subheader("📅 Smart Study Planner & Deadline Tracker")
  st.caption(
      "Log upcoming exams and assignments in SQLite, then let the AI build a"
      " prioritized day-by-day revision schedule."
  )

  left_col, right_col = st.columns([1, 1.35], gap="large")

  with left_col:
    st.markdown("#### ➕ Add Exam / Assignment")
    with st.form("add_task_form", clear_on_submit=True):
      title = st.text_input(
          "Title *", placeholder="e.g., Operating Systems Mid-Term"
      )
      course = st.text_input("Course / Subject", placeholder="e.g., CS301")
      col_a, col_b = st.columns(2)
      with col_a:
        task_type = st.selectbox(
            "Type", ["Exam", "Assignment", "Project", "Quiz", "Other"]
        )
      with col_b:
        priority = st.selectbox("Priority", ["High", "Medium", "Low"])
      due_date = st.date_input("Due Date", value=date.today())
      notes = st.text_area(
          "Topics / Notes (optional)",
          height=80,
          placeholder="Chapters 1-4, deadlocks, memory management...",
      )
      submitted = st.form_submit_button(
          "Save Deadline", type="primary", width="stretch"
      )
      if submitted:
        if not title.strip():
          st.warning("Please enter a title for the deadline.")
        else:
          add_task(
              title=title,
              course=course,
              task_type=task_type,
              due_date=due_date.isoformat(),
              priority=priority,
              notes=notes,
          )
          st.toast("Deadline saved to SQLite!", icon="📌")
          st.rerun()

  with right_col:
    header_l, header_r = st.columns([2, 1])
    with header_l:
      st.markdown("#### 📋 Tracked Deadlines")
    with header_r:
      show_completed = st.checkbox("Show completed", value=True)

    tasks = get_tasks(include_completed=show_completed)
    if not tasks:
      st.info("No deadlines logged yet. Add an exam or assignment on the left.")
    else:
      for task in tasks:
        is_done = bool(task["completed"])
        badge = _format_due_badge(task["due_date"], is_done)
        course_label = f" • {task['course']}" if task["course"] else ""
        title_display = f"~~{task['title']}~~" if is_done else f"**{task['title']}**"

        with st.container(border=True):
          c1, c2, c3 = st.columns([5, 1.3, 0.9])
          with c1:
            st.markdown(
                f"{title_display}{course_label}  \n"
                f"`{task['task_type']}` • `{task['priority']} Priority` • "
                f"Due `{task['due_date']}` (**{badge}**)"
            )
            if task["notes"]:
              st.caption(task["notes"])
          with c2:
            btn_label = "↩️ Reopen" if is_done else "✅ Done"
            if st.button(
                btn_label, key=f"toggle_{task['id']}", width="stretch"
            ):
              toggle_task_completed(task["id"], not is_done)
              st.rerun()
          with c3:
            if st.button(
                "🗑️", key=f"delete_{task['id']}", width="stretch"
            ):
              delete_task(task["id"])
              st.rerun()

  st.divider()
  st.markdown("#### 🧠 AI Day-by-Day Revision Schedule")
  active_tasks = get_tasks(include_completed=False)

  ctrl_col1, ctrl_col2 = st.columns([1.2, 1])
  with ctrl_col1:
    daily_hours = st.slider(
        "Daily Study Hours Available",
        min_value=1.0,
        max_value=12.0,
        value=3.0,
        step=0.5,
    )
  with ctrl_col2:
    st.write("")
    st.write("")
    generate_clicked = st.button(
        "✨ Generate AI Revision Schedule",
        type="primary",
        width="stretch",
    )

  if generate_clicked:
    if not active_tasks:
      st.warning("Add at least one active (incomplete) deadline first.")
    else:
      with st.spinner("Generating your personalized revision schedule..."):
        try:
          plan = generate_study_plan(
              tasks=active_tasks,
              daily_hours=daily_hours,
          )
          save_study_plan(plan.model_dump_json(), daily_hours=daily_hours)
          st.session_state.study_plan = plan
          st.session_state.study_plan_meta = {
              "daily_hours": daily_hours,
              "created_at": "Just now",
          }
        except Exception as e:
          st.error(f"Error generating study schedule: {e}")

  plan: StudyPlan | None = st.session_state.study_plan
  if plan:
    meta = st.session_state.study_plan_meta or {}
    if meta:
      st.caption(
          f"Saved schedule ({meta.get('daily_hours', daily_hours)} hrs/day • "
          f"Generated: {meta.get('created_at', '')})"
      )
    st.info(f"**Strategy Overview:** {plan.overview}")

    for day in plan.days:
      targets = ", ".join(day.focus_tasks) if day.focus_tasks else "General Review"
      with st.expander(
          f"📆 {day.day_label} ({day.date}) — {day.recommended_hours:g} hrs | {targets}",
          expanded=True,
      ):
        st.markdown(day.action_items)

    if plan.tips:
      st.markdown("**💡 Study Tips**")
      for tip in plan.tips:
        st.markdown(f"- {tip}")


def _render_progress_tab() -> None:
  """Module 4: Quiz Score History & Progress Analytics."""
  st.subheader("📊 Quiz Score History & Progress Tracker")
  st.caption(
      "Every completed quiz is automatically saved to SQLite so you can track"
      " your improvement over time."
  )

  results = get_quiz_results()
  if not results:
    st.info(
        "No quiz results recorded yet. Complete a Practice Quiz in the **Study"
        " Kit Generator** tab to start tracking your progress."
    )
    return

  df = pd.DataFrame(results)
  df["attempt"] = range(1, len(df) + 1)
  df["score_label"] = df.apply(
      lambda r: f"{r['score']} / {r['total_questions']}", axis=1
  )

  total_quizzes = len(df)
  avg_pct = df["percentage"].mean()
  best_pct = df["percentage"].max()
  latest_pct = df.iloc[-1]["percentage"]

  m1, m2, m3, m4 = st.columns(4)
  m1.metric("Quizzes Taken", total_quizzes)
  m2.metric("Average Score", f"{avg_pct:.1f}%")
  m3.metric("Best Score", f"{best_pct:.1f}%")
  m4.metric("Latest Score", f"{latest_pct:.1f}%")

  st.markdown("#### 📈 Score Trend Over Attempts")
  chart = (
      alt.Chart(df)
      .mark_line(point=True)
      .encode(
          x=alt.X("attempt:O", title="Quiz Attempt #"),
          y=alt.Y(
              "percentage:Q",
              title="Score (%)",
              scale=alt.Scale(domain=[0, 100]),
          ),
          tooltip=[
              alt.Tooltip("attempt:O", title="Attempt #"),
              alt.Tooltip("topic:N", title="Topic"),
              alt.Tooltip("difficulty:N", title="Difficulty"),
              alt.Tooltip("score_label:N", title="Score"),
              alt.Tooltip("percentage:Q", title="Percentage (%)", format=".1f"),
              alt.Tooltip("taken_at:N", title="Completed At"),
          ],
      )
      .properties(height=300)
  )
  st.altair_chart(chart, width="stretch")

  st.markdown("#### 🗂️ Attempt History")
  display_df = (
      df[["attempt", "topic", "difficulty", "score_label", "percentage", "taken_at"]]
      .sort_values("attempt", ascending=False)
      .rename(
          columns={
              "attempt": "Attempt #",
              "topic": "Study Topic",
              "difficulty": "Difficulty",
              "score_label": "Score",
              "percentage": "Percentage (%)",
              "taken_at": "Date & Time",
          }
      )
  )
  st.dataframe(display_df, width="stretch", hide_index=True)

  with st.expander("⚠️ Manage Quiz History"):
    st.warning("This permanently deletes all saved quiz attempts from SQLite.")
    if st.button("Clear All Quiz History"):
      clear_quiz_results()
      st.rerun()


def main() -> None:
  _init_session_state()

  st.title("🎓 Intelligent Student Assistant System (ISAS)")
  st.caption(
      "4-Module Academic Assistant: Automated Study Kit Generator • AI Doubt"
      " Tutor • Smart Deadline Planner • SQLite Progress Analytics"
  )

  num_questions, difficulty = _render_sidebar()

  tab_kit, tab_tutor, tab_planner, tab_progress = st.tabs([
      "📘 Study Kit Generator",
      "💬 AI Doubt Tutor",
      "📅 Smart Study Planner",
      "📊 Progress Tracker",
  ])

  with tab_kit:
    _render_study_kit_tab(num_questions=num_questions, difficulty=difficulty)

  with tab_tutor:
    _render_tutor_tab()

  with tab_planner:
    _render_planner_tab()

  with tab_progress:
    _render_progress_tab()


if __name__ == "__main__":
  main()
