from __future__ import annotations

from django.db import migrations


def install_runtime_write_boundary(apps: object, schema_editor: object) -> None:
    del apps
    connection = schema_editor.connection  # type: ignore[attr-defined]
    if connection.vendor != "postgresql":
        return

    statements = [
        """
        CREATE TABLE IF NOT EXISTS rbac_database_runtime_roles (
            role_name text NOT NULL,
            role_kind text NOT NULL CHECK (role_kind IN ('api', 'worker')),
            configured_at timestamptz NOT NULL DEFAULT statement_timestamp(),
            PRIMARY KEY (role_name, role_kind)
        )
        """,
        """
        CREATE UNIQUE INDEX IF NOT EXISTS uq_rbac_database_runtime_role_name
        ON rbac_database_runtime_roles (role_name)
        """,
        """
        REVOKE ALL ON TABLE rbac_database_runtime_roles FROM PUBLIC
        """,
        """
        CREATE OR REPLACE FUNCTION flexschools_schema_owner_session()
        RETURNS boolean
        LANGUAGE sql
        STABLE
        SECURITY DEFINER
        SET search_path = pg_catalog, public
        AS $$
            SELECT session_user = pg_get_userbyid(relation.relowner)
            FROM pg_class AS relation
            JOIN pg_namespace AS namespace
              ON namespace.oid = relation.relnamespace
            WHERE namespace.nspname = 'public'
              AND relation.relname = 'rbac_role_assignments'
        $$
        """,
        """
        CREATE OR REPLACE FUNCTION flexschools_session_is_runtime_kind(
            expected_kind text
        )
        RETURNS boolean
        LANGUAGE sql
        STABLE
        SECURITY DEFINER
        SET search_path = pg_catalog, public
        AS $$
            SELECT EXISTS (
                SELECT 1
                FROM public.rbac_database_runtime_roles
                WHERE role_name = session_user
                  AND role_kind = expected_kind
            )
        $$
        """,
        """
        CREATE OR REPLACE FUNCTION flexschools_reject_runtime_direct_mutation()
        RETURNS trigger
        LANGUAGE plpgsql
        SET search_path = pg_catalog, public
        AS $$
        BEGIN
            IF EXISTS (
                SELECT 1
                FROM public.rbac_database_runtime_roles
                WHERE role_name = current_user
            ) THEN
                RAISE EXCEPTION
                    'runtime roles must use the authorised write service for %',
                    TG_TABLE_NAME
                    USING ERRCODE = '42501';
            END IF;
            IF TG_OP = 'DELETE' THEN
                RETURN OLD;
            END IF;
            RETURN NEW;
        END;
        $$
        """,
        """
        CREATE OR REPLACE FUNCTION flexschools_actor_can_assign_role(
            actor_id uuid,
            target_role_id uuid,
            target_school_id uuid
        )
        RETURNS boolean
        LANGUAGE sql
        STABLE
        SECURITY DEFINER
        SET search_path = pg_catalog, public
        AS $$
            WITH target_role AS (
                SELECT id, code, scope
                FROM public.rbac_roles
                WHERE id = target_role_id
            )
            SELECT EXISTS (
                SELECT 1
                FROM public.identity_users AS actor
                JOIN public.rbac_role_assignments AS assignment
                  ON assignment.user_id = actor.id
                 AND assignment.revoked_at IS NULL
                JOIN public.rbac_roles AS actor_role
                  ON actor_role.id = assignment.role_id
                JOIN public.rbac_role_permissions AS role_permission
                  ON role_permission.role_id = actor_role.id
                JOIN public.rbac_permissions AS permission
                  ON permission.id = role_permission.permission_id
                CROSS JOIN target_role
                WHERE actor.id = actor_id
                  AND actor.status = 'active'
                  AND NOT EXISTS (
                      SELECT 1
                      FROM public.identity_invitations AS reservation
                      WHERE reservation.reservation_assignment_id = assignment.id
                        AND reservation.status <> 'accepted'
                  )
                  AND (
                      (
                          actor_role.scope = 'platform'
                          AND assignment.school_id IS NULL
                          AND permission.code = 'platform.roles.assign'
                      )
                      OR (
                          target_role.scope = 'school'
                          AND target_role.code <> 'school_owner'
                          AND assignment.school_id = target_school_id
                          AND permission.code = 'school.roles.assign'
                          AND EXISTS (
                              SELECT 1
                              FROM public.identity_memberships AS membership
                              JOIN public.identity_schools AS school
                                ON school.id = membership.school_id
                              WHERE membership.user_id = actor_id
                                AND membership.school_id = target_school_id
                                AND membership.status = 'active'
                                AND school.status = 'active'
                          )
                      )
                  )
            )
        $$
        """,
        """
        CREATE OR REPLACE FUNCTION flexschools_insert_audit_event(
            event_id uuid,
            actor_id uuid,
            event_school_id uuid,
            event_action text,
            event_target_type text,
            event_target_id text,
            event_outcome text,
            event_metadata jsonb,
            event_request_id text,
            event_ip_address inet
        )
        RETURNS timestamptz
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = pg_catalog, public
        AS $$
        DECLARE
            created_timestamp timestamptz;
            context_user_id uuid;
            worker_target_id uuid;
            source_metadata jsonb;
            is_owner boolean := public.flexschools_schema_owner_session();
            is_api boolean := public.flexschools_session_is_runtime_kind('api');
            is_worker boolean := public.flexschools_session_is_runtime_kind('worker');
        BEGIN
            IF NOT (is_owner OR is_api OR is_worker) THEN
                RAISE EXCEPTION 'database identity cannot write audit events'
                    USING ERRCODE = '42501';
            END IF;

            context_user_id :=
                NULLIF(current_setting('flexschools.user_id', true), '')::uuid;
            IF is_api AND actor_id IS NOT NULL
               AND (context_user_id IS NULL OR actor_id <> context_user_id) THEN
                RAISE EXCEPTION 'API audit actor does not match the authenticated context'
                    USING ERRCODE = '42501';
            END IF;
            IF is_api AND actor_id IS NULL
               AND context_user_id IS NOT NULL
               AND event_action NOT IN (
                   'invitation.expired',
                   'role_assignment.reservation_revoked'
               ) THEN
                RAISE EXCEPTION 'authenticated API audit events require their actor'
                    USING ERRCODE = '42501';
            END IF;
            IF is_worker AND NOT is_api THEN
                IF actor_id IS NOT NULL
                   OR event_action NOT IN (
                       'checkout.expired',
                       'invitation.expired',
                       'role_assignment.reservation_revoked'
                   ) THEN
                    RAISE EXCEPTION
                        'worker audit writes are limited to system lifecycle events'
                        USING ERRCODE = '42501';
                END IF;
                IF event_school_id IS NULL
                   OR event_outcome <> 'success'
                   OR event_ip_address IS NOT NULL THEN
                    RAISE EXCEPTION
                        'worker lifecycle audits require a school, success outcome, and no IP address'
                        USING ERRCODE = '42501';
                END IF;
                BEGIN
                    worker_target_id := event_target_id::uuid;
                EXCEPTION
                    WHEN invalid_text_representation THEN
                        RAISE EXCEPTION 'worker audit target must be a UUID'
                            USING ERRCODE = '22023';
                END;

                source_metadata := NULL;
                CASE event_action
                    WHEN 'checkout.expired' THEN
                        IF event_target_type <> 'checkout' THEN
                            RAISE EXCEPTION
                                'worker audit target type does not match its action'
                                USING ERRCODE = '42501';
                        END IF;
                        SELECT jsonb_build_object(
                            'previous_status',
                            status_event.previous_status
                        )
                        INTO source_metadata
                        FROM public.payments_checkout_sessions AS checkout
                        JOIN LATERAL (
                            SELECT checkout_event.previous_status
                            FROM public.payments_checkout_status_events
                                AS checkout_event
                            WHERE checkout_event.checkout_id = checkout.id
                              AND checkout_event.school_id = checkout.school_id
                              AND checkout_event.current_status = 'expired'
                            ORDER BY
                                checkout_event.created_at DESC,
                                checkout_event.id DESC
                            LIMIT 1
                        ) AS status_event ON true
                        WHERE checkout.id = worker_target_id
                          AND checkout.school_id = event_school_id
                          AND checkout.status = 'expired'
                          AND checkout.expired_at IS NOT NULL;
                    WHEN 'invitation.expired' THEN
                        IF event_target_type <> 'invitation' THEN
                            RAISE EXCEPTION
                                'worker audit target type does not match its action'
                                USING ERRCODE = '42501';
                        END IF;
                        SELECT jsonb_build_object(
                            'reason',
                            assignment.revocation_reason,
                            'reservation_assignment_id',
                            invitation.reservation_assignment_id::text
                        )
                        INTO source_metadata
                        FROM public.identity_invitations AS invitation
                        JOIN public.rbac_role_assignments AS assignment
                          ON assignment.id =
                             invitation.reservation_assignment_id
                         AND assignment.school_id = invitation.school_id
                        WHERE invitation.id = worker_target_id
                          AND invitation.school_id = event_school_id
                          AND invitation.status = 'expired'
                          AND invitation.expires_at <= statement_timestamp()
                          AND invitation.accepted_by_id IS NULL
                          AND invitation.accepted_at IS NULL
                          AND invitation.revoked_at IS NULL
                          AND assignment.revoked_at IS NOT NULL;
                    WHEN 'role_assignment.reservation_revoked' THEN
                        IF event_target_type <> 'role_assignment' THEN
                            RAISE EXCEPTION
                                'worker audit target type does not match its action'
                                USING ERRCODE = '42501';
                        END IF;
                        SELECT jsonb_build_object(
                            'authorized_by_user_id',
                            assignment.revoked_by_id::text,
                            'invitation_id',
                            invitation.id::text,
                            'reason',
                            assignment.revocation_reason,
                            'role_code',
                            role.code,
                            'target_user_id',
                            assignment.user_id::text
                        )
                        INTO source_metadata
                        FROM public.rbac_role_assignments AS assignment
                        JOIN public.rbac_roles AS role
                          ON role.id = assignment.role_id
                        JOIN public.identity_invitations AS invitation
                          ON invitation.reservation_assignment_id = assignment.id
                         AND invitation.school_id = assignment.school_id
                        WHERE assignment.id = worker_target_id
                          AND assignment.school_id = event_school_id
                          AND assignment.revoked_at IS NOT NULL
                          AND assignment.revoked_by_id =
                              invitation.invited_by_id
                          AND length(btrim(assignment.revocation_reason)) >= 5
                          AND invitation.status = 'expired'
                          AND invitation.expires_at <= statement_timestamp()
                          AND invitation.accepted_by_id IS NULL
                          AND invitation.accepted_at IS NULL
                          AND invitation.revoked_at IS NULL;
                END CASE;

                IF source_metadata IS NULL THEN
                    RAISE EXCEPTION
                        'worker audit source state does not match the requested event'
                        USING ERRCODE = '42501';
                END IF;
                event_target_id := worker_target_id::text;
                event_metadata := source_metadata;
                PERFORM pg_advisory_xact_lock(
                    hashtextextended(
                        'flexschools.worker-audit:'
                        || event_action
                        || ':'
                        || event_target_id,
                        0
                    )
                );
                IF EXISTS (
                    SELECT 1
                    FROM public.rbac_audit_events AS existing_event
                    WHERE existing_event.school_id = event_school_id
                      AND existing_event.action = event_action
                      AND existing_event.target_type = event_target_type
                      AND existing_event.target_id = event_target_id
                ) THEN
                    RAISE EXCEPTION
                        'worker lifecycle audit event already exists'
                        USING ERRCODE = '23505';
                END IF;
            END IF;
            IF length(btrim(event_action)) < 3 OR length(event_action) > 120
               OR length(btrim(event_target_type)) < 1
               OR length(event_target_type) > 80
               OR length(btrim(event_target_id)) < 1
               OR length(event_target_id) > 100
               OR length(btrim(event_outcome)) < 1
               OR length(event_outcome) > 20
               OR length(event_request_id) > 100 THEN
                RAISE EXCEPTION 'audit event fields are invalid'
                    USING ERRCODE = '22023';
            END IF;

            INSERT INTO public.rbac_audit_events (
                id,
                actor_user_id,
                school_id,
                action,
                target_type,
                target_id,
                outcome,
                event_metadata,
                request_id,
                ip_address,
                created_at
            )
            VALUES (
                event_id,
                actor_id,
                event_school_id,
                event_action,
                event_target_type,
                event_target_id,
                event_outcome,
                COALESCE(event_metadata, '{}'::jsonb),
                event_request_id,
                event_ip_address,
                statement_timestamp()
            )
            RETURNING created_at INTO created_timestamp;
            RETURN created_timestamp;
        END;
        $$
        """,
        """
        CREATE OR REPLACE FUNCTION flexschools_create_role_assignment(
            assignment_id uuid,
            target_user_id uuid,
            target_role_id uuid,
            target_school_id uuid,
            actor_id uuid,
            reason text,
            allow_invited boolean
        )
        RETURNS uuid
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = pg_catalog, public
        AS $$
        DECLARE
            target_scope text;
            target_code text;
            target_status text;
            context_user_id uuid;
        BEGIN
            IF NOT (
                public.flexschools_schema_owner_session()
                OR public.flexschools_session_is_runtime_kind('api')
            ) THEN
                RAISE EXCEPTION 'database identity cannot create role assignments'
                    USING ERRCODE = '42501';
            END IF;
            IF public.flexschools_session_is_runtime_kind('api') THEN
                context_user_id :=
                    NULLIF(current_setting('flexschools.user_id', true), '')::uuid;
                IF context_user_id IS NULL OR context_user_id <> actor_id THEN
                    RAISE EXCEPTION
                        'role assignment actor does not match authenticated context'
                        USING ERRCODE = '42501';
                END IF;
            END IF;
            IF length(btrim(reason)) < 5 OR length(reason) > 1000 THEN
                RAISE EXCEPTION 'role assignment reason is invalid'
                    USING ERRCODE = '22023';
            END IF;

            SELECT scope, code
            INTO target_scope, target_code
            FROM public.rbac_roles
            WHERE id = target_role_id;
            IF NOT FOUND THEN
                RAISE EXCEPTION 'role was not found' USING ERRCODE = 'P0002';
            END IF;
            IF (target_scope = 'platform' AND target_school_id IS NOT NULL)
               OR (target_scope = 'school' AND target_school_id IS NULL) THEN
                RAISE EXCEPTION 'role scope and school are inconsistent'
                    USING ERRCODE = '23514';
            END IF;

            SELECT status INTO target_status
            FROM public.identity_users
            WHERE id = target_user_id;
            IF NOT FOUND
               OR NOT (
                   target_status = 'active'
                   OR (allow_invited AND target_status = 'invited')
               ) THEN
                RAISE EXCEPTION 'target user is not eligible for assignment'
                    USING ERRCODE = '23514';
            END IF;
            IF target_scope = 'school' AND NOT EXISTS (
                SELECT 1
                FROM public.identity_memberships AS membership
                JOIN public.identity_schools AS school
                  ON school.id = membership.school_id
                WHERE membership.user_id = target_user_id
                  AND membership.school_id = target_school_id
                  AND membership.status IN (
                      'active',
                      CASE WHEN allow_invited THEN 'invited' END
                  )
                  AND school.status <> 'suspended'
            ) THEN
                RAISE EXCEPTION 'target membership is not eligible for assignment'
                    USING ERRCODE = '23514';
            END IF;
            IF NOT public.flexschools_actor_can_assign_role(
                actor_id,
                target_role_id,
                target_school_id
            ) THEN
                RAISE EXCEPTION 'actor cannot assign the requested role'
                    USING ERRCODE = '42501';
            END IF;

            INSERT INTO public.rbac_role_assignments (
                id,
                created_at,
                updated_at,
                user_id,
                role_id,
                school_id,
                assigned_by_id,
                assignment_reason,
                revoked_at,
                revoked_by_id,
                revocation_reason
            )
            VALUES (
                assignment_id,
                statement_timestamp(),
                statement_timestamp(),
                target_user_id,
                target_role_id,
                target_school_id,
                actor_id,
                btrim(reason),
                NULL,
                NULL,
                ''
            );
            RETURN assignment_id;
        END;
        $$
        """,
        """
        CREATE OR REPLACE FUNCTION flexschools_revoke_role_assignment(
            assignment_id uuid,
            actor_id uuid,
            reason text,
            revoked_timestamp timestamptz
        )
        RETURNS boolean
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = pg_catalog, public
        AS $$
        DECLARE
            target_role_id uuid;
            target_role_code text;
            target_school_id uuid;
            context_user_id uuid;
            changed_rows integer;
        BEGIN
            IF NOT (
                public.flexschools_schema_owner_session()
                OR public.flexschools_session_is_runtime_kind('api')
            ) THEN
                RAISE EXCEPTION 'database identity cannot revoke role assignments'
                    USING ERRCODE = '42501';
            END IF;
            IF public.flexschools_session_is_runtime_kind('api') THEN
                context_user_id :=
                    NULLIF(current_setting('flexschools.user_id', true), '')::uuid;
                IF context_user_id IS NULL OR context_user_id <> actor_id THEN
                    RAISE EXCEPTION
                        'role revocation actor does not match authenticated context'
                        USING ERRCODE = '42501';
                END IF;
            END IF;
            IF length(btrim(reason)) < 5 OR length(reason) > 1000 THEN
                RAISE EXCEPTION 'role revocation reason is invalid'
                    USING ERRCODE = '22023';
            END IF;

            SELECT assignment.role_id, role.code, assignment.school_id
            INTO target_role_id, target_role_code, target_school_id
            FROM public.rbac_role_assignments AS assignment
            JOIN public.rbac_roles AS role ON role.id = assignment.role_id
            WHERE assignment.id = assignment_id
              AND assignment.revoked_at IS NULL
            FOR UPDATE OF assignment;
            IF NOT FOUND THEN
                RETURN false;
            END IF;
            IF NOT public.flexschools_actor_can_assign_role(
                actor_id,
                target_role_id,
                target_school_id
            ) THEN
                RAISE EXCEPTION 'actor cannot revoke the requested role'
                    USING ERRCODE = '42501';
            END IF;
            IF target_role_code = 'platform_super_admin' THEN
                PERFORM pg_advisory_xact_lock(
                    hashtextextended('flexschools.final_super_admin', 0)
                );
                IF (
                    SELECT count(*)
                    FROM public.rbac_role_assignments AS assignment
                    JOIN public.rbac_roles AS role
                      ON role.id = assignment.role_id
                    JOIN public.identity_users AS role_user
                      ON role_user.id = assignment.user_id
                    WHERE role.code = 'platform_super_admin'
                      AND assignment.revoked_at IS NULL
                      AND role_user.status = 'active'
                ) <= 1 THEN
                    RAISE EXCEPTION 'final active platform super administrator'
                        USING ERRCODE = '23514';
                END IF;
            END IF;

            UPDATE public.rbac_role_assignments
            SET revoked_at = revoked_timestamp,
                revoked_by_id = actor_id,
                revocation_reason = btrim(reason),
                updated_at = revoked_timestamp
            WHERE id = assignment_id
              AND revoked_at IS NULL;
            GET DIAGNOSTICS changed_rows = ROW_COUNT;
            RETURN changed_rows = 1;
        END;
        $$
        """,
        """
        CREATE OR REPLACE FUNCTION flexschools_revoke_invitation_reservation(
            invitation_id uuid,
            actor_id uuid,
            reason text,
            revoked_timestamp timestamptz
        )
        RETURNS boolean
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = pg_catalog, public
        AS $$
        DECLARE
            assignment_id uuid;
            invitation_school_id uuid;
            invitation_status text;
            invitation_expiry timestamptz;
            invitation_inviter_id uuid;
            authorizer_id uuid;
            context_user_id uuid;
            changed_rows integer;
        BEGIN
            IF NOT (
                public.flexschools_schema_owner_session()
                OR public.flexschools_session_is_runtime_kind('api')
                OR public.flexschools_session_is_runtime_kind('worker')
            ) THEN
                RAISE EXCEPTION 'database identity cannot revoke invitation reservations'
                    USING ERRCODE = '42501';
            END IF;
            IF length(btrim(reason)) < 5 OR length(reason) > 1000 THEN
                RAISE EXCEPTION 'role revocation reason is invalid'
                    USING ERRCODE = '22023';
            END IF;

            SELECT
                invitation.reservation_assignment_id,
                invitation.school_id,
                invitation.status,
                invitation.expires_at,
                invitation.invited_by_id
            INTO
                assignment_id,
                invitation_school_id,
                invitation_status,
                invitation_expiry,
                invitation_inviter_id
            FROM public.identity_invitations AS invitation
            WHERE invitation.id = invitation_id
            FOR UPDATE;
            IF NOT FOUND OR assignment_id IS NULL THEN
                RAISE EXCEPTION 'invitation reservation was not found'
                    USING ERRCODE = 'P0002';
            END IF;
            IF NOT EXISTS (
                SELECT 1
                FROM public.rbac_role_assignments AS assignment
                JOIN public.rbac_roles AS role ON role.id = assignment.role_id
                JOIN public.identity_users AS target ON target.id = assignment.user_id
                JOIN public.identity_invitations AS invitation
                  ON invitation.id = invitation_id
                WHERE assignment.id = assignment_id
                  AND assignment.school_id = invitation_school_id
                  AND role.scope = 'school'
                  AND role.code = invitation.requested_role_code
                  AND lower(target.email) = lower(invitation.email)
            ) THEN
                RAISE EXCEPTION 'invitation reservation is inconsistent'
                    USING ERRCODE = '23514';
            END IF;

            IF actor_id IS NULL THEN
                IF NOT (
                    invitation_status = 'expired'
                    OR (
                        invitation_status = 'pending'
                        AND invitation_expiry <= statement_timestamp()
                    )
                ) THEN
                    RAISE EXCEPTION
                        'only pending-expired or expired invitations permit a system revocation'
                        USING ERRCODE = '42501';
                END IF;
                authorizer_id := invitation_inviter_id;
            ELSE
                context_user_id :=
                    NULLIF(current_setting('flexschools.user_id', true), '')::uuid;
                IF (
                       public.flexschools_session_is_runtime_kind('worker')
                       AND NOT public.flexschools_session_is_runtime_kind('api')
                   )
                   OR (
                       public.flexschools_session_is_runtime_kind('api')
                       AND (context_user_id IS NULL OR context_user_id <> actor_id)
                   )
                   OR NOT EXISTS (
                       SELECT 1
                       FROM public.identity_users AS actor
                       JOIN public.rbac_role_assignments AS actor_assignment
                         ON actor_assignment.user_id = actor.id
                        AND actor_assignment.revoked_at IS NULL
                       JOIN public.rbac_roles AS actor_role
                         ON actor_role.id = actor_assignment.role_id
                       JOIN public.rbac_role_permissions AS role_permission
                         ON role_permission.role_id = actor_role.id
                       JOIN public.rbac_permissions AS permission
                         ON permission.id = role_permission.permission_id
                       WHERE actor.id = actor_id
                         AND actor.status = 'active'
                         AND permission.code IN (
                             'platform.users.manage',
                             'school.memberships.manage'
                         )
                         AND (
                             (
                                 actor_role.scope = 'platform'
                                 AND actor_assignment.school_id IS NULL
                             )
                             OR (
                                 actor_assignment.school_id = invitation_school_id
                                 AND EXISTS (
                                     SELECT 1
                                     FROM public.identity_memberships AS membership
                                     JOIN public.identity_schools AS school
                                       ON school.id = membership.school_id
                                     WHERE membership.user_id = actor_id
                                       AND membership.school_id = invitation_school_id
                                       AND membership.status = 'active'
                                       AND school.status = 'active'
                                 )
                             )
                         )
                         AND NOT EXISTS (
                             SELECT 1
                             FROM public.identity_invitations AS reservation
                             WHERE reservation.reservation_assignment_id =
                                   actor_assignment.id
                               AND reservation.status <> 'accepted'
                         )
                   ) THEN
                    RAISE EXCEPTION 'actor cannot revoke this invitation reservation'
                        USING ERRCODE = '42501';
                END IF;
                authorizer_id := actor_id;
            END IF;

            UPDATE public.rbac_role_assignments
            SET revoked_at = revoked_timestamp,
                revoked_by_id = authorizer_id,
                revocation_reason = btrim(reason),
                updated_at = revoked_timestamp
            WHERE id = assignment_id
              AND revoked_at IS NULL;
            GET DIAGNOSTICS changed_rows = ROW_COUNT;
            RETURN changed_rows = 1;
        END;
        $$
        """,
        """
        CREATE OR REPLACE FUNCTION flexschools_final_admin_user_guard()
        RETURNS trigger
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = pg_catalog, public
        AS $$
        BEGIN
            IF OLD.status = 'active'
               AND (TG_OP = 'DELETE' OR NEW.status <> 'active')
               AND EXISTS (
                   SELECT 1
                   FROM public.rbac_role_assignments AS assignment
                   JOIN public.rbac_roles AS role ON role.id = assignment.role_id
                   WHERE assignment.user_id = OLD.id
                     AND assignment.revoked_at IS NULL
                     AND role.code = 'platform_super_admin'
               ) THEN
                PERFORM pg_advisory_xact_lock(
                    hashtextextended('flexschools.final_super_admin', 0)
                );
                IF (
                    SELECT count(*)
                    FROM public.rbac_role_assignments AS assignment
                    JOIN public.rbac_roles AS role ON role.id = assignment.role_id
                    JOIN public.identity_users AS role_user
                      ON role_user.id = assignment.user_id
                    WHERE role.code = 'platform_super_admin'
                      AND assignment.revoked_at IS NULL
                      AND role_user.status = 'active'
                      AND role_user.id <> OLD.id
                ) = 0 THEN
                    RAISE EXCEPTION
                        'final active platform super administrator cannot be suspended or deleted'
                        USING ERRCODE = '23514';
                END IF;
            END IF;
            IF TG_OP = 'DELETE' THEN
                RETURN OLD;
            END IF;
            RETURN NEW;
        END;
        $$
        """,
        """
        DROP POLICY IF EXISTS rbac_role_assignments_tenant_policy
        ON rbac_role_assignments
        """,
        """
        CREATE POLICY rbac_role_assignments_select_policy
        ON rbac_role_assignments
        FOR SELECT
        USING (
            current_setting('flexschools.platform_access', true) = 'on'
            OR user_id = NULLIF(
                current_setting('flexschools.user_id', true), ''
            )::uuid
            OR school_id = NULLIF(
                current_setting('flexschools.school_id', true), ''
            )::uuid
        )
        """,
        """
        CREATE POLICY rbac_role_assignments_insert_policy
        ON rbac_role_assignments
        FOR INSERT
        WITH CHECK (
            current_setting('flexschools.platform_access', true) = 'on'
            OR school_id = NULLIF(
                current_setting('flexschools.school_id', true), ''
            )::uuid
        )
        """,
        """
        CREATE POLICY rbac_role_assignments_update_policy
        ON rbac_role_assignments
        FOR UPDATE
        USING (
            current_setting('flexschools.platform_access', true) = 'on'
            OR school_id = NULLIF(
                current_setting('flexschools.school_id', true), ''
            )::uuid
        )
        WITH CHECK (
            current_setting('flexschools.platform_access', true) = 'on'
            OR school_id = NULLIF(
                current_setting('flexschools.school_id', true), ''
            )::uuid
        )
        """,
        """
        DROP POLICY IF EXISTS rbac_audit_events_tenant_policy
        ON rbac_audit_events
        """,
        """
        CREATE POLICY rbac_audit_events_select_policy
        ON rbac_audit_events
        FOR SELECT
        USING (
            current_setting('flexschools.platform_access', true) = 'on'
            OR actor_user_id = NULLIF(
                current_setting('flexschools.user_id', true), ''
            )::uuid
            OR school_id = NULLIF(
                current_setting('flexschools.school_id', true), ''
            )::uuid
        )
        """,
        """
        CREATE POLICY rbac_audit_events_insert_policy
        ON rbac_audit_events
        FOR INSERT
        WITH CHECK (
            current_setting('flexschools.platform_access', true) = 'on'
            OR actor_user_id = NULLIF(
                current_setting('flexschools.user_id', true), ''
            )::uuid
            OR school_id = NULLIF(
                current_setting('flexschools.school_id', true), ''
            )::uuid
        )
        """,
        """
        DROP TRIGGER IF EXISTS trg_runtime_guard_permissions
        ON rbac_permissions;
        CREATE TRIGGER trg_runtime_guard_permissions
        BEFORE INSERT OR UPDATE OR DELETE ON rbac_permissions
        FOR EACH ROW EXECUTE FUNCTION flexschools_reject_runtime_direct_mutation()
        """,
        """
        DROP TRIGGER IF EXISTS trg_runtime_guard_roles
        ON rbac_roles;
        CREATE TRIGGER trg_runtime_guard_roles
        BEFORE INSERT OR UPDATE OR DELETE ON rbac_roles
        FOR EACH ROW EXECUTE FUNCTION flexschools_reject_runtime_direct_mutation()
        """,
        """
        DROP TRIGGER IF EXISTS trg_runtime_guard_role_permissions
        ON rbac_role_permissions;
        CREATE TRIGGER trg_runtime_guard_role_permissions
        BEFORE INSERT OR UPDATE OR DELETE ON rbac_role_permissions
        FOR EACH ROW EXECUTE FUNCTION flexschools_reject_runtime_direct_mutation()
        """,
        """
        DROP TRIGGER IF EXISTS trg_runtime_guard_role_assignments
        ON rbac_role_assignments;
        CREATE TRIGGER trg_runtime_guard_role_assignments
        BEFORE INSERT OR UPDATE OR DELETE ON rbac_role_assignments
        FOR EACH ROW EXECUTE FUNCTION flexschools_reject_runtime_direct_mutation()
        """,
        """
        DROP TRIGGER IF EXISTS trg_runtime_guard_audit_events
        ON rbac_audit_events;
        CREATE TRIGGER trg_runtime_guard_audit_events
        BEFORE INSERT OR UPDATE OR DELETE ON rbac_audit_events
        FOR EACH ROW EXECUTE FUNCTION flexschools_reject_runtime_direct_mutation()
        """,
        """
        DROP TRIGGER IF EXISTS trg_final_admin_user_guard ON identity_users;
        CREATE TRIGGER trg_final_admin_user_guard
        BEFORE UPDATE OR DELETE ON identity_users
        FOR EACH ROW EXECUTE FUNCTION flexschools_final_admin_user_guard()
        """,
        """
        REVOKE ALL ON FUNCTION flexschools_schema_owner_session() FROM PUBLIC
        """,
        """
        REVOKE ALL ON FUNCTION
            flexschools_session_is_runtime_kind(text)
        FROM PUBLIC
        """,
        """
        REVOKE ALL ON FUNCTION
            flexschools_reject_runtime_direct_mutation()
        FROM PUBLIC
        """,
        """
        REVOKE ALL ON FUNCTION
            flexschools_actor_can_assign_role(uuid, uuid, uuid)
        FROM PUBLIC
        """,
        """
        REVOKE ALL ON FUNCTION
            flexschools_insert_audit_event(
                uuid, uuid, uuid, text, text, text, text, jsonb, text, inet
            )
        FROM PUBLIC
        """,
        """
        REVOKE ALL ON FUNCTION
            flexschools_create_role_assignment(
                uuid, uuid, uuid, uuid, uuid, text, boolean
            )
        FROM PUBLIC
        """,
        """
        REVOKE ALL ON FUNCTION
            flexschools_revoke_role_assignment(uuid, uuid, text, timestamptz)
        FROM PUBLIC
        """,
        """
        REVOKE ALL ON FUNCTION
            flexschools_revoke_invitation_reservation(
                uuid, uuid, text, timestamptz
            )
        FROM PUBLIC
        """,
        """
        REVOKE ALL ON FUNCTION
            flexschools_final_admin_user_guard()
        FROM PUBLIC
        """,
    ]
    with connection.cursor() as cursor:
        for statement in statements:
            cursor.execute(statement)


