"""Una corrida OpenSees por proceso; JSON por stdin/stdout y diagnóstico por stderr."""

from contextlib import redirect_stdout
import json
import sys


def main() -> int:
    try:
        request = json.load(sys.stdin)
        with redirect_stdout(sys.stderr):
            if request["mode"] == "settlement":
                from consolidacion_opensees import run_consolidation_opensees
                result = run_consolidation_opensees(**request["model"])
            elif request["mode"] == "column":
                from columna_consolidacion_opensees import run_column_consolidation_opensees
                result = run_column_consolidation_opensees(**request["model"])
            else:
                raise ValueError("Modo OpenSees desconocido.")
        # Rechaza NaN/Inf: una corrida fallida nunca se convierte en resultados.
        response = json.dumps({"ok": True, "result": result}, allow_nan=False)
    except Exception as exc:
        response = json.dumps({
            "ok": False, "error": str(exc),
            "stage": getattr(exc, "stage", None),
            "completed_stages": getattr(exc, "completed_stages", []),
            "constraints": getattr(exc, "constraints", None),
            "solver": getattr(exc, "solver", None),
            "progress": getattr(exc, "progress", None),
        }, ensure_ascii=True)
    print(response, flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
