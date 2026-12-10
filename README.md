# Intelligent Student Assistant System (ISAS)

The **Intelligent Student Assistant System (ISAS)** is a 4-module academic assistant (**AI Doubt Tutor**, **Automated Study Kit Generator**, **Smart Deadline Planner**, and **SQLite Progress Analytics**) powered by **Transfer Learning (Gemini LLM)** and **Python**.

It transforms static lecture PDFs and study notes into an interactive learning workspace while persisting deadlines, revision schedules, and quiz performance in a lightweight SQLite database.

---

## Core Modules

1. **Automated Study Kit Generator (`📘 Study Kit Generator`)**
   - Extracts text with page/image markers from uploaded PDFs, note images/camera photos, Google Drive links (PDF, Docs, Slides, Images, Text), or pasted notes.
   - Uses structured LLM outputs (Pydantic schemas) to generate key summary takeaways, interactive term-definition flashcards, and configurable self-graded MCQ quizzes.
2. **AI Doubt Tutor (`💬 AI Doubt Tutor`)**
   - Conversational Q&A assistant grounded directly in the student's loaded notes (PDF, Image, Drive, or Text), with support for attaching question/diagram images directly in chat.
   - Supports follow-up questions and cites page/image markers from extracted notes (e.g., *"Explain closures from page 4 in simple terms"*).
3. **Smart Deadline Planner (`📅 Smart Study Planner`)**
   - Logs upcoming exams, assignments, projects, and quizzes in SQLite (`student_assistant.db`) with due dates, priority levels, and notes.
   - Uses Gemini LLM to generate a prioritized, day-by-day revision schedule tailored to available daily study hours.
4. **SQLite Progress Analytics (`📊 Progress Tracker`)**
   - Automatically saves every completed quiz score into SQLite.
   - Displays KPI metrics (Quizzes Taken, Average Score, Best Score, Latest Score), an interactive score trend chart, and a full attempt history table.

---

## Project Structure

```text
intelligent-student-assistant/
├── app.py                  # Multi-module Streamlit dashboard (4 tabs)
├── ai_engine.py            # Study kit, multimodal AI Tutor, Image OCR, and Study Plan generator
├── pdf_utils.py            # PDF text extraction utility
├── drive_utils.py          # Google Drive / Docs / Slides importer utility
├── database.py             # Lightweight SQLite storage for tasks, plans & scores
├── student_assistant.db    # Auto-created SQLite database file
├── requirements.txt        # Python dependencies
├── .env                    # Environment configuration (GEMINI_API_KEY)
└── README.md               # Project overview & setup guide
```

---

## Tech Stack

- **Frontend / Dashboard:** Python, Streamlit
- **AI / Transfer Learning:** Google Gemini API (`google-genai`), Pydantic structured outputs
- **Document Processing:** `pypdf`
- **Persistence:** SQLite (`sqlite3`)
- **Analytics & Visualization:** Pandas, Altair

---

## Setup & Running Locally

1. **Activate the virtual environment** (Windows PowerShell):
   ```powershell
   .\venv\Scripts\Activate.ps1
   ```
2. **Install dependencies**:
   ```powershell
   pip install -r requirements.txt
   ```
3. **Configure your Gemini API key** in `.env`:
   ```env
   GEMINI_API_KEY=your_api_key_here
   ```
4. **Launch the application**:
   ```powershell
   streamlit run app.py
   ```
   `student_assistant.db` will be automatically initialized on first launch.
