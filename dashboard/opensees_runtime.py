"""Adaptador local para ejecutar OpenSees sin compartir su estado nativo con Streamlit."""

import json
from pathlib import Path
import subprocess
import sys

from consolidacion_opensees import OpenSeesConvergenceError


def run_opensees_isolated(mode: str, model: dict) -> dict:
    if mode not in ("settlement", "column"):
        raise ValueError("Modo OpenSees desconocido.")
    worker = Path(__file__).with_name("opensees_worker.py")
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        completed = subprocess.run(
            [sys.executable, "-u", str(worker)],
            input=json.dumps({"mode": mode, "model": model}, allow_nan=False),
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=600, creationflags=creationflags,
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(
            "OpenSees excedió 600 s en esta corrida; el proceso se cerró sin guardar asentamientos."
        ) from exc
    stderr_tail = "\n".join(completed.stderr.splitlines()[-30:])
    if completed.returncode != 0:
        error = RuntimeError(
            f"El proceso OpenSees terminó con código {completed.returncode}; "
            "no se guardó ningún asentamiento."
        )
        error.opensees_stderr = stderr_tail
        raise error
    try:
        # Algunas bibliotecas nativas pueden escribir mensajes adicionales.
        response = json.loads(completed.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError) as exc:
        error = RuntimeError("OpenSees no devolvió una respuesta JSON válida; no hay asentamientos.")
        error.opensees_stderr = stderr_tail
        raise error from exc
    if not response["ok"]:
        if response.get("stage") is not None:
            error = OpenSeesConvergenceError(
                response["error"], stage=response["stage"],
                completed_stages=response["completed_stages"],
                constraints=response["constraints"], solver=response["solver"],
                progress=response["progress"],
            )
        else:
            error = RuntimeError(response["error"])
        error.opensees_stderr = stderr_tail
        raise error
    return response["result"]
