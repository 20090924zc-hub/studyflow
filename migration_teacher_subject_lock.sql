-- Teacher subject isolation and paper/question filtering
create or replace function public.current_teacher_subject()
returns text language sql security definer set search_path=public
as $$ select subject from public.teacher_profiles where id=auth.uid() and status='approved' limit 1; $$;

-- Teacher sees only papers matching their approved subject. Students retain the public library.
drop policy if exists "papers_read" on public.papers;
create policy "papers_read" on public.papers for select to authenticated
using (not public.is_teacher() or subject = public.current_teacher_subject());

-- Teacher sees and edits questions only in their approved subject; students can read the public question bank.
drop policy if exists "question_items_read" on public.question_items;
create policy "question_items_read" on public.question_items for select to authenticated
using (not public.is_teacher() or subject = public.current_teacher_subject());
drop policy if exists "question_items_teacher_write" on public.question_items;
create policy "question_items_teacher_write" on public.question_items for all to authenticated
using (public.is_teacher() and subject = public.current_teacher_subject())
with check (public.is_teacher() and subject = public.current_teacher_subject());

-- Teacher may assign tasks only in their approved subject.
drop policy if exists "teacher_tasks_teacher_write" on public.teacher_tasks;
create policy "teacher_tasks_teacher_write" on public.teacher_tasks for insert to authenticated
with check (teacher_id=auth.uid() and public.is_teacher() and subject=public.current_teacher_subject());
drop policy if exists "teacher_tasks_teacher_update" on public.teacher_tasks;
create policy "teacher_tasks_teacher_update" on public.teacher_tasks for update to authenticated
using (teacher_id=auth.uid() and public.is_teacher() and subject=public.current_teacher_subject())
with check (teacher_id=auth.uid() and public.is_teacher() and subject=public.current_teacher_subject());

-- Task questions must be from the same subject as the teacher's task.
drop policy if exists "task_questions_teacher_write" on public.task_questions;
create policy "task_questions_teacher_write" on public.task_questions for all to authenticated
using (exists(select 1 from public.teacher_tasks t join public.question_items q on q.id=question_id where t.id=task_id and t.teacher_id=auth.uid() and t.subject=public.current_teacher_subject() and q.subject=t.subject))
with check (exists(select 1 from public.teacher_tasks t join public.question_items q on q.id=question_id where t.id=task_id and t.teacher_id=auth.uid() and t.subject=public.current_teacher_subject() and q.subject=t.subject));

-- 读任务也限制在教师自己的学科；学生仍可读自己的任务
drop policy if exists "teacher_tasks_read" on public.teacher_tasks;
create policy "teacher_tasks_read" on public.teacher_tasks for select to authenticated
using (student_id=auth.uid() or (teacher_id=auth.uid() and subject=public.current_teacher_subject()));

drop policy if exists "task_questions_read" on public.task_questions;
create policy "task_questions_read" on public.task_questions for select to authenticated
using (exists(select 1 from public.teacher_tasks t where t.id=task_id and (t.student_id=auth.uid() or (t.teacher_id=auth.uid() and t.subject=public.current_teacher_subject()))));

drop policy if exists "task_submissions_read" on public.task_submissions;
create policy "task_submissions_read" on public.task_submissions for select to authenticated
using (student_id=auth.uid() or exists(select 1 from public.teacher_tasks t where t.id=task_id and t.teacher_id=auth.uid() and t.subject=public.current_teacher_subject()));

-- Approved teachers may read only assignments in their own teaching subject.
drop policy if exists "assignments_teacher_subject_read" on public.assignments;
create policy "assignments_teacher_subject_read" on public.assignments
for select to authenticated
using (public.is_teacher() and subject = public.current_teacher_subject());

-- Teachers can only create/update/delete papers of their approved subject.
drop policy if exists "papers_insert" on public.papers;
create policy "papers_insert" on public.papers for insert to authenticated
with check (auth.uid()=created_by and (not public.is_teacher() or subject=public.current_teacher_subject()));
drop policy if exists "papers_update" on public.papers;
create policy "papers_update" on public.papers for update to authenticated
using (not public.is_teacher() or subject=public.current_teacher_subject())
with check (not public.is_teacher() or subject=public.current_teacher_subject());
drop policy if exists "papers_delete" on public.papers;
create policy "papers_delete" on public.papers for delete to authenticated
using (not public.is_teacher() or subject=public.current_teacher_subject());