def remove_runtime_write_boundary(apps: object, schema_editor: object) -> None:
    del apps
    connection = schema_editor.connection  # type: ignore[attr-defined]
    if connection.vendor != "postgresql":
        return

    statements = [
        "DROP TRIGGER IF EXISTS trg_final_admin_user_guard ON identity_users",
        "DROP TRIGGER IF EXISTS trg_runtime_guard_audit_events ON rbac_audit_events",
        ("DROP TRIGGER IF EXISTS trg_runtime_guard_role_assignments ON rbac_role_assignments"),
        ("DROP TRIGGER IF EXISTS trg_runtime_guard_role_permissions ON rbac_role_permissions"),
        "DROP TRIGGER IF EXISTS trg_runtime_guard_roles ON rbac_roles",
        "DROP TRIGGER IF EXISTS trg_runtime_guard_permissions ON rbac_permissions",
        (
            "DROP FUNCTION IF EXISTS "
            "flexschools_revoke_invitation_reservation(uuid, uuid, text, timestamptz)"
        ),
        (
            "DROP FUNCTION IF EXISTS "
            "flexschools_revoke_role_assignment(uuid, uuid, text, timestamptz)"
        ),
        (
            "DROP FUNCTION IF EXISTS flexschools_create_role_assignment("
            "uuid, uuid, uuid, uuid, uuid, text, boolean)"
        ),
        (
            "DROP FUNCTION IF EXISTS flexschools_insert_audit_event("
            "uuid, uuid, uuid, text, text, text, text, jsonb, text, inet)"
        ),
        "DROP FUNCTION IF EXISTS flexschools_final_admin_user_guard()",
        "DROP FUNCTION IF EXISTS flexschools_actor_can_assign_role(uuid, uuid, uuid)",
        "DROP FUNCTION IF EXISTS flexschools_reject_runtime_direct_mutation()",
        "DROP FUNCTION IF EXISTS flexschools_session_is_runtime_kind(text)",
        "DROP FUNCTION IF EXISTS flexschools_schema_owner_session()",
        ("DROP POLICY IF EXISTS rbac_role_assignments_select_policy ON rbac_role_assignments"),
        ("DROP POLICY IF EXISTS rbac_role_assignments_insert_policy ON rbac_role_assignments"),
        ("DROP POLICY IF EXISTS rbac_role_assignments_update_policy ON rbac_role_assignments"),
        (
            "CREATE POLICY rbac_role_assignments_tenant_policy "
            "ON rbac_role_assignments "
            "USING ("
            "current_setting('flexschools.platform_access', true) = 'on' "
            "OR user_id = NULLIF(current_setting('flexschools.user_id', true), '')::uuid "
            "OR school_id = NULLIF("
            "current_setting('flexschools.school_id', true), '')::uuid"
            ") WITH CHECK ("
            "current_setting('flexschools.platform_access', true) = 'on' "
            "OR user_id = NULLIF(current_setting('flexschools.user_id', true), '')::uuid "
            "OR school_id = NULLIF("
            "current_setting('flexschools.school_id', true), '')::uuid"
            ")"
        ),
        ("DROP POLICY IF EXISTS rbac_audit_events_select_policy ON rbac_audit_events"),
        ("DROP POLICY IF EXISTS rbac_audit_events_insert_policy ON rbac_audit_events"),
        (
            "CREATE POLICY rbac_audit_events_tenant_policy "
            "ON rbac_audit_events "
            "USING ("
            "current_setting('flexschools.platform_access', true) = 'on' "
            "OR actor_user_id = NULLIF("
            "current_setting('flexschools.user_id', true), '')::uuid "
            "OR school_id = NULLIF("
            "current_setting('flexschools.school_id', true), '')::uuid"
            ") WITH CHECK ("
            "current_setting('flexschools.platform_access', true) = 'on' "
            "OR actor_user_id = NULLIF("
            "current_setting('flexschools.user_id', true), '')::uuid "
            "OR school_id = NULLIF("
            "current_setting('flexschools.school_id', true), '')::uuid"
            ")"
        ),
        "DROP TABLE IF EXISTS rbac_database_runtime_roles",
    ]
    with connection.cursor() as cursor:
        for statement in statements:
            cursor.execute(statement)


class Migration(migrations.Migration):
    dependencies = [
        ("identity", "0005_schoolcontact_lifecycle"),
        ("rbac", "0002_postgres_security"),
    ]

    operations = [
        migrations.RunPython(
            install_runtime_write_boundary,
            reverse_code=remove_runtime_write_boundary,
        )
    ]
