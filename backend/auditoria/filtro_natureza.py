"""Política de natureza da despesa e SQL compartilhado pela seleção e diagnóstico."""
import hashlib
import json
from pathlib import Path

POLITICA_PADRAO = Path(__file__).with_name('politica_natureza_sigfis_2026.json')


def carregar_politica(path):
    conteudo = Path(path).read_bytes()
    politica = json.loads(conteudo)
    if not isinstance(politica, dict):
        raise ValueError("A política deve ser um objeto JSON")
    for campo, tamanho, permitidos in (
        ('gnds_excluidos', 1, set('123456')),
        ('elementos_excluidos', 2, {f'{n:02d}' for n in range(1, 100)}),
    ):
        valores = politica.get(campo)
        if not isinstance(valores, list) or any(
            not isinstance(v, str) or len(v) != tamanho or v not in permitidos
            for v in valores
        ):
            raise ValueError(f'{campo}: informe uma lista de códigos textuais válidos')
        if len(valores) != len(set(valores)):
            raise ValueError(f'{campo}: códigos duplicados')
    if not politica.get('nome') or not politica.get('referencia'):
        raise ValueError('A política deve conter nome e referencia')
    politica['sha256'] = hashlib.sha256(conteudo).hexdigest()
    return politica


# O CASE evita converter NaN, infinito, frações e números fora do intervalo.
# Valida categoria, GND e elemento antes de classificar; descrições não são códigos.
CTE_NATUREZA = r"""
WITH candidatos AS (
    SELECT e.*,
           CASE WHEN e.cod_elem BETWEEN 10000000 AND 99999999
                     AND e.cod_elem = trunc(e.cod_elem)
                THEN e.cod_elem::bigint::text END AS codigo_principal,
           CASE WHEN e.elemento >= 10000000
                THEN right(e.elemento::text, 8) END AS codigo_sufixo
    FROM empenhos e
    WHERE e.vlr_empenhado <= :limite AND e.ano = :ano
      AND e.dtempenho BETWEEN :data_inicio AND :data_fim
), normalizados AS (
    SELECT candidatos.*,
           CASE WHEN codigo_principal ~ '^[34][1-6][0-9]{2}(0[1-9]|[1-9][0-9])[0-9]{2}$'
                THEN codigo_principal
                WHEN codigo_sufixo ~ '^[34][1-6][0-9]{2}(0[1-9]|[1-9][0-9])[0-9]{2}$'
                THEN codigo_sufixo END AS natureza,
           CASE WHEN codigo_principal ~ '^[34][1-6][0-9]{2}(0[1-9]|[1-9][0-9])[0-9]{2}$'
                THEN 'cod_elem'
                WHEN codigo_sufixo ~ '^[34][1-6][0-9]{2}(0[1-9]|[1-9][0-9])[0-9]{2}$'
                THEN 'elemento' ELSE 'desconhecida' END AS fonte_natureza
    FROM candidatos
), classificados AS (
    SELECT normalizados.*,
           substring(natureza, 2, 1) AS gnd,
           substring(natureza, 5, 2) AS elemento_codigo,
           CASE WHEN :filtrar AND substring(natureza, 2, 1) = ANY(CAST(:gnds AS text[]))
                THEN 'gnd'
                WHEN :filtrar AND substring(natureza, 5, 2) = ANY(CAST(:elementos AS text[]))
                THEN 'elemento' ELSE 'mantido' END AS motivo
    FROM normalizados
)
"""

SQL_SELECAO = CTE_NATUREZA + """
SELECT idempenho, ente, idunid, elemdespesatce, vlr_empenhado,
       dtempenho, historico, credor
FROM classificados WHERE motivo = 'mantido'
ORDER BY ente, idunid, elemdespesatce, dtempenho
"""
SQL_DIAGNOSTICO = CTE_NATUREZA + """
SELECT motivo, fonte_natureza, gnd, elemento_codigo, count(*) AS quantidade
FROM classificados GROUP BY motivo, fonte_natureza, gnd, elemento_codigo
ORDER BY motivo, fonte_natureza, gnd, elemento_codigo
"""
