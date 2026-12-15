"""Asset del resumen semanal (Gemini opcional con fallback determinista)."""

import os

from dagster import AssetExecutionContext, AssetKey, asset

from pic.publish.snapshot import DEFAULT_SNAPSHOT_DIR
from pic.summary.weekly import DEFAULT_MODEL, write_summary


@asset(
    key=AssetKey(["api", "resumen"]),
    group_name="api",
    deps=[AssetKey(["api", "snapshot"])],
    description=(
        "Genera api_snapshot/resumen_semanal.json con el índice de canasta y el top-20 de alertas. "
        "Usa Gemini si hay GEMINI_API_KEY; si no, una plantilla validada. Si Gemini falla, no rompe el job."
    ),
)
def resumen_semanal(context: AssetExecutionContext) -> None:
    result = write_summary(
        DEFAULT_SNAPSHOT_DIR,
        api_key=os.environ.get("GEMINI_API_KEY") or None,
        model=os.environ.get("GEMINI_MODEL", DEFAULT_MODEL),
    )
    context.add_output_metadata(
        {
            "semana": result.semana_inicio,
            "fuente": result.fuente,
            "validado": result.validado,
            "motivo": result.motivo or "ninguno",
            "numeros_invalidos": ", ".join(result.numeros_invalidos) or "ninguno",
        }
    )
