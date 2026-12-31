-- Apply after the eight historical schema/migration files in scripts/build_schema.py order.
-- Existing records are retained. Run as the database owner in one transaction.
begin;
create table if not exists public.schema_versions(version text primary key, applied_at timestamptz not null default now());
alter table public.practice_daily add column if not exists chapter text not null default '全随机';
alter table public.practice_daily add column if not exists feedback jsonb not null default '{}';
alter table public.practice_daily add column if not exists version integer not null default 0;
alter table public.practice_daily add column if not exists request_id uuid;
alter table public.practice_daily drop constraint if exists practice_daily_user_id_subject_practice_date_key;
create unique index if not exists practice_request_unique on public.practice_daily(user_id,request_id);
alter table public.english_expressions add column if not exists push_date date;
alter table public.english_expressions add column if not exists slot integer;
create unique index if not exists daily_expression_slot on public.english_expressions(user_id,push_date,slot) where push_date is not null and slot is not null;
alter table public.words add column if not exists successes integer not null default 0;
alter table public.words add column if not exists lapses integer not null default 0;
alter table public.words add column if not exists interval_days numeric not null default 0;
alter table public.words add column if not exists last_reviewed_at timestamptz;
alter table public.words add column if not exists review_version integer not null default 0;
alter table public.essays add column if not exists prompt_id bigint references public.essay_prompts(id) on delete set null;
alter table public.essays add column if not exists prompt_text text not null default '';
alter table public.essays add column if not exists rubric jsonb;
alter table public.essays add column if not exists model_version text;
alter table public.assignments add column if not exists draft_answers text not null default '';
alter table public.assignments add column if not exists original_image text;
alter table public.assignments add column if not exists model_version text;
alter table public.assignments add column if not exists grade_version integer not null default 0;
alter table public.assignments add column if not exists request_id uuid;
create unique index if not exists assignment_request_unique on public.assignments(user_id,request_id);
alter table public.errors add column if not exists source_key text;
alter table public.errors add column if not exists source text not null default '';
alter table public.errors add column if not exists review_successes integer not null default 0;
alter table public.errors add column if not exists mastered boolean not null default false;
create unique index if not exists error_source_unique on public.errors(user_id,source_key) where source_key is not null;
alter table public.question_items add column if not exists difficulty integer check(difficulty between 1 and 5);
alter table public.question_items add column if not exists tags text[] not null default '{}';
alter table public.question_items add column if not exists fingerprint text;
alter table public.question_items add column if not exists review_status text not null default 'approved';
alter table public.question_items add column if not exists original_question_id bigint;
alter table public.question_items add column if not exists is_adapted boolean not null default false;
alter table public.question_items add column if not exists question_number text not null default '';
alter table public.question_items add column if not exists original_image text;
update public.question_items set difficulty=substring(chapter from '^([1-5])星$')::int where difficulty is null and chapter ~ '^[1-5]星$';
create index if not exists question_fingerprint_idx on public.question_items(fingerprint);
alter table public.papers add column if not exists file_url text;
alter table public.papers add column if not exists answer_url text;
alter table public.papers add column if not exists content_status text not null default 'catalog';
alter table public.papers add column if not exists deleted_at timestamptz;
alter table public.public_banks add column if not exists deleted_at timestamptz;
alter table public.task_submissions add column if not exists request_id uuid;
alter table public.task_submissions add column if not exists model_version text;
create unique index if not exists submission_request_unique on public.task_submissions(student_id,request_id);
create table if not exists public.practice_keys(practice_id bigint primary key references public.practice_daily(id) on delete cascade, questions jsonb not null);
create table if not exists public.question_keys(question_id bigint primary key references public.question_items(id) on delete cascade, answer text, analysis text);
create table if not exists public.error_events(user_id uuid not null references auth.users(id) on delete cascade,event_key text not null,created_at timestamptz not null default now(), primary key(user_id,event_key));
create table if not exists public.content_audit(id bigint generated by default as identity primary key,actor_id uuid, table_name text not null,record_id text,operation text not null,old_data jsonb,new_data jsonb,created_at timestamptz not null default now());
create table if not exists public.publication_queue(id bigint generated by default as identity primary key,user_id uuid not null references auth.users(id) on delete cascade,event_key text not null,payload jsonb not null,status text not null default 'pending',error text,created_at timestamptz not null default now(),unique(user_id,event_key));
create table if not exists public.ai_jobs(id uuid primary key default gen_random_uuid(),user_id uuid not null references auth.users(id) on delete cascade,endpoint text not null,payload jsonb not null,request_id uuid not null,status text not null default 'queued',result jsonb,http_status integer,error text,attempts integer not null default 0,lease_until timestamptz,created_at timestamptz not null default now(),updated_at timestamptz not null default now(),unique(user_id,request_id));
create index if not exists jobs_user_date on public.ai_jobs(user_id,created_at desc);
create table if not exists public.api_limits(bucket text primary key,started_at timestamptz not null default now(),used integer not null default 0);
-- All private tables are accessible only to the service role. Authenticated jobs are exposed through the backend.
do $$ declare n text; begin foreach n in array array['practice_keys','question_keys','error_events','content_audit','publication_queue','ai_jobs','api_limits'] loop
 execute format('alter table public.%I enable row level security',n);
 execute format('revoke all on public.%I from anon, authenticated',n);
 execute format('grant all on public.%I to service_role',n);
