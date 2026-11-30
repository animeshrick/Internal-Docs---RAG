-- 23_whatsapp_number_switch.sql
-- Run once in the Supabase SQL Editor, BEFORE the backend that uses it is restarted.
-- Lets the super admin switch one WhatsApp report number off (and on again) without deleting it.
-- A number that is off stays on the list but is skipped by the 11am and 5pm report and by "Send report now".
-- Every existing number stays on (default true).

alter table public.whatsapp_report_numbers
    add column if not exists is_active boolean not null default true;

notify pgrst, 'reload schema';
