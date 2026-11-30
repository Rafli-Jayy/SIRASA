-- DEV DATABASE ONLY. Invoked by the guarded provisioner, not pgAdmin normal DB.
DO $$ BEGIN IF current_database()<>'sirasa_dev_db' THEN RAISE EXCEPTION 'DEV only'; END IF; END $$;
CREATE TABLE sirasa.dev_virtual_clock (
 id smallint PRIMARY KEY CHECK(id=1), virtual_anchor timestamptz NOT NULL,
 real_anchor timestamptz NOT NULL, paused boolean NOT NULL, revision bigint NOT NULL DEFAULT 0,
 CHECK(isfinite(virtual_anchor) AND isfinite(real_anchor) AND revision>=0));
CREATE TABLE sirasa.dev_clock_history (
 revision bigint PRIMARY KEY, actor_user_id bigint NOT NULL REFERENCES sirasa.users(id),
 action text NOT NULL CHECK(action IN ('PAUSE','RESUME','ADVANCE','SET')),
 before_time timestamptz NOT NULL, after_time timestamptz NOT NULL,
 paused boolean NOT NULL, recorded_real_at timestamptz NOT NULL DEFAULT pg_catalog.clock_timestamp(),
 CHECK(after_time>=before_time));
CREATE FUNCTION sirasa.dev_clock_at(p_real timestamptz) RETURNS timestamptz LANGUAGE sql STABLE
 SET search_path=pg_catalog,sirasa AS $$ SELECT virtual_anchor+CASE WHEN paused THEN interval '0' ELSE greatest(interval '0',p_real-real_anchor) END FROM sirasa.dev_virtual_clock WHERE id=1 $$;
CREATE FUNCTION sirasa.dev_now() RETURNS timestamptz LANGUAGE sql VOLATILE SET search_path=pg_catalog,sirasa AS $$ SELECT sirasa.dev_clock_at(pg_catalog.clock_timestamp()) $$;
CREATE FUNCTION sirasa.dev_statement_now() RETURNS timestamptz LANGUAGE sql STABLE SET search_path=pg_catalog,sirasa AS $$ SELECT sirasa.dev_clock_at(pg_catalog.statement_timestamp()) $$;
CREATE FUNCTION sirasa.dev_transaction_now() RETURNS timestamptz LANGUAGE sql STABLE SET search_path=pg_catalog,sirasa AS $$ SELECT sirasa.dev_clock_at(pg_catalog.transaction_timestamp()) $$;
CREATE FUNCTION sirasa.dev_date() RETURNS date LANGUAGE sql STABLE SET search_path=pg_catalog,sirasa AS $$ SELECT (sirasa.dev_transaction_now() AT TIME ZONE 'Asia/Jakarta')::date $$;
CREATE FUNCTION sirasa.dev_clock_change(p_actor bigint,p_action text,p_seconds bigint,p_target timestamptz,p_revision bigint) RETURNS bigint
LANGUAGE plpgsql SET search_path=pg_catalog,sirasa AS $$
DECLARE r sirasa.dev_virtual_clock%ROWTYPE; real_now timestamptz; old_time timestamptz; new_time timestamptz; new_paused boolean; t record;
BEGIN
 IF current_database()<>'sirasa_dev_db' THEN RAISE EXCEPTION 'DEV only'; END IF;
 IF NOT EXISTS(SELECT 1 FROM sirasa.users WHERE id=p_actor AND role='ADMIN' AND is_active) THEN RAISE EXCEPTION 'Admin tidak aktif'; END IF;
 IF NOT pg_try_advisory_xact_lock(692006,25001) THEN RAISE EXCEPTION 'Pelayanan sedang berubah, coba lagi'; END IF;
 -- Do not cross a clock discontinuity with a running business transaction.
 FOR t IN SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='sirasa' AND c.relkind='r' AND c.relname NOT IN ('dev_virtual_clock','dev_clock_history') ORDER BY c.relname LOOP
  EXECUTE format('LOCK TABLE sirasa.%I IN SHARE ROW EXCLUSIVE MODE NOWAIT',t.relname);
 END LOOP;
 SELECT * INTO STRICT r FROM sirasa.dev_virtual_clock WHERE id=1 FOR UPDATE;
 IF r.revision<>p_revision THEN RAISE EXCEPTION 'Waktu berubah; segarkan'; END IF;
 real_now:=pg_catalog.clock_timestamp(); old_time:=r.virtual_anchor+CASE WHEN r.paused THEN interval '0' ELSE greatest(interval '0',real_now-r.real_anchor) END;
 new_time:=old_time; new_paused:=r.paused;
 CASE p_action WHEN 'PAUSE' THEN new_paused:=true;
 WHEN 'RESUME' THEN new_paused:=false;
 WHEN 'ADVANCE' THEN IF p_seconds IS NULL OR p_seconds<1 OR p_seconds>604800 THEN RAISE EXCEPTION 'Lompatan 1 detik sampai 7 hari'; END IF; new_time:=old_time+make_interval(secs=>p_seconds::double precision);
 WHEN 'SET' THEN IF p_target IS NULL OR NOT isfinite(p_target) OR p_target<old_time OR p_target>old_time+interval '7 days' THEN RAISE EXCEPTION 'Atur waktu maju maksimal 7 hari'; END IF; new_time:=p_target;
 ELSE RAISE EXCEPTION 'Aksi waktu tidak dikenal'; END CASE;
 -- Active countdown restarts after a discontinuity, not an immediate checkout.
 IF new_time>old_time THEN DELETE FROM sirasa.operational_checkout_countdowns; END IF;
 UPDATE sirasa.dev_virtual_clock SET virtual_anchor=new_time,real_anchor=real_now,paused=new_paused,revision=r.revision+1 WHERE id=1;
 INSERT INTO sirasa.dev_clock_history(revision,actor_user_id,action,before_time,after_time,paused) VALUES(r.revision+1,p_actor,p_action,old_time,new_time,new_paused);
 PERFORM pg_notify('sirasa_ui_v1','ADMIN'); RETURN r.revision+1;
END $$;
CREATE FUNCTION sirasa.dev_history_immutable() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog AS $$ BEGIN RAISE EXCEPTION 'Riwayat waktu DEV immutable'; END $$;
CREATE TRIGGER dev_history_immutable BEFORE UPDATE OR DELETE ON sirasa.dev_clock_history FOR EACH ROW EXECUTE FUNCTION sirasa.dev_history_immutable();
