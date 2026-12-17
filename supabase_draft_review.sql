-- =====================================================================
-- GRT system – Ноорог постыг «Татгалзах» боломж нэмэх
-- Supabase → SQL Editor → энэ файлыг бүтнээр нь хуулж → Run дарна.
-- Дахин ажиллуулахад аюулгүй.
-- =====================================================================

-- content_drafts.status-д 'rejected' (Татгалзсан) утгыг зөвшөөрнө.
alter table public.content_drafts
  drop constraint if exists content_drafts_status_check;

alter table public.content_drafts
  add constraint content_drafts_status_check
  check (status in ('draft', 'ready', 'published', 'rejected'));

-- API-д өөрчлөлтийг шууд харуулах (schema cache шинэчлэх)
notify pgrst, 'reload schema';