end loop; end $$;

-- Separate answer keys before restricting client table columns.
insert into public.question_keys(question_id,answer,analysis) select id,answer,analysis from public.question_items on conflict(question_id) do update set answer=excluded.answer,analysis=excluded.analysis;
create or replace function public.sync_question_key() returns trigger language plpgsql security definer set search_path=public as $$ begin
 insert into public.question_keys(question_id,answer,analysis) values(new.id,new.answer,new.analysis) on conflict(question_id) do update set answer=excluded.answer,analysis=excluded.analysis; return new; end $$;
drop trigger if exists sync_question_key on public.question_items;
create trigger sync_question_key after insert or update of answer,analysis on public.question_items for each row execute function public.sync_question_key();
insert into public.practice_keys(practice_id,questions) select id,questions from public.practice_daily on conflict do nothing;
-- Existing answered items keep feedback, unanswered items keep no solution in the browser.
update public.practice_daily p set questions=coalesce((select jsonb_agg(case when p.answers ? (q.ordinality-1)::text then q.value else q.value-'answer'-'explanation'-'accepted_answers' end order by q.ordinality) from jsonb_array_elements(p.questions) with ordinality q),'[]'::jsonb);

create or replace function public.is_teacher() returns boolean language sql stable security definer set search_path=public as $$ select exists(select 1 from public.profiles p join public.teacher_profiles t on t.id=p.id where p.id=auth.uid() and p.role='teacher' and t.status='approved'); $$;
-- The role column is server-controlled, ordinary profile settings remain writable.
revoke insert,update,delete on public.profiles from authenticated;
grant update(username,settings) on public.profiles to authenticated;
create or replace function public.protect_profile_role() returns trigger language plpgsql set search_path=public as $$ begin
 if coalesce(auth.role(),'')='authenticated' and new.role is distinct from old.role then raise exception 'role is server controlled'; end if; return new; end $$;
drop trigger if exists protect_profile_role on public.profiles;
create trigger protect_profile_role before update on public.profiles for each row execute function public.protect_profile_role();
revoke insert,update,delete on public.teacher_profiles from authenticated;
drop policy if exists teacher_profiles_insert_self on public.teacher_profiles;
drop policy if exists teacher_profiles_update_self on public.teacher_profiles;
grant insert(id,name,subject,status) on public.teacher_profiles to authenticated;
drop policy if exists teacher_profiles_apply on public.teacher_profiles;
create policy teacher_profiles_apply on public.teacher_profiles for insert to authenticated with check(id=auth.uid() and status='pending' and subject in ('语文','数学','英语','物理','化学','生物') and approved_at is null and approved_by is null);
drop policy if exists student_profiles_write_teacher on public.student_profiles;
revoke insert,update,delete on public.student_profiles from authenticated;
drop policy if exists student_profiles_insert_self on public.student_profiles;
grant update(name) on public.student_profiles to authenticated;
-- Students cannot write model results, private exercise keys or grading status.
revoke insert,update,delete on public.task_submissions from authenticated;
revoke insert,update,delete on public.practice_daily from authenticated;
revoke insert,update,delete on public.assignments from authenticated;
grant update(draft_answers) on public.assignments to authenticated;
revoke select on public.question_items from authenticated;
grant select(id,paper_id,subject,grade,chapter,question_type,stem,options,source_type,source_name,source_detail,created_by,created_at,difficulty,tags,review_status,is_adapted,question_number,original_image) on public.question_items to authenticated;
-- Public collection stays collaborative. Changes are audited and deletion is soft.
revoke delete on public.papers,public.public_banks from authenticated;
drop policy if exists banks_update on public.public_banks;
create policy banks_update on public.public_banks for update to authenticated using(deleted_at is null) with check(auth.uid() is not null);
drop policy if exists papers_update on public.papers;
create policy papers_update on public.papers for update to authenticated using(deleted_at is null and (not public.is_teacher() or subject=public.current_teacher_subject())) with check(not public.is_teacher() or subject=public.current_teacher_subject());
create or replace function public.audit_content() returns trigger language plpgsql security definer set search_path=public as $$ begin
 insert into public.content_audit(actor_id,table_name,record_id,operation,old_data,new_data) values(auth.uid(),tg_table_name,coalesce(new.id,old.id)::text,tg_op,case when tg_op<>'INSERT' then to_jsonb(old) end,case when tg_op<>'DELETE' then to_jsonb(new) end); return coalesce(new,old); end $$;
