-- 24_late_after_10_15.sql
-- Run once in the Supabase SQL Editor. Safe to run again.
--
-- The late time moves from 10:45 AM to 10:15 AM: a check-in after 10:15 is marked late
-- (a 15 minute buffer after the 10:00 start). Check-out rules do not change.
--
-- The backend reads this setting on every check-in, so no restart is needed for new check-ins.
-- Days that are already saved keep the is_late mark they got at the time (the team attendance
-- page shows those marks). The Employee report page works out "late" from the real check-in
-- time, so it follows 10:15 for every day, old and new.

update public.attendance_settings
   set late_after = '10:15',
       updated_at = now()
 where id = 1;

-- OPTIONAL: also re-mark the days that are already saved, so the team attendance page agrees with
-- the new late time for past days too. Leave it out if the old marks should stay as they were.
-- To run it, remove the two dashes at the start of each line below.
--
-- update public.attendance
--    set is_late = ((check_in_at at time zone 'Asia/Kolkata')::time > time '10:15')
--  where is_late is distinct from ((check_in_at at time zone 'Asia/Kolkata')::time > time '10:15');

notify pgrst, 'reload schema';
