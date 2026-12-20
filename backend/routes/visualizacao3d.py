import json
import math
from typing import Optional

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field, StrictInt

from routes.db_utils import get_embeddings_3d_detail_page, get_embeddings_3d_page


class Empenhos3DRequest(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "elemdespesatce": "",
                    "ente": "NITERÓI",
                    "unidade": "PREFEITURA MUNICIPAL DE NITERÓI",
                    "limit": 500,
                    "offset": 0,
                }
            ]
        }
    )

    elemdespesatce: str = Field(default="", max_length=255)
    ente: str = Field(max_length=255)
    unidade: str = Field(max_length=255)
    limit: StrictInt = Field(default=500, ge=1, le=1000)
    offset: StrictInt = Field(default=0, ge=0)


class Empenho3DItem(BaseModel):
    id: str
    descricao: str
    elemdespesatce: str
    credor: Optional[str] = None
    dt_empenho: Optional[str] = None
    vlr_empenho: Optional[str] = None
    var_x: float
    var_y: float
    var_z: float
    x: float
    y: float
    z: float
    color: str = "#e6194b"


class Pagination3D(BaseModel):
    limit: int
    offset: int
    total: int
    has_more: bool
    next_offset: Optional[int]


class Empenhos3DResponse(BaseModel):
    items: list[Empenho3DItem]
    pagination: Pagination3D


router = APIRouter()


def _parse_projection(value) -> tuple[float, float, float]:
    projection = json.loads(value) if isinstance(value, str) else value
    if projection is None or len(projection) != 3:
        raise ValueError("A projeção reduzida deve conter exatamente três coordenadas.")
    coordinates = tuple(float(component) for component in projection)
    if not all(math.isfinite(component) for component in coordinates):
        raise ValueError("A projeção reduzida contém coordenada não finita.")
    return coordinates


def _scaled(value: float, mean, std, multiplier: float) -> float:
    mean_value = float(mean or 0.0)
    std_value = float(std or 0.0)
    if not math.isfinite(std_value) or std_value == 0.0:
        return 0.0
    result = ((value - mean_value) / std_value) * multiplier
    return float(result) if math.isfinite(result) else 0.0


def _pagination(body: Empenhos3DRequest, total: int) -> Pagination3D:
    next_offset = body.offset + body.limit
    has_more = next_offset < total
    return Pagination3D(
        limit=body.limit,
        offset=body.offset,
        total=total,
        has_more=has_more,
        next_offset=next_offset if has_more else None,
    )


@router.post("/api/empenhos-3d", response_model=Empenhos3DResponse)
def get_empenhos_3d(body: Empenhos3DRequest):
    detailed = bool(body.elemdespesatce)
    if detailed:
        rows, stats = get_embeddings_3d_detail_page(
            body.elemdespesatce,
            body.ente,
            body.unidade,
            limit=body.limit,
            offset=body.offset,
        )
    else:
        rows, stats = get_embeddings_3d_page(
            body.ente,
            body.unidade,
            limit=body.limit,
            offset=body.offset,
        )

    total = int(stats.get("total") or 0)
    coordinate_multiplier = 2.0 if detailed else 1.0
    variances = {
        axis: 10.0 if detailed and float(stats.get(f"std_{axis}") or 0.0) > 0 else 0.0
        for axis in ("x", "y", "z")
    }
    items = []
    for row in rows:
        x, y, z = _parse_projection(row["embedding_reduced"])
        item = {
            "id": str(row["idempenho"]) if detailed else str(row["elemdespesatce"]),
            "descricao": str(row.get("historico") or ""),
            "elemdespesatce": str(row.get("elemdespesatce") or ""),
            "var_x": variances["x"],
            "var_y": variances["y"],
            "var_z": variances["z"],
            "x": _scaled(x, stats.get("mean_x"), stats.get("std_x"), coordinate_multiplier),
            "y": _scaled(y, stats.get("mean_y"), stats.get("std_y"), coordinate_multiplier),
            "z": _scaled(z, stats.get("mean_z"), stats.get("std_z"), coordinate_multiplier),
        }
        if detailed:
            item.update({
                "credor": str(row.get("credor") or ""),
                "dt_empenho": str(row.get("dtempenho") or ""),
                "vlr_empenho": str(row.get("vlr_empenho") or ""),
            })
        items.append(Empenho3DItem(**item))

    return Empenhos3DResponse(items=items, pagination=_pagination(body, total))