do $$ declare n text; begin foreach n in array array['papers','public_banks','question_items'] loop execute format('drop trigger if exists audit_content on public.%I',n);execute format('create trigger audit_content after insert or update or delete on public.%I for each row execute function public.audit_content()',n);end loop; end $$;

-- Atomic practice creation and per-answer save prevent history replacement and concurrent overwrites.
create or replace function public.create_practice(p_user uuid,p_subject text,p_chapter text,p_questions jsonb,p_request uuid) returns jsonb language plpgsql security definer set search_path=public as $$ declare r public.practice_daily; safe jsonb; begin
 select * into r from public.practice_daily where user_id=p_user and request_id=p_request;
 if found then return to_jsonb(r); end if;
 select jsonb_agg(value-'answer'-'explanation'-'accepted_answers' order by ordinality) into safe from jsonb_array_elements(p_questions) with ordinality;
 insert into public.practice_daily(user_id,subject,chapter,practice_date,questions,request_id) values(p_user,p_subject,p_chapter,(now() at time zone 'Asia/Shanghai')::date,safe,p_request) returning * into r;
 insert into public.practice_keys values(r.id,p_questions); return to_jsonb(r); end $$;
create or replace function public.save_practice_answer(p_user uuid,p_id bigint,p_index integer,p_answer text) returns jsonb language plpgsql security definer set search_path=public as $$ declare r public.practice_daily;q jsonb;key text:=p_index::text;ok boolean; begin
 select * into r from public.practice_daily where id=p_id and user_id=p_user for update;
 if not found then raise exception 'practice not found';end if;
 select questions->p_index into q from public.practice_keys where practice_id=p_id;
 if q is null or p_index<0 then raise exception 'question not found';end if;
 if r.answers ? key then return to_jsonb(r);end if;
 ok=lower(regexp_replace(p_answer,'[[:space:]，。；：、！？]','','g')) = any(string_to_array(lower(regexp_replace(q->>'answer','[[:space:]，。；：、！？]','','g')),'/'));
 update public.practice_daily set answers=answers||jsonb_build_object(key,p_answer),questions=jsonb_set(questions,array[key],q),feedback=feedback||jsonb_build_object(key,jsonb_build_object('correct',coalesce(ok,false))),version=version+1,
 completed_at=case when (select count(*) from jsonb_object_keys(r.answers||jsonb_build_object(key,p_answer)))=jsonb_array_length(r.questions) then coalesce(r.completed_at,now()) else null end where id=r.id returning * into r;return to_jsonb(r);end $$;
create or replace function public.record_learning_error(p_user uuid,p_event text,p_source_key text,p_subject text,p_title text,p_content text,p_analysis text,p_tags text[],p_source text) returns jsonb language plpgsql security definer set search_path=public as $$ declare r public.errors;begin
 insert into public.error_events(user_id,event_key) values(p_user,p_event) on conflict do nothing;
 if not found then select * into r from public.errors where user_id=p_user and source_key=p_source_key;return to_jsonb(r);end if;
 insert into public.errors(user_id,source_key,subject,title,content,analysis,tags,source,next_review) values(p_user,p_source_key,p_subject,p_title,p_content,p_analysis,p_tags,p_source,(now() at time zone 'Asia/Shanghai')::date+1)
 on conflict(user_id,source_key) where source_key is not null do update set wrong_count=errors.wrong_count+1,analysis=excluded.analysis,mastered=false,next_review=excluded.next_review returning * into r;return to_jsonb(r);end $$;
