"""Ghi nhật ký sự kiện và thông báo toast trên Windows."""
from __future__ import annotations

import subprocess
import sys
from datetime import datetime
from pathlib import Path

from .store import Store

TITLE = "Công ty AI"
# AppId đã đăng ký sẵn của PowerShell: AppId tự đặt (chưa đăng ký) bị Windows 10/11 bỏ qua.
APP_ID = r"{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe"

_PS_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null
[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime] | Out-Null
$t = $env:CONGTY_TOAST_TITLE
$m = $env:CONGTY_TOAST_MSG
$xml = New-Object Windows.Data.Xml.Dom.XmlDocument
$xml.LoadXml('<toast><visual><binding template="ToastGeneric"><text></text><text></text></binding></visual></toast>')
$nodes = $xml.GetElementsByTagName('text')
$nodes.Item(0).AppendChild($xml.CreateTextNode($t)) | Out-Null
$nodes.Item(1).AppendChild($xml.CreateTextNode($m)) | Out-Null
$toast = [Windows.UI.Notifications.ToastNotification]::new($xml)
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($env:CONGTY_TOAST_APPID).Show($toast)
"""


def show_toast(title: str, message: str) -> None:
    """Hiện thông báo Windows. Không bao giờ ném lỗi; ngoài Windows thì bỏ qua."""
    if sys.platform != "win32":
        return
    try:
        import os

        env = dict(os.environ)
        # Truyền chữ qua biến môi trường để khỏi lo ký tự đặc biệt/dấu nháy.
        env.update(CONGTY_TOAST_TITLE=title, CONGTY_TOAST_MSG=message, CONGTY_TOAST_APPID=APP_ID)
        subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", _PS_SCRIPT],
            env=env, timeout=10, capture_output=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000),
        )
    except Exception:
        pass


def log(store: Store, kind: str, message: str, pid: int | None = None,
        worker_id: str | None = None, toast: bool = False,
        project_folder: Path | None = None) -> None:
    store.add_event(kind, message, pid=pid, worker_id=worker_id)
    if project_folder is not None:
        try:
            folder = Path(project_folder)
            folder.mkdir(parents=True, exist_ok=True)
            with open(folder / "nhat_ky.txt", "a", encoding="utf-8") as f:
                f.write(f"[{datetime.now():%H:%M:%S}] {message}\n")
        except OSError:
            pass
    if toast:
        show_toast(TITLE, message)
