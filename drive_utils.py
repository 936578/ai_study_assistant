import re
from urllib.parse import parse_qs, unquote, urlparse
import requests

_TIMEOUT_SECONDS = 30
_SUPPORTED_IMAGE_MIMES = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
    "image/webp": ".webp",
}


def parse_google_drive_url(url_or_id: str) -> tuple[str, str]:
  """Extract (file_id, resource_kind) from a Google Drive/Docs/Slides link or raw ID."""
  raw = url_or_id.strip()
  if not raw:
    raise ValueError("Please enter a Google Drive link or file ID.")

  if re.fullmatch(r"[A-Za-z0-9_-]{10,}", raw):
    return raw, "file"

  parsed = urlparse(raw)
  host = parsed.netloc.lower()
  path = parsed.path

  if "docs.google.com" in host:
    doc_match = re.search(r"/document/d/([A-Za-z0-9_-]+)", path)
    if doc_match:
      return doc_match.group(1), "doc"
    slides_match = re.search(r"/presentation/d/([A-Za-z0-9_-]+)", path)
    if slides_match:
      return slides_match.group(1), "slides"

  file_match = re.search(r"/file/d/([A-Za-z0-9_-]+)", path)
  if file_match:
    return file_match.group(1), "file"

  query_id = parse_qs(parsed.query).get("id")
  if query_id and re.fullmatch(r"[A-Za-z0-9_-]{10,}", query_id[0]):
    return query_id[0], "file"

  raise ValueError(
      "Could not parse a Google Drive file ID from that input. "
      "Paste a Drive file link, Google Docs/Slides link, or raw file ID."
  )


def _extract_filename(content_disposition: str | None, fallback: str) -> str:
  if not content_disposition:
    return fallback
  utf8_match = re.search(r"filename\*=UTF-8''([^;]+)", content_disposition, re.I)
  if utf8_match:
    return unquote(utf8_match.group(1)).strip().strip('"')
  ascii_match = re.search(r'filename="?([^";]+)"?', content_disposition, re.I)
  if ascii_match:
    return ascii_match.group(1).strip()
  return fallback


def _detect_mime_and_name(
    data: bytes, content_type: str, content_disposition: str | None, file_id: str
) -> tuple[str, str]:
  """Infer reliable MIME type and filename from magic bytes and response headers."""
  header_mime = content_type.split(";")[0].strip().lower()

  if data.startswith(b"%PDF"):
    name = _extract_filename(content_disposition, f"drive_{file_id[:8]}.pdf")
    return "application/pdf", name
  if data.startswith(b"\x89PNG\r\n\x1a\n"):
    name = _extract_filename(content_disposition, f"drive_{file_id[:8]}.png")
    return "image/png", name
  if data.startswith(b"\xff\xd8\xff"):
    name = _extract_filename(content_disposition, f"drive_{file_id[:8]}.jpg")
    return "image/jpeg", name
  if data.startswith(b"RIFF") and data[8:12] == b"WEBP":
    name = _extract_filename(content_disposition, f"drive_{file_id[:8]}.webp")
    return "image/webp", name

  if header_mime in _SUPPORTED_IMAGE_MIMES:
    ext = _SUPPORTED_IMAGE_MIMES[header_mime]
    name = _extract_filename(content_disposition, f"drive_{file_id[:8]}{ext}")
    return ("image/jpeg" if header_mime == "image/jpg" else header_mime), name

  snippet = data[:512].lstrip().lower()
  if header_mime == "text/html" or snippet.startswith((b"<!doctype html", b"<html")):
    raise PermissionError(
        "Google Drive returned a web/login page instead of the file. "
        "Ensure sharing is set to 'Anyone with the link can view' or provide "
        "a Google Drive OAuth access token."
    )

  if header_mime.startswith("text/") or header_mime in {
      "application/json",
      "application/octet-stream",
  }:
    try:
      data.decode("utf-8")
      name = _extract_filename(content_disposition, f"drive_{file_id[:8]}.txt")
      return "text/plain", name
    except UnicodeDecodeError:
      pass

  raise ValueError(
      f"Unsupported Google Drive file type ({header_mime or 'unknown'}). "
      "Please import a PDF, image (PNG/JPG/WEBP), Google Doc/Slides, or plain text file."
  )