create or replace function public.assign_questions(p_student uuid,p_title text,p_instruction text,p_ids bigint[]) returns jsonb language plpgsql security definer set search_path=public as $$ declare t public.teacher_tasks;s text;begin
 s=public.current_teacher_subject();if not public.is_teacher() or s is null then raise exception 'approved teacher required';end if;
 if cardinality(p_ids)=0 or not exists(select 1 from public.student_profiles where id=p_student) or exists(select 1 from unnest(p_ids) i where not exists(select 1 from public.question_items q where q.id=i and q.subject=s)) then raise exception 'invalid student or questions';end if;
 insert into public.teacher_tasks(teacher_id,student_id,subject,title,instruction) values(auth.uid(),p_student,s,p_title,p_instruction) returning * into t;
 insert into public.task_questions(task_id,question_id,question_order) select t.id,q,ord from unnest(p_ids) with ordinality as v(q,ord);return to_jsonb(t);end $$;
revoke all on function public.assign_questions(uuid,text,text,bigint[]) from public,anon;
grant execute on function public.assign_questions(uuid,text,text,bigint[]) to authenticated;
create or replace function public.consume_api_limit(p_bucket text,p_max integer,p_seconds integer) returns boolean language plpgsql security definer set search_path=public as $$ declare r public.api_limits;begin
 insert into public.api_limits(bucket,used) values(p_bucket,0) on conflict do nothing;
 select * into r from public.api_limits where bucket=p_bucket for update;
 if r.started_at<now()-make_interval(secs=>p_seconds) then update public.api_limits set started_at=now(),used=1 where bucket=p_bucket;return true;end if;
 if r.used>=p_max then return false;end if;update public.api_limits set used=used+1 where bucket=p_bucket;return true;end $$;
create or replace function public.claim_job(p_id uuid) returns jsonb language plpgsql security definer set search_path=public as $$ declare r public.ai_jobs;begin
 select * into r from public.ai_jobs where id=p_id and (status='queued' or (status='running' and lease_until<now())) for update skip locked;
 if not found then return null;end if;
 update public.ai_jobs set status='running',attempts=attempts+1,lease_until=now()+interval '10 minutes',updated_at=now() where id=p_id returning * into r;return to_jsonb(r);end $$;
create or replace function public.save_task_grade(p_user uuid,p_task bigint,p_answers text,p_result jsonb,p_request uuid,p_model text) returns jsonb language plpgsql security definer set search_path=public as $$ declare t public.teacher_tasks;r public.task_submissions;begin
 select * into t from public.teacher_tasks where id=p_task and student_id=p_user for update;if not found then raise exception 'task not assigned to this student';end if;
 select * into r from public.task_submissions where student_id=p_user and request_id=p_request;if found then return to_jsonb(r);end if;
 insert into public.task_submissions(task_id,student_id,answers,ai_result,score,status,graded_at,request_id,model_version) values(p_task,p_user,jsonb_build_object('text',p_answers),p_result,(p_result->>'score')::numeric,'graded',now(),p_request,p_model) returning * into r;
 update public.teacher_tasks set status='graded' where id=p_task;return to_jsonb(r);end $$;
-- Functions with explicit user arguments are callable exclusively by the trusted backend.
do $$ declare f record;begin for f in select p.oid::regprocedure sig from pg_proc p join pg_namespace n on n.oid=p.pronamespace where n.nspname='public' and p.proname in ('create_practice','save_practice_answer','record_learning_error','consume_api_limit','claim_job','save_task_grade') loop execute format('revoke all on function %s from public,anon,authenticated',f.sig);execute format('grant execute on function %s to service_role',f.sig);end loop;end $$;
alter table public.tasks alter column task_date set default ((now() at time zone 'Asia/Shanghai')::date);
grant usage,select on all sequences in schema public to service_role;

notify pgrst,'reload schema';

