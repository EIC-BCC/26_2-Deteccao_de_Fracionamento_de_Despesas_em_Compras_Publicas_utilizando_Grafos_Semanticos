-- Sessões opacas, limitação de login e auditoria administrativa.
-- Migração idempotente; aplique antes de habilitar autenticação por cookie.

CREATE TABLE IF NOT EXISTS public.auth_sessions (
    token_hash char(64) PRIMARY KEY,
    csrf_token_hash char(64) NOT NULL,
    user_id bigint NOT NULL REFERENCES public.users(id) ON DELETE CASCADE,
    created_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz NOT NULL,
    last_seen_at timestamptz NOT NULL DEFAULT now(),
    revoked_at timestamptz,
    revocation_reason text,
    ip_address inet,
    user_agent text
);

CREATE INDEX IF NOT EXISTS idx_auth_sessions_user_active
    ON public.auth_sessions (user_id, expires_at)
    WHERE revoked_at IS NULL;

CREATE INDEX IF NOT EXISTS idx_auth_sessions_expiration
    ON public.auth_sessions (expires_at);

CREATE TABLE IF NOT EXISTS public.auth_login_throttles (
    bucket_type text NOT NULL CHECK (bucket_type IN ('account', 'origin')),
    bucket_key char(64) NOT NULL,
    window_started_at timestamptz NOT NULL,
    failed_attempts integer NOT NULL DEFAULT 0 CHECK (failed_attempts >= 0),
    locked_until timestamptz,
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (bucket_type, bucket_key)
);

CREATE INDEX IF NOT EXISTS idx_auth_login_throttles_cleanup
    ON public.auth_login_throttles (updated_at);

CREATE TABLE IF NOT EXISTS public.admin_audit_events (
    id bigserial PRIMARY KEY,
    occurred_at timestamptz NOT NULL DEFAULT now(),
    request_id uuid NOT NULL,
    actor_user_id bigint REFERENCES public.users(id) ON DELETE SET NULL,
    actor_username text NOT NULL,
    action text NOT NULL,
    target_type text NOT NULL,
    target_id text,
    before_state jsonb,
    after_state jsonb,
    ip_address inet,
    user_agent text
);

CREATE INDEX IF NOT EXISTS idx_admin_audit_events_occurred
    ON public.admin_audit_events (occurred_at DESC, id DESC);

CREATE INDEX IF NOT EXISTS idx_admin_audit_events_actor
    ON public.admin_audit_events (actor_user_id, occurred_at DESC);

COMMENT ON TABLE public.admin_audit_events IS
    'Trilha append-only; estados não devem conter senhas, hashes ou tokens.';

INSERT INTO public.permissions (code)
VALUES ('admin.audit.read')
ON CONFLICT (code) DO NOTHING;

INSERT INTO public.role_permissions (role_id, permission_id)
SELECT r.id, p.id
FROM public.roles r
JOIN public.permissions p ON p.code = 'admin.audit.read'
WHERE r.name = 'admin'
ON CONFLICT DO NOTHING;
