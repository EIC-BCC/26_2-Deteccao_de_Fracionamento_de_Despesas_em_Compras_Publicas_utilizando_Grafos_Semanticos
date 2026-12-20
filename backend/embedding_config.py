"""Resolução da identidade do modelo compartilhada por produtores e consumidores."""
import hashlib
from pathlib import Path
import re
import yaml

CONFIG_PATH = Path(__file__).with_name('config.yaml')
GLOVE_MODEL = 'glove.6B.100d/repeat-384-v1'
GLOVE_REVISION = 'glove.6B.100d-repeat-384-v1'
DIMENSION = 384


def resolve_model(model=None, config_path=CONFIG_PATH):
    if model is None:
        with open(config_path) as f:
            config = yaml.safe_load(f)
        model = config.get('embedding_model') if isinstance(config, dict) else None
        source = 'config.yaml'
    else:
        source = '--model'
    if not isinstance(model, str) or not model.strip():
        raise ValueError('Informe um modelo não vazio em --model ou embedding_model no YAML')
    model = model.strip()
    if Path(model).is_dir():
        model = str(Path(model).resolve())
    return model, source


def _configured_identity(config_path=CONFIG_PATH):
    with open(config_path) as source:
        config = yaml.safe_load(source)
    if not isinstance(config, dict):
        return None, None
    return config.get('embedding_model'), config.get('embedding_model_revision')


def sha256_directory(path: Path) -> str:
    """Identifica um modelo local pelo conteúdo e pelos caminhos relativos."""
    digest = hashlib.sha256()
    files = sorted(item for item in path.rglob('*') if item.is_file())
    if not files:
        raise ValueError(f'O diretório do modelo está vazio: {path}')
    for item in files:
        relative = item.relative_to(path).as_posix().encode('utf-8')
        digest.update(len(relative).to_bytes(8, 'big'))
        digest.update(relative)
        with item.open('rb') as source:
            while chunk := source.read(1024 * 1024):
                digest.update(chunk)
    return digest.hexdigest()


def resolve_model_identity(model_name, revision=None, config_path=CONFIG_PATH):
    """Retorna revisão imutável e hash opcional do artefato local."""
    local_path = Path(model_name)
    if local_path.is_dir():
        artifact_hash = sha256_directory(local_path)
        resolved_revision = revision.strip() if isinstance(revision, str) and revision.strip() else f'sha256:{artifact_hash}'
        return resolved_revision, artifact_hash

    if revision is None:
        configured_model, configured_revision = _configured_identity(config_path)
        if configured_model == model_name:
            revision = configured_revision
    if not isinstance(revision, str) or not revision.strip():
        raise ValueError(
            'Informe --model-revision para modelos remotos ou configure '
            'embedding_model_revision no YAML'
        )
    revision = revision.strip()
    if model_name != GLOVE_MODEL and not re.fullmatch(r'[0-9a-f]{40}', revision):
        raise ValueError(
            'A revisão de um modelo remoto deve ser o commit SHA hexadecimal '
            'completo de 40 caracteres'
        )
    return revision, None