create table if not exists public.learning_archives(id bigint generated by default as identity primary key,user_id uuid not null references auth.users(id) on delete cascade,kind text not null,original_id text not null,data jsonb not null,created_at timestamptz not null default now(),unique(user_id,kind,original_id));
alter table public.learning_archives enable row level security;
grant select on public.learning_archives to authenticated;
grant all on public.learning_archives to service_role;
drop policy if exists archives_self on public.learning_archives;
create policy archives_self on public.learning_archives for select to authenticated using(user_id=auth.uid());
create or replace function public.review_word(p_user uuid,p_id bigint,p_rating text,p_version integer) returns jsonb language plpgsql security definer set search_path=public as $$ declare r public.words;days numeric;success integer;keep numeric;begin
 select * into r from public.words where user_id=p_user and id=p_id for update;if not found then raise exception 'word not found';end if;
 if r.review_version<>p_version then return to_jsonb(r);end if;
 if p_rating not in ('again','hard','good') then raise exception 'invalid rating';end if;
 success=case when p_rating='again' then 0 when p_rating='good' then r.successes+1 else r.successes end;
 days=case when p_rating='again' then 10.0/1440 when p_rating='hard' then greatest(0.5,least(3,r.interval_days*0.6)) when success=1 then 1 when success=2 then 3 when success=3 then 7 else least(180,greatest(14,r.interval_days*2)) end;
 select case when coalesce(settings->>'keep_rate','90') ~ '^[0-9]+$' then greatest(80,least(98,(settings->>'keep_rate')::numeric)) else 90 end into keep from public.profiles where id=p_user;
 if p_rating='good' then days=round(days*case when keep>=95 then 0.8 when keep<=85 then 1.2 else 1 end,2);end if;
 update public.words set reviews=reviews+1,successes=success,lapses=lapses+case when p_rating='again' then 1 else 0 end,interval_days=days,last_reviewed_at=now(),review_version=review_version+1,introduced_on=coalesce(introduced_on,(now() at time zone 'Asia/Shanghai')::date),state=case when success>=4 then 'mastered' else 'learning' end,due=now()+days*interval '1 day' where id=r.id returning * into r;return to_jsonb(r);end $$;
revoke all on function public.review_word(uuid,bigint,text,integer) from public,anon,authenticated;
grant execute on function public.review_word(uuid,bigint,text,integer) to service_role;
-- Rerunning the complete migration remains safe.
create or replace function public.approve_teacher(p_id uuid) returns jsonb language plpgsql security definer set search_path=public as $$ declare t public.teacher_profiles;begin
 select * into t from public.teacher_profiles where id=p_id for update;if not found then raise exception 'teacher application not found';end if;
 update public.teacher_profiles set status='approved',approved_at=now() where id=p_id returning * into t;
 update public.profiles set role='teacher' where id=p_id;return to_jsonb(t);end $$;
revoke all on function public.approve_teacher(uuid) from public,anon,authenticated;
grant execute on function public.approve_teacher(uuid) to service_role;
-- Only approved, reviewed bank questions may be used or seen by students.
drop policy if exists question_items_read on public.question_items;
create policy question_items_read on public.question_items for select to authenticated using((not public.is_teacher() and review_status='approved') or (public.is_teacher() and subject=public.current_teacher_subject()));
-- Table-wide teacher grants must not reintroduce SELECT on answer columns.
revoke all on public.question_items from authenticated;
grant select(id,paper_id,subject,grade,chapter,question_type,stem,options,source_type,source_name,source_detail,created_by,created_at,difficulty,tags,review_status,is_adapted,question_number,original_image) on public.question_items to authenticated;
grant insert,update,delete on public.question_items to authenticated;
-- Atomic registration eliminates orphaned auth accounts if profile creation fails.
create or replace function public.handle_new_user() returns trigger language plpgsql security definer set search_path=public as $$ declare account text;name text;role_name text;subject_name text;begin
 account=coalesce(nullif(new.raw_user_meta_data->>'account',''),split_part(coalesce(new.email,''),'@',1));
 name=coalesce(nullif(new.raw_user_meta_data->>'username',''),'同学');role_name=new.raw_user_meta_data->>'app_role';subject_name=new.raw_user_meta_data->>'subject';
 insert into public.profiles(id,username,role) values(new.id,name,'student') on conflict(id) do nothing;
 if role_name='teacher' then
 if subject_name not in ('语文','数学','英语','物理','化学','生物') or subject_name is null then raise exception 'invalid teacher subject';end if;
 insert into public.teacher_profiles(id,name,subject,status) values(new.id,name,subject_name,'pending') on conflict(id) do nothing;
 elsif role_name='student' then
 insert into public.student_profiles(id,student_id,name) values(new.id,account,name) on conflict(id) do nothing;
 end if;return new;end $$;
