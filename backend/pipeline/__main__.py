from __future__ import annotations

import argparse
from datetime import date, datetime
import json
from pathlib import Path
import shutil

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from embedding_config import (
    GLOVE_MODEL, GLOVE_REVISION, resolve_model, resolve_model_identity,
)
from geografia.snapshots import (
    DEFAULT_FRESHNESS_DAYS,
    DEFAULT_SOURCE_DESCRIPTION,
    DEFAULT_SOURCE_MODE,
    FRESHNESS_POLICY_VERSION,
    SOURCE_MODES,
)
from .artifacts import pipeline_runs_dir
from .models import (
    PIPELINE_STEPS,
    PipelineConfig,
    PipelineManifest,
    repository_state,
    sha256_file,
)
from .registry import PipelineRegistry, create_registry_engine
from .runner import (
    execute_distances_step,
    execute_embeddings_step,
    execute_groups_step,
    execute_load_step,
    execute_overprice_geography_step,
    execute_variability_geography_step,
    execute_validation_step,
    execute_views_step,
    write_json_atomic,
)


BACKEND_DIR = Path(__file__).resolve().parents[1]
REPOSITORY_DIR = BACKEND_DIR.parent
DEFAULT_NATURE_POLICY = BACKEND_DIR / "auditoria" / "politica_natureza_sigfis_2026.json"
DEFAULT_REDUCED_EMBEDS = BACKEND_DIR / "data" / "reduced_embeds.npy"
DEFAULT_GEOJSON = BACKEND_DIR / "data" / "geografia" / "municipios_rj_2025.geojson"
DEFAULT_GEO_ALIASES = BACKEND_DIR / "data" / "geografia" / "aliases_entes_rj.json"


def json_default(value):
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    raise TypeError(f"Tipo não serializável: {type(value).__name__}")


def add_input_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--input", type=Path, required=True, help="Parquet de empenhos de entrada.")
    parser.add_argument("--anos", type=int, nargs="+", required=True, help="Anos que serão processados.")
    parser.add_argument("--model", help="Modelo de embeddings a registrar na execução.")
    parser.add_argument(
        "--model-revision",
        help="Commit, revisão imutável ou versão do modelo de embeddings.",
    )
    parser.add_argument(
        "--framework",
        choices=["huggingface", "mindspore"],
        default="huggingface",
    )
    parser.add_argument("--filtrar-natureza", action="store_true", help="Ativa a política SIGFIS.")
    parser.add_argument(
        "--politica-natureza",
        type=Path,
        default=DEFAULT_NATURE_POLICY,
        help="Arquivo JSON da política SIGFIS.",
    )
    parser.add_argument(
        "--reduced-embeds",
        type=Path,
        default=DEFAULT_REDUCED_EMBEDS,
        help="Arquivo NPY com projeções tridimensionais.",
    )
    parser.add_argument("--load-batch-size", type=int, default=5000)
    parser.add_argument("--embedding-batch-size", type=int, default=128)
    parser.add_argument("--distance-batch-size", type=int, default=100000)
    parser.add_argument("--distance-block-size", type=int, default=500)
    parser.add_argument("--distance-window-days", type=int)
    parser.add_argument("--fraud-value-threshold", type=float, default=8000)
    parser.add_argument("--fraud-window-days", type=int, default=60)
    parser.add_argument("--fraud-similarity-threshold", type=float, default=0.85)
    parser.add_argument("--fraud-min-cluster", type=int, default=3)
    parser.add_argument("--fraud-jobs", type=int, default=-1)
    parser.add_argument("--variability-min-group", type=int, default=5)
    parser.add_argument("--variability-max-group", type=int, default=50)
    parser.add_argument("--overprice-max-distance", type=float, default=0.30)
    parser.add_argument("--overprice-reference-limit", type=int, default=200)
    parser.add_argument("--overprice-min-sample", type=int, default=20)
    parser.add_argument("--overprice-min-distinct-values", type=int, default=4)
    parser.add_argument("--overprice-iqr-multiplier", type=float, default=1.5)
    parser.add_argument(
        "--geography-freshness-days",
        type=int,
        default=DEFAULT_FRESHNESS_DAYS,
        help="Prazo operacional, em dias, registrado no snapshot geográfico.",
    )
    parser.add_argument(
        "--geography-freshness-policy",
        default=FRESHNESS_POLICY_VERSION,
        help="Versão da política de atualização registrada no manifesto.",
    )
    parser.add_argument(
        "--geography-source-mode",
        choices=sorted(SOURCE_MODES),
        default=DEFAULT_SOURCE_MODE,
        help="Natureza da fonte: recorte histórico ou atualização contínua.",
    )
    parser.add_argument(
        "--geography-source-description",
        default=DEFAULT_SOURCE_DESCRIPTION,
        help="Proveniência exibida junto aos indicadores territoriais.",
    )


