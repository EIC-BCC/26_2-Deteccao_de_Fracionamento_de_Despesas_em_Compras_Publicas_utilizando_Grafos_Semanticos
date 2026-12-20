-- Eventos de uso minimizados para acompanhamento administrativo.
-- Migração idempotente. Não armazena corpos, parâmetros, cookies ou tokens.

CREATE TABLE IF NOT EXISTS public.usage_events (
    id bigserial PRIMARY KEY,
    occurred_at timestamptz NOT NULL DEFAULT now(),
    request_id uuid NOT NULL UNIQUE,
    user_id bigint REFERENCES public.users(id) ON DELETE SET NULL,
    username_snapshot text NOT NULL,
    feature_code text NOT NULL,
    action_code text NOT NULL,
    source text NOT NULL DEFAULT 'api' CHECK (source IN ('api', 'web')),
    route_template text NOT NULL,
    http_method text NOT NULL,
    response_status integer NOT NULL CHECK (response_status BETWEEN 100 AND 599),
    duration_ms numeric(12, 2) NOT NULL CHECK (duration_ms >= 0),
    metadata jsonb NOT NULL DEFAULT '{}'::jsonb,
    CONSTRAINT usage_events_metadata_object
        CHECK (jsonb_typeof(metadata) = 'object')
);

CREATE INDEX IF NOT EXISTS idx_usage_events_occurred
    ON public.usage_events (occurred_at DESC, id DESC);

CREATE INDEX IF NOT EXISTS idx_usage_events_user_occurred
    ON public.usage_events (user_id, occurred_at DESC);

CREATE INDEX IF NOT EXISTS idx_usage_events_feature_occurred
    ON public.usage_events (feature_code, occurred_at DESC);

COMMENT ON TABLE public.usage_events IS
    'Telemetria funcional minimizada; não deve receber conteúdo de consultas, corpos, credenciais, cookies, tokens ou resultados analíticos.';

INSERT INTO public.permissions (code)
VALUES ('admin.usage.read')
ON CONFLICT (code) DO NOTHING;

-- Corrige instalações que tenham executado uma versão antiga de concessão
-- genérica de permissões aos papéis avaliadores.
DELETE FROM public.role_permissions rp
USING public.roles r, public.permissions p
WHERE rp.role_id = r.id
  AND rp.permission_id = p.id
  AND p.code = 'admin.usage.read'
  AND r.name <> 'admin';

INSERT INTO public.role_permissions (role_id, permission_id)
SELECT r.id, p.id
FROM public.roles r
JOIN public.permissions p ON p.code = 'admin.usage.read'
WHERE r.name = 'admin'
ON CONFLICT DO NOTHING;
