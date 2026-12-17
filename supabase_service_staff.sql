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
