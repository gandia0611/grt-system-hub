-- GRT system – бүх шинэ хүснэгт, өөрчлөлтийг НЭГ ДОР ажиллуулах файл
-- Supabase → SQL Editor → бүгдийг хуулж → Run. Дахин ажиллуулахад аюулгүй.
-- (Аялал/tours хүснэгт устгагдсан тул энд ороогүй.)

-- =====================================================================
-- GRT system – Үйлчилгээ (services), Ажилтан (staff) хүснэгтүүд
-- Supabase → SQL Editor → энэ файлыг бүтнээр нь хуулж → Run дарна.
-- Дахин ажиллуулахад аюулгүй: хүснэгт байвал дахин үүсгэхгүй,
-- хүснэгт хоосон биш бол жишээ мэдээллийг дахин нэмэхгүй.
-- =====================================================================


-- ---------------------------------------------------------------------
-- 1. services – үйлчилгээ
-- ---------------------------------------------------------------------
create table if not exists public.services (
  id                bigint generated always as identity primary key,
  name              text        not null,
  description       text,
  price             integer     not null default 0 check (price >= 0),
  duration_minutes  integer     not null default 60 check (duration_minutes > 0),
  is_active         boolean     not null default true,
  created_at        timestamptz not null default now()
);


-- ---------------------------------------------------------------------
-- 2. staff – ажилтан
-- ---------------------------------------------------------------------
create table if not exists public.staff (
  id          bigint generated always as identity primary key,
  full_name   text        not null,
  position    text        not null,
  phone       text        not null,
  email       text,
  is_active   boolean     not null default true,
  created_at  timestamptz not null default now()
);


-- ---------------------------------------------------------------------
-- Гадны хүнээс хамгаалах (бусад хүснэгттэй адил)
-- RLS асаана, policy нэмэхгүй → сайт/апп-ын нийтийн түлхүүрээр (anon)
-- болон энгийн нэвтэрсэн хэрэглэгчээр (authenticated) юу ч
-- уншиж, бичиж чадахгүй. Зөвхөн Supabase самбар болон
-- service_role түлхүүртэй сервер хандана.
-- ---------------------------------------------------------------------
alter table public.services enable row level security;
alter table public.staff    enable row level security;

alter table public.services force row level security;
alter table public.staff    force row level security;

revoke all on public.services from anon, authenticated;
revoke all on public.staff    from anon, authenticated;


-- ---------------------------------------------------------------------
-- Жишээ мэдээлэл (үнэ, нэр, утас бүгд жишээ – жинхэнэ биш)
-- ---------------------------------------------------------------------
insert into public.services (name, description, price, duration_minutes, is_active)
select * from (values
  ('Зөвлөгөө',
   'Газар, усны нөхцөл байдлын талаар анхан шатны зөвлөгөө өгнө.',
   50000, 60, true),
  ('Талбайн үзлэг, дээж авалт',
   'Газар дээр нь очиж үзэж, хөрс болон усны дээж авна.',
   250000, 180, true),
  ('Усны чанарын шинжилгээ',
   'Авсан усны дээжийг шинжилж, үр дүнг тайлбарлан хүргэнэ.',
   120000, 90, false)
) as v(name, description, price, duration_minutes, is_active)
where not exists (select 1 from public.services);

insert into public.staff (full_name, position, phone, email, is_active)
select * from (values
  ('Болд Мөнхбаяр',      'Байгаль орчны инженер',   '99110001', 'bold@example.com',      true),
  ('Оюунчимэг Ганбаатар', 'Лабораторийн шинжээч',    '88110002', 'oyunchimeg@example.com', true),
  ('Энхжин Баяр',         'Захиалгын зохицуулагч',   '95110003', null,                     false)
) as v(full_name, position, phone, email, is_active)
where not exists (select 1 from public.staff);


-- API-д шинэ хүснэгтийг шууд харуулах (schema cache шинэчлэх)
notify pgrst, 'reload schema';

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
