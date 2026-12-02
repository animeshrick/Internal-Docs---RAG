-- 25_holiday_audit.sql
-- Run once in the Supabase SQL editor, BEFORE the holiday add / edit / remove goes live. Safe to run again.
--
-- The super admin can now add, edit and remove company holidays, and every one of those changes is written to
-- superadmin_audit_log. Two things in that table did not fit a holiday change:
--
--   1. A holiday belongs to the whole company, not to one employee, so target_id and target_emp_id must be allowed
--      to stay empty for these rows. Leave, attendance and government ID rows still always have a target.
--   2. The "action" list needs the three new actions. It already holds the four from 13_superadmin_audit.sql and
--      21_government_id.sql, so all seven are listed here.
--
-- Nothing is deleted or changed in the existing rows.

alter table public.superadmin_audit_log alter column target_id drop not null;
alter table public.superadmin_audit_log alter column target_emp_id drop not null;

alter table public.superadmin_audit_log drop constraint if exists superadmin_audit_log_action_check;
alter table public.superadmin_audit_log add constraint superadmin_audit_log_action_check
    check (action in ('leave_applied', 'attendance_set', 'government_id_viewed', 'government_id_cleared',
                      'holiday_added', 'holiday_edited', 'holiday_removed'));

notify pgrst, 'reload schema';
