from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import uuid

from geografia.snapshots import (
    DEFAULT_FRESHNESS_DAYS,
    DEFAULT_SOURCE_DESCRIPTION,
    DEFAULT_SOURCE_MODE,
    FRESHNESS_POLICY_VERSION,
    SOURCE_MODES,
)
from embedding_metadata import METADATA_SCHEMA_VERSION
from embedding_normalization import normalization_spec


PIPELINE_STEPS = (
    "load_empenhos",
    "generate_embeddings",
    "refresh_materialized_views",
    "generate_distances",
    "generate_fraud_groups",
    "generate_variability_geography",
    "generate_overprice_geography",
    "validate_artifacts",
    "activate_generation",
)

RUN_ID_PATTERN = re.compile(r"^[0-9]{8}T[0-9]{6}Z-[0-9a-f]{8}$")


def generate_run_id(now: datetime | None = None) -> str:
    timestamp = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    return f"{timestamp:%Y%m%dT%H%M%SZ}-{uuid.uuid4().hex[:8]}"


def staging_schema_for_run(run_id: str) -> str:
    if not RUN_ID_PATTERN.fullmatch(run_id):
        raise ValueError(f"run_id inválido: {run_id}")
    return "pipeline_" + run_id.lower().replace("-", "_")


def sha256_file(path: Path, chunk_size: int = 1024 * 1024) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        while chunk := source.read(chunk_size):
            digest.update(chunk)
    return digest.hexdigest()


def repository_state(repository: Path) -> tuple[str | None, bool | None]:
    try:
        revision_result = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=repository,
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError:
        return None, None
    if revision_result.returncode != 0:
        return None, None
    try:
        status_result = subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=repository,
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError:
        return revision_result.stdout.strip(), None
    dirty = bool(status_result.stdout.strip()) if status_result.returncode == 0 else None
    return revision_result.stdout.strip(), dirty