def config_from_args(args) -> PipelineConfig:
    if args.framework == "mindspore":
        if args.model:
            raise ValueError("--model só pode ser usado com --framework huggingface")
        if args.model_revision:
            raise ValueError(
                "--model-revision só pode ser usado com --framework huggingface"
            )
        model = GLOVE_MODEL
        model_revision, model_artifact_sha256 = GLOVE_REVISION, None
    else:
        model = resolve_model(args.model)[0]
        model_revision, model_artifact_sha256 = resolve_model_identity(
            model, args.model_revision
        )
    return PipelineConfig(
        input_path=args.input,
        years=tuple(args.anos),
        model=model,
        framework=args.framework,
        model_revision=model_revision,
        model_artifact_sha256=model_artifact_sha256,
        filter_nature=args.filtrar_natureza,
        nature_policy=args.politica_natureza,
        reduced_embeds=args.reduced_embeds,
        load_batch_size=args.load_batch_size,
        embedding_batch_size=args.embedding_batch_size,
        distance_batch_size=args.distance_batch_size,
        distance_block_size=args.distance_block_size,
        distance_window_days=args.distance_window_days,
        fraud_value_threshold=args.fraud_value_threshold,
        fraud_window_days=args.fraud_window_days,
        fraud_similarity_threshold=args.fraud_similarity_threshold,
        fraud_min_cluster=args.fraud_min_cluster,
        fraud_jobs=args.fraud_jobs,
        variability_min_group=args.variability_min_group,
        variability_max_group=args.variability_max_group,
        overprice_max_distance=args.overprice_max_distance,
        overprice_reference_limit=args.overprice_reference_limit,
        overprice_min_sample=args.overprice_min_sample,
        overprice_min_distinct_values=args.overprice_min_distinct_values,
        overprice_iqr_multiplier=args.overprice_iqr_multiplier,
        geography_freshness_days=args.geography_freshness_days,
        geography_freshness_policy=args.geography_freshness_policy,
        geography_source_mode=args.geography_source_mode,
        geography_source_description=args.geography_source_description,
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Orquestrador versionado do pipeline NEMESIS.")
    parser.add_argument("--runs-dir", type=Path, default=pipeline_runs_dir())
    commands = parser.add_subparsers(dest="command", required=True)

    plan = commands.add_parser("plan", help="Valida a entrada e mostra as etapas sem gravar.")
    add_input_arguments(plan)

    create = commands.add_parser("create", help="Cria o manifesto e registra uma execução pendente.")
    add_input_arguments(create)

    run = commands.add_parser(
        "run",
        help="Cria e executa todas as etapas até a ativação.",
    )
    add_input_arguments(run)
    run.add_argument("--no-activate", action="store_true")

    status = commands.add_parser("status", help="Consulta uma execução registrada.")
    status.add_argument("run_id")

    run_load = commands.add_parser(
        "run-load",
        help="Executa ou repete a carga de empenhos no schema de staging.",
    )
    run_load.add_argument("run_id")

    run_embeddings = commands.add_parser(
        "run-embeddings",
        help="Gera embeddings incrementalmente no schema de staging.",
    )
    run_embeddings.add_argument("run_id")

    run_distances = commands.add_parser(
        "run-distances",
        help="Calcula distâncias com checkpoint explícito por grupo.",
    )
    run_distances.add_argument("run_id")

    run_groups = commands.add_parser(
        "run-groups",
        help="Gera grupos de fracionamento e Parquets dentro da execução.",
    )
    run_groups.add_argument("run_id")

    run_variability = commands.add_parser(
        "run-variability-geography",
        help="Consolida a variabilidade semântica por município e exercício.",
    )
    run_variability.add_argument("run_id")

    run_overprice = commands.add_parser(
        "run-overprice-geography",
        help="Consolida sinalizações de sobrepreço por município e exercício.",
    )
    run_overprice.add_argument("run_id")

    benchmark_overprice = commands.add_parser(
        "benchmark-overprice",
        help="Mede o processamento anual de pivôs sem alterar os consolidados.",
    )
    benchmark_overprice.add_argument("run_id")
    benchmark_overprice.add_argument(
        "--anos",
        type=int,
        nargs="+",
        help="Anos do manifesto a medir; por padrão, mede todos.",
    )
    benchmark_overprice.add_argument(
        "--output",
        type=Path,
        help="Arquivo JSON de saída; o padrão fica no diretório da execução.",
    )
    benchmark_overprice.add_argument(
        "--explain-analyze",
        action="store_true",
        help="Executa uma segunda passagem com EXPLAIN ANALYZE e BUFFERS.",
    )

    validate = commands.add_parser(
        "validate",
        help="Concilia banco, checkpoints, Parquets e cobertura geográfica.",
    )
    validate.add_argument("run_id")

    activate = commands.add_parser(
        "activate",
        help="Torna uma execução validada a geração ativa da aplicação.",
    )
    activate.add_argument("run_id")

    rollback = commands.add_parser(
        "rollback",
        help="Restaura atomicamente a geração ativa anterior ou a indicada.",
    )
    rollback.add_argument("run_id", nargs="?")

    resume = commands.add_parser(
        "resume",
        help="Retoma as etapas pendentes ou com falha de uma execução.",
    )
    resume.add_argument("run_id")
    resume.add_argument("--no-activate", action="store_true")

    cleanup = commands.add_parser(
        "cleanup",
        help="Lista ou remove gerações antigas preservando a ativa e seu rollback.",
    )
    cleanup.add_argument("--keep", type=int, default=2)
    cleanup.add_argument(
        "--cache-max-age-days",
        type=int,
        default=90,
        help="Remove entradas do cache compartilhado sem uso há mais dias.",
    )
    cleanup.add_argument(
        "--execute",
        action="store_true",
        help="Efetiva as remoções; sem esta opção apenas mostra o plano.",
    )
    return parser


def show_plan(config: PipelineConfig) -> None:
    config.validate()
    plan = {
        "input": str(config.input_path.resolve()),
        "input_size": config.input_path.stat().st_size,
        "parameters": config.parameters(),
        "steps": list(PIPELINE_STEPS),
        "writes_data": False,
    }
    print(json.dumps(plan, ensure_ascii=False, indent=2))


def create_run(config: PipelineConfig, runs_dir: Path) -> str:
    manifest = PipelineManifest.create(config, repository=REPOSITORY_DIR)
    destination = manifest.write_atomic(runs_dir)
    engine = create_registry_engine()
    try:
        registry = PipelineRegistry(engine)
        with registry.exclusive_lock():
            registry.create_run(manifest)
    finally:
        engine.dispose()
    print(json.dumps({"run_id": manifest.run_id, "manifest": str(destination)}, ensure_ascii=False))
    return manifest.run_id


def show_status(run_id: str) -> None:
    engine = create_registry_engine()
    try:
        result = PipelineRegistry(engine).get_run(run_id)
    finally:
        engine.dispose()
    if result is None:
        raise RuntimeError(f"Execução não encontrada: {run_id}")
    print(json.dumps(result, ensure_ascii=False, indent=2, default=json_default))


def run_load(run_id: str) -> None:
    from load_empenhos import main as load_empenhos

    engine = create_registry_engine()
    try:
        registry = PipelineRegistry(engine)
        with registry.exclusive_lock():
            result = execute_load_step(
                registry,
                engine,
                run_id,
                loader=load_empenhos,
            )
    finally:
        engine.dispose()
    print(json.dumps(result, ensure_ascii=False, indent=2, default=json_default))


def run_embeddings(run_id: str) -> None:
    from generate_embeddings import main as generate_embeddings

    engine = create_registry_engine()
    try:
        registry = PipelineRegistry(engine)
        with registry.exclusive_lock():
            result = execute_embeddings_step(
                registry,
                engine,
                run_id,
                generator=generate_embeddings,
            )
    finally:
        engine.dispose()
    print(json.dumps(result, ensure_ascii=False, indent=2, default=json_default))


def run_distances(run_id: str) -> None:
    from generate_distances import main as generate_distances

    engine = create_registry_engine()
    try:
        registry = PipelineRegistry(engine)
        with registry.exclusive_lock():
            result = execute_distances_step(
                registry,
                engine,
                run_id,
                generator=generate_distances,
            )
    finally:
        engine.dispose()
    print(json.dumps(result, ensure_ascii=False, indent=2, default=json_default))


def run_groups(run_id: str, runs_dir: Path) -> None:
    from auditoria.gerar_grupos_fracionamento import main as generate_groups

    run_dir = runs_dir / run_id
    engine = create_registry_engine()
    try:
        registry = PipelineRegistry(engine)
        with registry.exclusive_lock():
            result = execute_groups_step(
                registry,
                engine,
                run_id,
                run_dir=run_dir,
                artifacts_dir=run_dir / "artifacts" / "fracionamento",
                generator=generate_groups,
            )
    finally:
        engine.dispose()
    print(json.dumps(result, ensure_ascii=False, indent=2, default=json_default))


def run_variability_geography(run_id: str) -> None:
    from geografia.variabilidade import consolidate_variability_geography

    engine = create_registry_engine()
    try:
        registry = PipelineRegistry(engine)
        with registry.exclusive_lock():
            result = execute_variability_geography_step(
                registry,
                engine,
                run_id,
                geojson_path=DEFAULT_GEOJSON,
                aliases_path=DEFAULT_GEO_ALIASES,
                consolidator=consolidate_variability_geography,
            )
    finally:
        engine.dispose()
    print(json.dumps(result, ensure_ascii=False, indent=2, default=json_default))


def run_overprice_geography(run_id: str) -> None:
    from geografia.sobrepreco import consolidate_overprice_geography

    engine = create_registry_engine()
    try:
        registry = PipelineRegistry(engine)
        with registry.exclusive_lock():
            result = execute_overprice_geography_step(
                registry,
                engine,
                run_id,
                geojson_path=DEFAULT_GEOJSON,
                aliases_path=DEFAULT_GEO_ALIASES,
                consolidator=consolidate_overprice_geography,
            )
    finally:
        engine.dispose()
    print(json.dumps(result, ensure_ascii=False, indent=2, default=json_default))


def benchmark_overprice_run(
    run_id: str,
    runs_dir: Path,
    *,
    years: list[int] | None,
    output: Path | None,
    explain_analyze: bool,
) -> dict:
    from geografia.benchmark_sobrepreco import benchmark_overprice_geography

    engine = create_registry_engine()
    try:
        registry = PipelineRegistry(engine)
        with registry.exclusive_lock():
            run = registry.get_run(run_id)
            if run is None:
                raise RuntimeError(f"Execução não encontrada: {run_id}")
            step_status = {
                item["step_name"]: item["status"] for item in run.get("steps", [])
            }
            if step_status.get("generate_embeddings") != "completed":
                raise RuntimeError(
                    "O benchmark de sobrepreço exige embeddings concluídos."
                )
            configured_years = [int(year) for year in run["parameters"]["years"]]
            selected_years = (
                configured_years if years is None else [int(year) for year in years]
            )
            if len(selected_years) != len(set(selected_years)):
                raise ValueError("--anos não aceita duplicatas.")
            invalid_years = sorted(set(selected_years) - set(configured_years))
            if invalid_years:
                raise ValueError(
                    "Anos fora do manifesto: " + ", ".join(map(str, invalid_years))
                )
            if not selected_years:
                raise ValueError("Informe ao menos um ano para o benchmark.")

            parameters = run["parameters"]
            reports = [
                benchmark_overprice_geography(
                    engine,
                    schema=run["staging_schema"],
                    year=year,
                    geojson_path=DEFAULT_GEOJSON,
                    aliases_path=DEFAULT_GEO_ALIASES,
                    max_distance=float(
                        parameters.get("overprice_max_distance", 0.30)
                    ),
                    reference_limit=int(
                        parameters.get("overprice_reference_limit", 200)
                    ),
                    min_sample=int(parameters.get("overprice_min_sample", 20)),
                    min_distinct_values=int(
                        parameters.get("overprice_min_distinct_values", 4)
                    ),
                    iqr_multiplier=float(
                        parameters.get("overprice_iqr_multiplier", 1.5)
                    ),
                    explain_analyze=explain_analyze,
                )
                for year in selected_years
            ]
    finally:
        engine.dispose()

    current_revision, current_dirty = repository_state(REPOSITORY_DIR)
    destination = output or (
        runs_dir / run_id / "benchmarks"
        / ("sobrepreco_" + "_".join(map(str, selected_years)) + ".json")
    )
    payload = {
        "run_id": run_id,
        "staging_schema": run["staging_schema"],
        "source_sha256": run.get("source_sha256"),
        "pipeline_code_revision": run.get("code_revision"),
        "benchmark_code_revision": current_revision,
        "benchmark_code_dirty": current_dirty,
        "explain_analyze": bool(explain_analyze),
        "anos": reports,
        "resumo": {
            "quantidade_anos": len(reports),
            "pivos_retornados": sum(
                item["resultado"]["pivos_retornados"] for item in reports
            ),
            "tempo_consulta_e_analise_segundos": sum(
                item["desempenho"]["consulta_e_analise_segundos"] for item in reports
            ),
        },
        "arquivo": str(destination.resolve()),
    }
    write_json_atomic(destination, payload)
    return payload


def validate_run(run_id: str, runs_dir: Path) -> None:
    from .validation import validate_generation

    run_dir = runs_dir / run_id
    engine = create_registry_engine()
    try:
        registry = PipelineRegistry(engine)
        with registry.exclusive_lock():
            result = execute_validation_step(
                registry,
                engine,
                run_id,
                run_dir=run_dir,
                report_path=run_dir / "validation_report.json",
                artifacts_dir=run_dir / "artifacts" / "fracionamento",
                geojson_path=DEFAULT_GEOJSON,
                aliases_path=DEFAULT_GEO_ALIASES,
                validator=validate_generation,
            )
    finally:
        engine.dispose()
    print(json.dumps(result, ensure_ascii=False, indent=2, default=json_default))


def activate_run(run_id: str) -> None:
    engine = create_registry_engine()
    try:
        registry = PipelineRegistry(engine)
        with registry.exclusive_lock():
            ensure_application_model(registry.get_run(run_id))
            result = registry.activate_generation(run_id)
    finally:
        engine.dispose()
    print(json.dumps(result, ensure_ascii=False, indent=2, default=json_default))


def rollback_run(run_id: str | None) -> None:
    engine = create_registry_engine()
    try:
        registry = PipelineRegistry(engine)
        with registry.exclusive_lock():
            active = registry.get_active_run()
            if active is None:
                raise RuntimeError("Não existe geração ativa para rollback.")
            target_id = run_id or active.get("previous_run_id")
            if not target_id:
                raise RuntimeError("A geração ativa não registra uma geração anterior.")
            ensure_application_model(registry.get_run(target_id))
            result = registry.rollback_generation(target_id)
    finally:
        engine.dispose()
    print(json.dumps(result, ensure_ascii=False, indent=2, default=json_default))


def ensure_application_model(run: dict | None) -> None:
    if run is None:
        raise RuntimeError("Execução não encontrada.")
    configured_model = resolve_model()[0]
    configured_revision = resolve_model_identity(configured_model)[0]
    parameters = run.get("parameters") or {}
    if parameters.get("framework", "huggingface") != "huggingface":
        raise RuntimeError("A aplicação só pode ativar embeddings do framework huggingface.")
    if parameters.get("model") != configured_model:
        raise RuntimeError(
            "O modelo da geração diverge do modelo configurado na aplicação: "
            f"{parameters.get('model')} != {configured_model}"
        )
    if (
        parameters.get("model_revision") is not None
        and parameters.get("model_revision") != configured_revision
    ):
        raise RuntimeError(
            "A revisão do modelo da geração diverge da revisão configurada na "
            f"aplicação: {parameters.get('model_revision')} != {configured_revision}"
        )


def orchestrate_run(
    registry: PipelineRegistry,
    engine,
    run_id: str,
    runs_dir: Path,
    *,
    activate: bool = True,
    components: dict | None = None,
) -> dict:
    run = registry.get_run(run_id)
    verify_resume_identity(run)
    registry.recover_interrupted_steps(run_id)

    if components is None:
        from auditoria.gerar_grupos_fracionamento import main as generate_groups
        from generate_distances import main as generate_distances
        from generate_embeddings import main as generate_embeddings
        from geografia.sobrepreco import consolidate_overprice_geography
        from geografia.variabilidade import consolidate_variability_geography
        from load_empenhos import main as load_empenhos
        from .validation import validate_generation

        components = {
            "load": load_empenhos,
            "embeddings": generate_embeddings,
            "distances": generate_distances,
            "groups": generate_groups,
            "variability_geography": consolidate_variability_geography,
            "overprice_geography": consolidate_overprice_geography,
            "validator": validate_generation,
        }

    run_dir = runs_dir / run_id
    executed = []

    def statuses() -> dict[str, str]:
        current = registry.get_run(run_id)
        if current is None:
            raise RuntimeError(f"Execução não encontrada: {run_id}")
        return {step["step_name"]: step["status"] for step in current["steps"]}

    state = statuses()
    if state.get("load_empenhos") != "completed":
        execute_load_step(registry, engine, run_id, loader=components["load"])
        executed.append("load_empenhos")
    state = statuses()
    if state.get("generate_embeddings") != "completed":
        execute_embeddings_step(
            registry, engine, run_id, generator=components["embeddings"]
        )
        executed.append("generate_embeddings")
    state = statuses()
    if state.get("refresh_materialized_views") != "completed":
        execute_views_step(registry, engine, run_id)
        executed.append("refresh_materialized_views")
    state = statuses()
    if state.get("generate_distances") != "completed":
        execute_distances_step(
            registry, engine, run_id, generator=components["distances"]
        )
        executed.append("generate_distances")
    state = statuses()
    if state.get("generate_fraud_groups") != "completed":
        execute_groups_step(
            registry,
            engine,
            run_id,
            run_dir=run_dir,
            artifacts_dir=run_dir / "artifacts" / "fracionamento",
            generator=components["groups"],
        )
        executed.append("generate_fraud_groups")
    state = statuses()
    if state.get("generate_variability_geography") != "completed":
        execute_variability_geography_step(
            registry,
            engine,
            run_id,
            geojson_path=DEFAULT_GEOJSON,
            aliases_path=DEFAULT_GEO_ALIASES,
            consolidator=components["variability_geography"],
        )
        executed.append("generate_variability_geography")
    state = statuses()
    if state.get("generate_overprice_geography") != "completed":
        execute_overprice_geography_step(
            registry,
            engine,
            run_id,
            geojson_path=DEFAULT_GEOJSON,
            aliases_path=DEFAULT_GEO_ALIASES,
            consolidator=components["overprice_geography"],
        )
        executed.append("generate_overprice_geography")
    state = statuses()
    if state.get("validate_artifacts") != "completed":
        execute_validation_step(
            registry,
            engine,
            run_id,
            run_dir=run_dir,
            report_path=run_dir / "validation_report.json",
            artifacts_dir=run_dir / "artifacts" / "fracionamento",
            geojson_path=DEFAULT_GEOJSON,
            aliases_path=DEFAULT_GEO_ALIASES,
            validator=components["validator"],
        )
        executed.append("validate_artifacts")
    state = statuses()
    if activate and state.get("activate_generation") != "completed":
        ensure_application_model(registry.get_run(run_id))
        registry.activate_generation(run_id)
        executed.append("activate_generation")

    final = registry.get_run(run_id)
    return {
        "run_id": run_id,
        "status": final["status"],
        "executed": executed,
        "steps": final["steps"],
    }


def verify_resume_identity(run: dict | None) -> None:
    if run is None:
        raise RuntimeError("Execução não encontrada.")
    checks = [
        (run.get("source_path"), run.get("source_sha256"), "entrada"),
    ]
    parameters = run.get("parameters") or {}
    if parameters.get("reduced_embeds"):
        checks.append((
            parameters["reduced_embeds"],
            parameters.get("reduced_embeds_sha256"),
            "projeções reduzidas",
        ))
    if parameters.get("filter_nature"):
        checks.append((
            parameters.get("nature_policy"),
            parameters.get("nature_policy_sha256"),
            "política de natureza",
        ))
    for location, expected_hash, label in checks:
        path = Path(location) if location else None
        if not path or not path.is_file() or not expected_hash or sha256_file(path) != expected_hash:
            raise RuntimeError(f"O arquivo de {label} está ausente ou foi alterado.")

    current_revision, current_dirty = repository_state(REPOSITORY_DIR)
    if run.get("code_revision") and current_revision != run["code_revision"]:
        raise RuntimeError("A revisão do código mudou desde a criação da execução.")
    if run.get("code_dirty") is not None and current_dirty != run["code_dirty"]:
        raise RuntimeError("O estado de alterações locais mudou desde a criação da execução.")


def create_and_run(config: PipelineConfig, runs_dir: Path, *, activate: bool) -> dict:
    manifest = PipelineManifest.create(config, repository=REPOSITORY_DIR)
    manifest.write_atomic(runs_dir)
    engine = create_registry_engine()
    try:
        registry = PipelineRegistry(engine)
        with registry.exclusive_lock():
            registry.create_run(manifest)
            return orchestrate_run(
                registry, engine, manifest.run_id, runs_dir, activate=activate
            )
    finally:
        engine.dispose()


def resume_run(run_id: str, runs_dir: Path, *, activate: bool) -> dict:
    engine = create_registry_engine()
    try:
        registry = PipelineRegistry(engine)
        with registry.exclusive_lock():
            return orchestrate_run(
                registry, engine, run_id, runs_dir, activate=activate
            )
    finally:
        engine.dispose()


def cleanup_runs(
    runs_dir: Path,
    *,
    keep: int,
    execute: bool,
    cache_max_age_days: int = 90,
) -> dict:
    if keep < 0:
        raise ValueError("--keep não pode ser negativo")
    if cache_max_age_days < 1:
        raise ValueError("--cache-max-age-days deve ser positivo")
    engine = create_registry_engine()
    removed = []
    warnings = []
    cache_candidates = 0
    cache_removed = 0
    try:
        registry = PipelineRegistry(engine)
        with registry.exclusive_lock():
            candidates = registry.list_cleanup_candidates(keep)
            with engine.begin() as connection:
                cache_candidates = int(
                    connection.execute(
                        text(
                            """
                            SELECT count(*)
                            FROM nemesis_cache.variabilidade_semantica
                            WHERE last_used_at < now() - make_interval(days => :days)
                            """
                        ),
                        {"days": cache_max_age_days},
                    ).scalar_one()
                )
                if execute and cache_candidates:
                    cache_removed = connection.execute(
                        text(
                            """
                            DELETE FROM nemesis_cache.variabilidade_semantica
                            WHERE last_used_at < now() - make_interval(days => :days)
                            """
                        ),
                        {"days": cache_max_age_days},
                    ).rowcount
            if execute:
                for candidate in candidates:
                    removed.append(registry.delete_generation(candidate["run_id"]))
                    run_dir = runs_dir / candidate["run_id"]
                    try:
                        if run_dir.exists():
                            shutil.rmtree(run_dir)
                    except OSError as exc:
                        warnings.append(f"{run_dir}: {exc}")
    finally:
        engine.dispose()
    return {
        "mode": "execute" if execute else "plan",
        "keep": keep,
        "candidates": candidates,
        "removed": removed,
        "cache_max_age_days": cache_max_age_days,
        "cache_candidates": cache_candidates,
        "cache_removed": cache_removed,
        "warnings": warnings,
    }


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "plan":
            show_plan(config_from_args(args))
        elif args.command == "create":
            create_run(config_from_args(args), args.runs_dir)
        elif args.command == "run":
            result = create_and_run(
                config_from_args(args), args.runs_dir, activate=not args.no_activate
            )
            print(json.dumps(result, ensure_ascii=False, indent=2, default=json_default))
        elif args.command == "status":
            show_status(args.run_id)
        elif args.command == "run-load":
            run_load(args.run_id)
        elif args.command == "run-embeddings":
            run_embeddings(args.run_id)
        elif args.command == "run-distances":
            run_distances(args.run_id)
        elif args.command == "run-groups":
            run_groups(args.run_id, args.runs_dir)
        elif args.command == "run-variability-geography":
            run_variability_geography(args.run_id)
        elif args.command == "run-overprice-geography":
            run_overprice_geography(args.run_id)
        elif args.command == "benchmark-overprice":
            result = benchmark_overprice_run(
                args.run_id,
                args.runs_dir,
                years=args.anos,
                output=args.output,
                explain_analyze=args.explain_analyze,
            )
            print(json.dumps(result, ensure_ascii=False, indent=2, default=json_default))
        elif args.command == "validate":
            validate_run(args.run_id, args.runs_dir)
        elif args.command == "activate":
            activate_run(args.run_id)
        elif args.command == "rollback":
            rollback_run(args.run_id)
        elif args.command == "resume":
            result = resume_run(
                args.run_id, args.runs_dir, activate=not args.no_activate
            )
            print(json.dumps(result, ensure_ascii=False, indent=2, default=json_default))
        elif args.command == "cleanup":
            result = cleanup_runs(
                args.runs_dir,
                keep=args.keep,
                execute=args.execute,
                cache_max_age_days=args.cache_max_age_days,
            )
            print(json.dumps(result, ensure_ascii=False, indent=2, default=json_default))
        return 0
    except (OSError, RuntimeError, SQLAlchemyError, ValueError) as exc:
        parser.exit(2, f"Erro: {exc}\n")


if __name__ == "__main__":
    raise SystemExit(main())
