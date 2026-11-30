-- 22_attendance_reasons.sql
-- Run once in the Supabase SQL editor. Safe to run again.
--
-- A short "Reason" the employee can write when they check in late or check out before the end of
-- office hours (7 PM). The backend keeps the text only in those two cases; on a normal day it is
-- thrown away, so these columns stay empty for a person who is on time.
--
--   check_in_reason   why the person checked in after the late time (10:45 AM)
--   check_out_reason  why the person checked out before the end of office hours (7 PM)
--
-- Both are optional and at most 300 characters (the backend refuses anything longer too).
-- Run this BEFORE the new backend is started: the backend writes these columns as soon as
-- someone fills the field in.

alter table public.attendance add column if not exists check_in_reason text null;
alter table public.attendance add column if not exists check_out_reason text null;

alter table public.attendance drop constraint if exists attendance_check_in_reason_length;
alter table public.attendance add constraint attendance_check_in_reason_length
    check (check_in_reason is null or char_length(check_in_reason) <= 300);

alter table public.attendance drop constraint if exists attendance_check_out_reason_length;
alter table public.attendance add constraint attendance_check_out_reason_length
    check (check_out_reason is null or char_length(check_out_reason) <= 300);

notify pgrst, 'reload schema';
