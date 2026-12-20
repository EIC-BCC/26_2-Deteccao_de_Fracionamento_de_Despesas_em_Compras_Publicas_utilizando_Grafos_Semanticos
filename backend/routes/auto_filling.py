from typing import Union

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field, StrictInt

from routes.db_utils import get_autocomplete_suggestions, get_unidades_uniques


class AutoFillingRequest(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [{"consulta": "material", "tipo": 2, "unidade": ""}]
        }
    )

    consulta: str = Field(default="", max_length=200)
    tipo: StrictInt = Field(ge=1, le=3)
    unidade: str = Field(default="", max_length=255)


class SuggestionResponse(BaseModel):
    best_match: str
    score: float


UnidadesResponse = dict[str, list[list[str]]]
AutoFillingResponse = Union[UnidadesResponse, list[SuggestionResponse]]


router = APIRouter()

def normalize_query(value: str) -> str:
    return " ".join(value.lower().split())


@router.post("/api/auto-filling", response_model=AutoFillingResponse)
def autofilling(body: AutoFillingRequest):
    """
        Tipo 1: Unidade
        Tipo 2: Elem Despesa
        Tipo 3: Credor
    """
    if body.tipo == 1:
        return get_unidades_uniques()

    query = normalize_query(body.consulta)
    minimum = 2 if body.tipo == 2 else 3
    if len(query) < minimum:
        raise HTTPException(
            status_code=422,
            detail=f"A consulta do tipo {body.tipo} exige ao menos {minimum} caracteres.",
        )

    unit = " ".join(body.unidade.split()) if body.tipo == 2 else ""
    return get_autocomplete_suggestions(body.tipo, query, unit, limite=5)
