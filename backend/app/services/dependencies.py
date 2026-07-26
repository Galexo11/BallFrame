"""Check runtime dependencies required by BallFrame."""

from __future__ import annotations

import importlib
import shutil
import subprocess
from typing import Callable

from app.models import DependencyStatus, HealthResponse


def _package_version(module_name: str, attr: str = "__version__") -> str | None:
    try:
        mod = importlib.import_module(module_name)
        version = getattr(mod, attr, None)
        return str(version) if version is not None else None
    except Exception:
        return None


def _check_python_package(name: str, import_name: str) -> DependencyStatus:
    try:
        importlib.import_module(import_name)
        return DependencyStatus(
            name=name,
            available=True,
            version=_package_version(import_name),
        )
    except Exception as exc:
        return DependencyStatus(
            name=name,
            available=False,
            message=f"Import failed: {exc}",
        )


def _run_version_command(executable: str) -> tuple[bool, str | None, str | None]:
    path = shutil.which(executable)
    if path is None:
        return False, None, f"{executable} not found on PATH"
    try:
        result = subprocess.run(
            [executable, "-version"],
            capture_output=True,
            text=True,
            check=False,
            timeout=10,
        )
        output = (result.stderr or result.stdout or "").strip()
        first_line = output.splitlines()[0] if output else None
        # ffmpeg/ffprobe print version on stderr and exit 0
        if result.returncode != 0 and not first_line:
            return False, None, f"{executable} exited with code {result.returncode}"
        return True, first_line, None
    except Exception as exc:
        return False, None, str(exc)


def _check_ffmpeg_tool(name: str) -> DependencyStatus:
    available, version, message = _run_version_command(name)
    return DependencyStatus(name=name, available=available, version=version, message=message)


def _check_torch_device() -> DependencyStatus:
    try:
        import torch

        if torch.cuda.is_available():
            name = torch.cuda.get_device_name(0)
            return DependencyStatus(
                name="torch",
                available=True,
                version=getattr(torch, "__version__", None),
                message=f"cuda ({name})",
            )
        return DependencyStatus(
            name="torch",
            available=True,
            version=getattr(torch, "__version__", None),
            message="cpu",
        )
    except Exception as exc:
        return DependencyStatus(
            name="torch",
            available=False,
            message=f"Import failed: {exc}",
        )


def _check_ffmpeg_resolved() -> DependencyStatus:
    try:
        from app.services.ffmpeg_tools import find_ffmpeg

        path = find_ffmpeg()
        result = subprocess.run(
            [path, "-version"],
            capture_output=True,
            text=True,
            check=False,
            timeout=10,
        )
        first = (result.stderr or result.stdout or "").strip().splitlines()
        version = first[0] if first else path
        return DependencyStatus(
            name="ffmpeg",
            available=True,
            version=version,
            message=path,
        )
    except Exception as exc:  # noqa: BLE001
        return DependencyStatus(name="ffmpeg", available=False, message=str(exc))


def _check_ffprobe_resolved() -> DependencyStatus:
    try:
        from app.services.ffmpeg_tools import find_ffprobe

        path = find_ffprobe()
        if not path:
            return DependencyStatus(
                name="ffprobe",
                available=False,
                message="ffprobe not found (tools/ffmpeg/bin or PATH)",
            )
        result = subprocess.run(
            [path, "-version"],
            capture_output=True,
            text=True,
            check=False,
            timeout=10,
        )
        first = (result.stderr or result.stdout or "").strip().splitlines()
        version = first[0] if first else path
        return DependencyStatus(
            name="ffprobe",
            available=True,
            version=version,
            message=path,
        )
    except Exception as exc:  # noqa: BLE001
        return DependencyStatus(name="ffprobe", available=False, message=str(exc))


def check_dependencies() -> HealthResponse:
    checks: list[Callable[[], DependencyStatus]] = [
        lambda: _check_python_package("fastapi", "fastapi"),
        lambda: _check_python_package("opencv", "cv2"),
        lambda: _check_python_package("numpy", "numpy"),
        lambda: _check_python_package("ultralytics", "ultralytics"),
        _check_torch_device,
        _check_ffmpeg_resolved,
        _check_ffprobe_resolved,
        lambda: _check_python_package("imageio-ffmpeg", "imageio_ffmpeg"),
    ]
    dependencies = [check() for check in checks]
    # Upload works with OpenCV; ball selection needs ultralytics/torch
    critical = {"fastapi", "opencv", "numpy"}
    ready = all(dep.available for dep in dependencies if dep.name in critical)
    status = "ok" if all(dep.available for dep in dependencies) else ("degraded" if ready else "error")
    return HealthResponse(status=status, ready=ready, dependencies=dependencies)