-- Keep cancelled jobs from being overwritten by late worker results.
create index if not exists job_status_date on public.ai_jobs(status,created_at);
-- Avoid accidental exposure of legacy answer text in alternate fields.
update public.practice_daily set questions=coalesce((select jsonb_agg(value-'analysis' order by ordinality) from jsonb_array_elements(questions) with ordinality),'[]'::jsonb);
-- Restore each record and its provenance together, without touching server-owned grades.
create or replace function public.restore_backup_record(p_user uuid,p_kind text,p_original text,p_data jsonb) returns boolean language plpgsql security definer set search_path=public as $$ declare allowed text[];payload jsonb;cols text;vals text;existing boolean;begin
 if p_kind not in ('tasks','words','essays','errors','english_expressions','assignments','practice_daily','teacher_tasks','task_submissions') or jsonb_typeof(p_data)<>'object' or p_original !~ '^[0-9]+$' then raise exception 'invalid backup record';end if;
 perform pg_advisory_xact_lock(hashtextextended(p_user::text||p_kind||p_original,0));
 if exists(select 1 from public.learning_archives where user_id=p_user and kind=p_kind and original_id=p_original) then return false;end if;
 allowed=case p_kind when 'tasks' then array['title','subject','duration','done','task_date'] when 'words' then array['en','zh','phonetic','state','reviews','due','introduced_on','successes','lapses','interval_days','last_reviewed_at'] when 'essays' then array['title','exam','content','result','score','prompt_text','rubric','model_version'] when 'errors' then array['subject','title','content','analysis','tags','wrong_count','next_review','source','review_successes','mastered'] when 'english_expressions' then array['kind','english','chinese','note','source'] else null end;
 if allowed is not null then
 execute format('select exists(select 1 from public.%I where user_id=$1 and id::text=$2)',p_kind) into existing using p_user,p_original;
 if not existing then
 select coalesce(jsonb_object_agg(key,value),'{}'::jsonb) into payload from jsonb_each(p_data) where key=any(allowed);
 payload=payload||jsonb_build_object('user_id',p_user);
 if p_kind='errors' then payload=payload||jsonb_build_object('source_key','backup:'||gen_random_uuid()::text);end if;
 select string_agg(format('%I',key),','),string_agg(format('(jsonb_populate_record(null::public.%I,$1)).%I',p_kind,key),',') into cols,vals from jsonb_object_keys(payload) key;
 execute format('insert into public.%I(%s) select %s',p_kind,cols,vals) using payload;
 end if;end if;
 insert into public.learning_archives(user_id,kind,original_id,data) values(p_user,p_kind,p_original,p_data);return true;end $$;
revoke all on function public.restore_backup_record(uuid,text,text,jsonb) from public,anon,authenticated;
grant execute on function public.restore_backup_record(uuid,text,text,jsonb) to service_role;
-- More legacy databases may use a custom name for the old daily-only uniqueness rule.
do $$ declare c record;begin for c in select conname from pg_constraint where conrelid='public.practice_daily'::regclass and contype='u' and pg_get_constraintdef(oid) like '%user_id, subject, practice_date%' loop execute format('alter table public.practice_daily drop constraint %I',c.conname);end loop;end $$;
create table if not exists public.word_review_events(id bigint generated by default as identity primary key,user_id uuid not null references auth.users(id) on delete cascade,word_id bigint references public.words(id) on delete set null,rating text not null,reviewed_at timestamptz not null default now());
alter table public.word_review_events enable row level security;
grant select on public.word_review_events to authenticated;
grant all on public.word_review_events to service_role;
drop policy if exists word_review_events_self on public.word_review_events;
create policy word_review_events_self on public.word_review_events for select to authenticated using(user_id=auth.uid());
create or replace function public.log_word_review() returns trigger language plpgsql security definer set search_path=public as $$begin
 if new.review_version>old.review_version then insert into public.word_review_events(user_id,word_id,rating) values(new.user_id,new.id,case when new.lapses>old.lapses then 'again' when new.successes>old.successes then 'good' else 'hard' end);end if;return new;end $$;
drop trigger if exists log_word_review on public.words;
create trigger log_word_review after update on public.words for each row execute function public.log_word_review();
update public.words set introduced_on=coalesce(introduced_on,(created_at at time zone 'Asia/Shanghai')::date) where state<>'new' and introduced_on is null;
-- Keep teacher source photographs private. Only reviewed question-only images are public.
alter table public.question_items add column if not exists question_image text;
revoke select on public.question_items from authenticated;
grant select(id,paper_id,subject,grade,chapter,question_type,stem,options,source_type,source_name,source_detail,created_by,created_at,difficulty,tags,review_status,is_adapted,question_number,question_image) on public.question_items to authenticated;
grant all on public.word_review_events to service_role;
grant usage,select on all sequences in schema public to service_role;
notify pgrst,'reload schema';

insert into public.schema_versions(version) values('2026.12.31.2') on conflict do nothing;
commit;
