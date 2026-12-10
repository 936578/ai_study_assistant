import multiprocessing
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import threading
import time
import webbrowser

from streamlit.web import cli as stcli

if False:  # Static hints so PyInstaller bundles every module imported by app.py
  import ai_engine  # noqa: F401
  import altair  # noqa: F401
  import database  # noqa: F401
  import dotenv  # noqa: F401
  import drive_utils  # noqa: F401
  import google.genai  # noqa: F401
  import pandas  # noqa: F401
  import pdf_utils  # noqa: F401
  import pydantic  # noqa: F401
  import pypdf  # noqa: F401
  import requests  # noqa: F401
  import sqlite3  # noqa: F401


def _resource_path(relative: str) -> Path:
  """Locate bundled resources in PyInstaller or source directory."""
  base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
  return base / relative


def _find_free_port(start_port: int = 8501) -> int:
  """Return the first available TCP port starting from start_port."""
  for port in range(start_port, start_port + 20):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
      if sock.connect_ex(("127.0.0.1", port)) != 0:
        return port
  return start_port


def _get_lan_ip() -> str:
  """Detect local Wi-Fi / LAN IPv4 address for mobile device access."""
  try:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
      sock.connect(("8.8.8.8", 80))
      return sock.getsockname()[0]
  except OSError:
    return "127.0.0.1"


def _open_desktop_window(url: str) -> None:
  """Open ISAS in standalone browser app mode (desktop window) when available."""
  for browser_cmd in ("msedge", "chrome"):
    exe = shutil.which(browser_cmd)
    if exe:
      subprocess.Popen([exe, f"--app={url}"])
      return

  for candidate in (
      r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
      r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
      r"C:\Program Files\Google\Chrome\Application\chrome.exe",
  ):
    if Path(candidate).is_file():
      subprocess.Popen([candidate, f"--app={url}"])
      return

  webbrowser.open(url)


def _wait_and_launch_ui(port: int) -> None:
  """Wait for Streamlit server to start listening, then open the desktop window."""
  local_url = f"http://localhost:{port}"
  for _ in range(90):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
      if sock.connect_ex(("127.0.0.1", port)) == 0:
        _open_desktop_window(local_url)
        return
    time.sleep(0.3)
  _open_desktop_window(local_url)


def main() -> None:
  multiprocessing.freeze_support()
  app_path = _resource_path("app.py")
  if not app_path.is_file():
    raise FileNotFoundError(f"Could not find bundled app.py at {app_path}")

  port = _find_free_port(8501)
  lan_ip = _get_lan_ip()
  os.environ["ISAS_PORT"] = str(port)
  os.environ["ISAS_LAN_IP"] = lan_ip

  print("=" * 60)
  print("  Intelligent Student Assistant System (ISAS)")
  print(f"  Desktop URL : http://localhost:{port}")
  print(f"  Mobile URL  : http://{lan_ip}:{port}  (same Wi-Fi)")
  print("  Close this window to stop the ISAS server.")
  print("=" * 60)

  if os.getenv("ISAS_NO_BROWSER") != "1":
    threading.Thread(
        target=_wait_and_launch_ui, args=(port,), daemon=True
    ).start()

  sys.argv = [
      "streamlit",
      "run",
      str(app_path),
      "--global.developmentMode=false",
      "--server.headless=true",
      "--server.address=0.0.0.0",
      f"--server.port={port}",
      "--browser.gatherUsageStats=false",
  ]
  sys.exit(stcli.main())


if __name__ == "__main__":
  main()
