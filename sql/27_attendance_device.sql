-- 27_attendance_device.sql
-- Run once in the Supabase SQL editor. Safe to run again.
--
-- Which kind of device a check-in and a check-out were made from. The backend reads the browser's
-- User-Agent header (and the Sec-CH-UA client hints, when the browser sends them) and saves what it
-- found as ONE JSON object per event:
--
--   check_in_device   the device of the check-in
--   check_out_device  the device of the check-out
--
-- Example of what the backend writes today (version 1):
--   {"v": 1, "type": "android", "os": "Android", "browser": "Chrome", "browser_version": "131",
--    "is_mobile": true, "hints": {"mobile": "?1", "platform": "\"Android\""}, "user_agent": "Mozilla/5.0 (Linux; Android 10; K) ..."}
--
--   type  is "android", "ios", "web" (everything else: Windows, macOS, Linux, ChromeOS) or "unknown" (no User-Agent).
--
-- The columns are jsonb on purpose, so the content can change later WITHOUT another SQL change:
--   - a new field is just a new key in the object; rows written earlier simply do not have it
--   - the raw User-Agent is kept, so an old row can be read again with a better parser later
--   - "v" is the version of the shape, so a reader can tell an old row from a new one
-- The only rule here is "it is a JSON object (or empty)", nothing about which keys it holds.
--
-- Old rows stay NULL. A day made by a correction has no device (nobody checked in from a device).
-- Nothing in the app edits these columns; they can only be changed here in SQL.
-- Run this BEFORE the new backend is started: the backend writes these columns on every check-in.

alter table public.attendance add column if not exists check_in_device jsonb null;
alter table public.attendance add column if not exists check_out_device jsonb null;

alter table public.attendance drop constraint if exists attendance_check_in_device_is_object;
alter table public.attendance add constraint attendance_check_in_device_is_object
    check (check_in_device is null or jsonb_typeof(check_in_device) = 'object');

alter table public.attendance drop constraint if exists attendance_check_out_device_is_object;
alter table public.attendance add constraint attendance_check_out_device_is_object
    check (check_out_device is null or jsonb_typeof(check_out_device) = 'object');

-- A quick look at the result (read only):
--   select e.emp_id, a.work_date, a.check_in_device->>'type' as in_type, a.check_out_device->>'type' as out_type
--   from public.attendance a join public.employee e on e.id = a.employee_id
--   order by a.work_date desc, a.id desc limit 20;

notify pgrst, 'reload schema';
