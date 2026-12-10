"""Windows integration from WSL: open files/URLs in the Windows browser, show toast notifications."""
from __future__ import annotations

import base64
import logging
import os
import shutil
import subprocess
import webbrowser
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

log = logging.getLogger(__name__)


def is_wsl() -> bool:
    return "WSL_DISTRO_NAME" in os.environ or "microsoft" in Path("/proc/version").read_text().lower()


def to_windows_path(p: Path) -> str:
    return subprocess.run(["wslpath", "-w", str(p)], capture_output=True, text=True, check=True).stdout.strip()


def file_url(p: Path) -> str:
    if not is_wsl():
        return p.resolve().as_uri()
    win = to_windows_path(p.resolve())                  # \\wsl.localhost\Ubuntu\home\...
    return "file:" + win.replace("\\", "/") if win.startswith("\\\\") else "file:///" + win.replace("\\", "/")


def _powershell(script: str, timeout: int = 30) -> None:
    encoded = base64.b64encode(script.encode("utf-16-le")).decode()
    subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded],
                   cwd="/mnt/c", capture_output=True, timeout=timeout)


def open_target(target: str | Path) -> None:
    """Open a local file or URL in the default Windows browser (falls back to webbrowser)."""
    if not is_wsl():
        webbrowser.open(target.as_uri() if isinstance(target, Path) else target)
        return
    if isinstance(target, Path):
        target = to_windows_path(target.resolve())
    if shutil.which("wslview"):
        subprocess.Popen(["wslview", target], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    else:
        lit = target.replace("'", "''")
        _powershell(f"Start-Process '{lit}'")


_APP_BROWSERS = [
    "/mnt/c/Program Files/Google/Chrome/Application/chrome.exe",
    "/mnt/c/Program Files (x86)/Google/Chrome/Application/chrome.exe",
    "/mnt/c/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",
    "/mnt/c/Program Files/Microsoft/Edge/Application/msedge.exe",
]


def _app_browser() -> str | None:
    found = [p for p in _APP_BROWSERS if Path(p).exists()]
    if not found:  # per-user Chrome install
        found = [str(p) for p in Path("/mnt/c/Users").glob("*/AppData/Local/Google/Chrome/Application/chrome.exe")]
    return found[0] if found else None


def open_app(url: str) -> None:
    """Open url in its own window (Chrome/Edge "app mode": no tabs or address bar, own taskbar entry).
    Falls back to a normal browser tab when neither browser is installed."""
    exe = _app_browser() if is_wsl() else None
    if not exe:
        open_target(url)
        return
    subprocess.Popen([exe, f"--app={url}", "--window-size=1400,900"], cwd="/mnt/c",
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     start_new_session=True)


def toast(title: str, lines: list[str], launch: str | None = None) -> None:
    if not is_wsl():
        log.info("toast (not WSL): %s %s", title, lines)
        return
    texts = "".join(f"<text>{escape(t)}</text>" for t in [title, *lines[:2]])
    launch_attr = f' activationType="protocol" launch={quoteattr(launch)}' if launch else ""
    xml = f'<toast{launch_attr}><visual><binding template="ToastGeneric">{texts}</binding></visual></toast>'
    xml_lit = xml.replace("'", "''")
    script = f"""
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null
[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime] | Out-Null
$xml = New-Object Windows.Data.Xml.Dom.XmlDocument
$xml.LoadXml('{xml_lit}')
$toast = [Windows.UI.Notifications.ToastNotification]::new($xml)
$appId = '{{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}}\\WindowsPowerShell\\v1.0\\powershell.exe'
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($appId).Show($toast)
"""
    try:
        _powershell(script)
    except Exception:  # noqa: BLE001 - notification is best effort
        log.exception("toast failed")