@dataclass(frozen=True)
class PipelineConfig:
    input_path: Path
    years: tuple[int, ...]
    model: str | None = None
    framework: str = "huggingface"
    model_revision: str | None = None
    model_artifact_sha256: str | None = None
    filter_nature: bool = False
    nature_policy: Path | None = None
    reduced_embeds: Path | None = None
    load_batch_size: int = 5000
    embedding_batch_size: int = 128
    distance_batch_size: int = 100000
    distance_block_size: int = 500
    distance_window_days: int | None = None
    fraud_value_threshold: float = 8000
    fraud_window_days: int = 60
    fraud_similarity_threshold: float = 0.85
    fraud_min_cluster: int = 3
    fraud_jobs: int = -1
    variability_min_group: int = 5
    variability_max_group: int = 50
    overprice_max_distance: float = 0.30
    overprice_reference_limit: int = 200
    overprice_min_sample: int = 20
    overprice_min_distinct_values: int = 4
    overprice_iqr_multiplier: float = 1.5
    geography_freshness_days: int = DEFAULT_FRESHNESS_DAYS
    geography_freshness_policy: str = FRESHNESS_POLICY_VERSION
    geography_source_mode: str = DEFAULT_SOURCE_MODE
    geography_source_description: str = DEFAULT_SOURCE_DESCRIPTION

    def validate(self) -> None:
        if not self.input_path.is_file():
            raise ValueError(f"Arquivo de entrada não encontrado: {self.input_path}")
        if not self.years:
            raise ValueError("Informe ao menos um ano para processamento.")
        invalid_years = [year for year in self.years if year < 2000 or year > 2100]
        if invalid_years:
            raise ValueError(f"Anos inválidos: {invalid_years}")
        if len(set(self.years)) != len(self.years):
            raise ValueError("A lista de anos contém duplicatas.")
        if self.framework not in {"huggingface", "mindspore"}:
            raise ValueError(f"Framework de embeddings inválido: {self.framework}")
        if self.model is not None and not self.model_revision:
            raise ValueError("A revisão imutável do modelo de embeddings é obrigatória.")
        if self.model_artifact_sha256 and not re.fullmatch(
            r"[0-9a-f]{64}", self.model_artifact_sha256
        ):
            raise ValueError("O SHA-256 do artefato do modelo é inválido.")
        if self.filter_nature and self.nature_policy is None:
            raise ValueError("Informe a política usada pela filtragem de natureza.")
        if self.filter_nature and self.nature_policy and not self.nature_policy.is_file():
            raise ValueError(f"Política de natureza não encontrada: {self.nature_policy}")
        if self.reduced_embeds is not None and not self.reduced_embeds.is_file():
            raise ValueError(f"Projeções reduzidas não encontradas: {self.reduced_embeds}")
        if self.load_batch_size <= 0 or self.embedding_batch_size <= 0:
            raise ValueError("Os tamanhos de lote da carga e dos embeddings devem ser positivos.")
        if self.distance_batch_size <= 0 or self.distance_block_size <= 0:
            raise ValueError("Os tamanhos de lote e bloco das distâncias devem ser positivos.")
        if self.distance_window_days is not None and self.distance_window_days < 0:
            raise ValueError("A janela das distâncias não pode ser negativa.")
        if self.fraud_value_threshold <= 0:
            raise ValueError("O limiar de valor do fracionamento deve ser positivo.")
        if self.fraud_window_days < 0:
            raise ValueError("A janela do fracionamento não pode ser negativa.")
        if not 0 <= self.fraud_similarity_threshold <= 1:
            raise ValueError("O limiar de similaridade deve estar entre zero e um.")
        if self.fraud_min_cluster < 2:
            raise ValueError("O tamanho mínimo do grupo deve ser pelo menos dois.")
        if self.fraud_jobs == 0 or self.fraud_jobs < -1:
            raise ValueError("A quantidade de jobs deve ser -1 ou um inteiro positivo.")
        if self.variability_min_group < 2:
            raise ValueError("O grupo mínimo da variabilidade deve ser pelo menos dois.")
        if self.variability_max_group < self.variability_min_group:
            raise ValueError("O grupo máximo da variabilidade deve ser maior ou igual ao mínimo.")
        if not 0 < self.overprice_max_distance <= 2:
            raise ValueError("A distância máxima do sobrepreço deve estar entre zero e dois.")
        if self.overprice_min_sample < 4:
            raise ValueError("A amostra mínima do sobrepreço deve ser pelo menos quatro.")
        if self.overprice_reference_limit < self.overprice_min_sample:
            raise ValueError("O limite de referências deve cobrir a amostra mínima do sobrepreço.")
        if not 2 <= self.overprice_min_distinct_values <= self.overprice_min_sample:
            raise ValueError("A diversidade mínima do sobrepreço é inválida.")
        if not 0.5 <= self.overprice_iqr_multiplier <= 5:
            raise ValueError("O multiplicador IQR do sobrepreço deve estar entre 0,5 e 5.")
        if not 1 <= self.geography_freshness_days <= 3650:
            raise ValueError("A política de atualização deve variar entre 1 e 3650 dias.")
        if not self.geography_freshness_policy.strip():
            raise ValueError("A versão da política de atualização é obrigatória.")
        if self.geography_source_mode not in SOURCE_MODES:
            raise ValueError("O modo da fonte geográfica é inválido.")
        if not self.geography_source_description.strip():
            raise ValueError("A descrição da fonte geográfica é obrigatória.")

    def parameters(self) -> dict:
        return {
            "years": list(self.years),
            "model": self.model,
            "framework": self.framework,
            "model_revision": self.model_revision,
            "model_artifact_sha256": self.model_artifact_sha256,
            "embedding_normalization": normalization_spec(),
            "embedding_metadata_schema_version": METADATA_SCHEMA_VERSION,
            "filter_nature": self.filter_nature,
            "nature_policy": str(self.nature_policy.resolve()) if self.nature_policy else None,
            "nature_policy_sha256": sha256_file(self.nature_policy) if self.nature_policy else None,
            "reduced_embeds": str(self.reduced_embeds.resolve()) if self.reduced_embeds else None,
            "reduced_embeds_sha256": sha256_file(self.reduced_embeds) if self.reduced_embeds else None,
            "load_batch_size": self.load_batch_size,
            "embedding_batch_size": self.embedding_batch_size,
            "distance_batch_size": self.distance_batch_size,
            "distance_block_size": self.distance_block_size,
            "distance_window_days": self.distance_window_days,
            "fraud_value_threshold": self.fraud_value_threshold,
            "fraud_window_days": self.fraud_window_days,
            "fraud_similarity_threshold": self.fraud_similarity_threshold,
            "fraud_min_cluster": self.fraud_min_cluster,
            "fraud_jobs": self.fraud_jobs,
            "variability_min_group": self.variability_min_group,
            "variability_max_group": self.variability_max_group,
            "overprice_max_distance": self.overprice_max_distance,
            "overprice_reference_limit": self.overprice_reference_limit,
            "overprice_min_sample": self.overprice_min_sample,
            "overprice_min_distinct_values": self.overprice_min_distinct_values,
            "overprice_iqr_multiplier": self.overprice_iqr_multiplier,
            "geography_freshness_days": self.geography_freshness_days,
            "geography_freshness_policy": self.geography_freshness_policy,
            "geography_source_mode": self.geography_source_mode,
            "geography_source_description": self.geography_source_description,
        }


@dataclass(frozen=True)
class PipelineManifest:
    run_id: str
    status: str
    created_at: str
    source_path: str
    source_sha256: str
    source_size: int
    staging_schema: str
    parameters: dict
    code_revision: str | None
    code_dirty: bool | None
    steps: tuple[str, ...] = PIPELINE_STEPS

    @classmethod
    def create(
        cls,
        config: PipelineConfig,
        *,
        repository: Path,
        run_id: str | None = None,
    ) -> "PipelineManifest":
        config.validate()
        resolved_input = config.input_path.resolve()
        identifier = run_id or generate_run_id()
        if not RUN_ID_PATTERN.fullmatch(identifier):
            raise ValueError(f"run_id inválido: {identifier}")
        revision, dirty = repository_state(repository)
        return cls(
            run_id=identifier,
            status="pending",
            created_at=datetime.now(timezone.utc).isoformat(),
            source_path=str(resolved_input),
            source_sha256=sha256_file(resolved_input),
            source_size=resolved_input.stat().st_size,
            staging_schema=staging_schema_for_run(identifier),
            parameters=config.parameters(),
            code_revision=revision,
            code_dirty=dirty,
        )

    def to_dict(self) -> dict:
        data = asdict(self)
        data["steps"] = list(self.steps)
        return data

    def write_atomic(self, runs_dir: Path) -> Path:
        run_dir = runs_dir / self.run_id
        run_dir.mkdir(parents=True, exist_ok=False)
        destination = run_dir / "manifest.json"
        descriptor, temporary = tempfile.mkstemp(dir=run_dir, suffix=".json.tmp")
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as output:
                json.dump(self.to_dict(), output, ensure_ascii=False, indent=2)
                output.write("\n")
                output.flush()
                os.fsync(output.fileno())
            os.replace(temporary, destination)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)
        return destination
