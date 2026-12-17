-- =====================================================================
-- GRT system – Контент төлөвлөгөөг Excel-ээс оруулах шинэ баганууд
-- Supabase → SQL Editor → энэ файлыг бүтнээр нь хуулж → Run дарна.
-- Дахин ажиллуулахад аюулгүй. Байгаа постуудад хүрэхгүй.
-- =====================================================================

-- Excel-ийн мөр бүрийн дугаар. Ижил дугаартай пост 2 дахь удаагаа орохгүй.
alter table public.content_drafts add column if not exists plan_no    text;
-- Нийтлэх огноо
alter table public.content_drafts add column if not exists post_date  date;
-- Хэлбэр (зураг, видео, карусель гэх мэт)
alter table public.content_drafts add column if not exists post_format text;
-- Зургийн санаа
alter table public.content_drafts add column if not exists image_idea text;

-- Ижил дугаар давхар орохоос өгөгдлийн сангийн түвшинд хамгаална.
-- (Дугааргүй, гараар нэмсэн постуудад нөлөөлөхгүй.)
create unique index if not exists content_drafts_plan_no_key
  on public.content_drafts (plan_no);

-- API-д шинэ баганыг шууд харуулах (schema cache шинэчлэх)
notify pgrst, 'reload schema';