def _download_with_oauth(file_id: str, access_token: str) -> tuple[bytes, str, str]:
  """Download or export a file using the Google Drive v3 API with a Bearer token."""
  headers = {"Authorization": f"Bearer {access_token}"}
  meta_resp = requests.get(
      f"https://www.googleapis.com/drive/v3/files/{file_id}",
      params={"fields": "name,mimeType"},
      headers=headers,
      timeout=_TIMEOUT_SECONDS,
  )
  if meta_resp.status_code in (401, 403):
    raise PermissionError(
        "Google Drive API rejected the access token or lacked permission to read this file."
    )
  meta_resp.raise_for_status()
  meta = meta_resp.json()
  name = meta.get("name", f"drive_{file_id[:8]}")
  mime_type = meta.get("mimeType", "")

  if mime_type == "application/vnd.google-apps.document":
    resp = requests.get(
        f"https://www.googleapis.com/drive/v3/files/{file_id}/export",
        params={"mimeType": "application/pdf"},
        headers=headers,
        timeout=_TIMEOUT_SECONDS,
    )
    resp.raise_for_status()
    return resp.content, f"{name}.pdf", "application/pdf"

  if mime_type == "application/vnd.google-apps.presentation":
    resp = requests.get(
        f"https://www.googleapis.com/drive/v3/files/{file_id}/export",
        params={"mimeType": "application/pdf"},
        headers=headers,
        timeout=_TIMEOUT_SECONDS,
    )
    resp.raise_for_status()
    return resp.content, f"{name}.pdf", "application/pdf"

  resp = requests.get(
      f"https://www.googleapis.com/drive/v3/files/{file_id}",
      params={"alt": "media"},
      headers=headers,
      timeout=_TIMEOUT_SECONDS,
  )
  resp.raise_for_status()
  detected_mime, detected_name = _detect_mime_and_name(
      resp.content,
      resp.headers.get("Content-Type", mime_type),
      resp.headers.get("Content-Disposition"),
      file_id,
  )
  return resp.content, name or detected_name, detected_mime


def _download_public(file_id: str, resource_kind: str) -> tuple[bytes, str, str]:
  """Download a publicly shared Google Drive file, Google Doc, or Google Slides."""
  session = requests.Session()
  if resource_kind == "doc":
    url = f"https://docs.google.com/document/d/{file_id}/export?format=pdf"
    resp = session.get(url, timeout=_TIMEOUT_SECONDS)
  elif resource_kind == "slides":
    url = f"https://docs.google.com/presentation/d/{file_id}/export/pdf"
    resp = session.get(url, timeout=_TIMEOUT_SECONDS)
  else:
    url = "https://drive.google.com/uc"
    resp = session.get(
        url, params={"export": "download", "id": file_id}, timeout=_TIMEOUT_SECONDS
    )
    content_type = resp.headers.get("Content-Type", "").lower()
    if "text/html" in content_type:
      confirm_token = None
      for cookie_key, cookie_val in resp.cookies.items():
        if cookie_key.startswith("download_warning"):
          confirm_token = cookie_val
          break
      if not confirm_token:
        match = re.search(r'name="confirm"\s+value="([^"]+)"', resp.text)
        if match:
          confirm_token = match.group(1)
      uuid_match = re.search(r'name="uuid"\s+value="([^"]+)"', resp.text)
      if confirm_token:
        params = {"export": "download", "id": file_id, "confirm": confirm_token}
        if uuid_match:
          params["uuid"] = uuid_match.group(1)
        resp = session.get(
            "https://drive.usercontent.google.com/download",
            params=params,
            timeout=_TIMEOUT_SECONDS,
        )

  if resp.status_code in (401, 403):
    raise PermissionError(
        "Access denied by Google Drive. Set link sharing to 'Anyone with the link can view' "
        "or provide an OAuth access token."
    )
  if resp.status_code == 404:
    raise ValueError("Google Drive file not found. Check that the link or file ID is correct.")
  resp.raise_for_status()

  detected_mime, detected_name = _detect_mime_and_name(
      resp.content,
      resp.headers.get("Content-Type", ""),
      resp.headers.get("Content-Disposition"),
      file_id,
  )
  return resp.content, detected_name, detected_mime


def download_from_google_drive(
    url_or_id: str, access_token: str | None = None
) -> tuple[bytes, str, str]:
  """Download a PDF, image, or text file from Google Drive and return (bytes, filename, mime_type)."""
  file_id, resource_kind = parse_google_drive_url(url_or_id)
  token = (access_token or "").strip()
  if token:
    return _download_with_oauth(file_id, token)
  return _download_public(file_id, resource_kind)
