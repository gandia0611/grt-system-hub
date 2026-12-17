-- =====================================================================
-- GRT system – Supabase хүснэгтүүд
-- Supabase → SQL Editor → энэ файлыг бүтнээр нь хуулж → Run дарна.
-- =====================================================================


-- ---------------------------------------------------------------------
-- 1. content_drafts – ноорог пост
-- ---------------------------------------------------------------------
create table if not exists public.content_drafts (
  id          bigint generated always as identity primary key,
  title       text        not null,
  body        text        not null,
  platform    text,
  status      text        not null default 'draft'
              check (status in ('draft', 'ready', 'published', 'rejected')),
  created_at  timestamptz not null default now(),
  updated_at  timestamptz not null default now()
);


-- ---------------------------------------------------------------------
-- 2. bookings – захиалга
-- ---------------------------------------------------------------------
create table if not exists public.bookings (
  id             bigint generated always as identity primary key,
  customer_name  text        not null,
  phone          text        not null,
  email          text,
  service        text        not null,
  booking_time   timestamptz not null,
  status         text        not null default 'pending'
                 check (status in ('pending', 'confirmed', 'cancelled')),
  note           text,
  created_at     timestamptz not null default now()
);


-- ---------------------------------------------------------------------
-- 3. users – самбарт нэвтрэх хүмүүс
--    Нууц үгийг шууд биш, bcrypt-ээр нэг чиглэлд нууцалсан
--    "hash" хэлбэрээр хадгална. Буцааж тайлах боломжгүй.
-- ---------------------------------------------------------------------
create table if not exists public.users (
  id             bigint generated always as identity primary key,
  email          text        not null unique,
  password_hash  text        not null,
  created_at     timestamptz not null default now()
);


-- ---------------------------------------------------------------------
-- Гадны хүнээс хамгаалах
-- RLS асаана, policy нэмэхгүй → сайт/апп-ын нийтийн түлхүүрээр (anon)
-- болон энгийн нэвтэрсэн хэрэглэгчээр (authenticated) юу ч
-- уншиж, бичиж чадахгүй. Зөвхөн Supabase самбар болон
-- service_role түлхүүртэй сервер хандана.
-- ---------------------------------------------------------------------
alter table public.content_drafts enable row level security;
alter table public.bookings       enable row level security;
alter table public.users          enable row level security;

alter table public.content_drafts force row level security;
alter table public.bookings       force row level security;
alter table public.users          force row level security;

revoke all on public.content_drafts from anon, authenticated;
revoke all on public.bookings       from anon, authenticated;
revoke all on public.users          from anon, authenticated;


-- ---------------------------------------------------------------------
-- Жишээ мэдээлэл
-- ---------------------------------------------------------------------
insert into public.content_drafts (title, body, platform, status) values
  ('Шинэ жилийн хямдрал',
   'Арванхоёрдугаар сарын 20-31-нд бүх үйлчилгээ 20% хямдралтай. Цагаа эртхэн захиалаарай!',
   'facebook', 'draft'),
  ('Багийнхаа тухай',
   'Манай баг 5 жилийн туршлагатай. Та бүхэнд чанартай үйлчилгээ үзүүлэхэд үргэлж бэлэн.',
   'instagram', 'ready'),
  ('Ажлын цагийн мэдэгдэл',
   'Баярын өдрүүдэд 10:00-16:00 цагт ажиллана.',
   'facebook', 'published');

insert into public.bookings (customer_name, phone, email, service, booking_time, status, note) values
  ('Бат-Эрдэнэ', '99112233', 'bat@example.com',  'Зөвлөгөө',     '2026-12-18 10:00+08', 'confirmed', null),
  ('Сарангэрэл', '88001122', null,               'Үйлчилгээ А',  '2026-12-19 14:30+08', 'pending',   'Утсаар баталгаажуулах'),
  ('Тэмүүлэн',   '95556677', 'temuulen@example.com', 'Үйлчилгээ Б', '2026-12-20 11:00+08', 'cancelled', 'Хуваарь өөрчлөгдсөн');


-- ---------------------------------------------------------------------
-- Нэмэлт жишээ захиалга – ЗӨВХӨН ХҮСНЭГТИЙГ ТУРШИХАД.
-- Бүгд зохиомол нэр, утас. Жинхэнэ мэдээлэл биш.
-- Анхаар: энэ хэсгийг хоёр дахин ажиллуулбал мөрүүд давхардана.
-- ---------------------------------------------------------------------
insert into public.bookings (customer_name, phone, email, service, booking_time, status, note) values
  ('Оюунчимэг', '99001234', 'oyunchimeg@example.com', 'Зөвлөгөө',     '2026-12-21 09:30+08', 'confirmed', 'Анхны уулзалт'),
  ('Ганбаатар', '88112345', null,                     'Үйлчилгээ А',  '2026-12-22 13:00+08', 'pending',   'Утсаар баталгаажуулах'),
  ('Энхжин',    '94223456', 'enkhjin@example.com',    'Үйлчилгээ Б',  '2026-12-23 15:30+08', 'confirmed', null),
  ('Дорж',      '95334567', null,                     'Зөвлөгөө',     '2026-12-24 10:00+08', 'cancelled', 'Өөр өдөр захиална гэсэн'),
  ('Мөнхцэцэг', '89445678', 'munkhtsetseg@example.com', 'Үйлчилгээ А', '2026-12-25 11:30+08', 'pending',  null),
  ('Билгүүн',   '99556789', 'bilguun@example.com',    'Үйлчилгээ Б',  '2026-12-26 14:00+08', 'confirmed', 'Бичиг баримт авчрах');


-- ---------------------------------------------------------------------
-- Админ хэрэглэгч
-- Доорх нь нууц үгийн hash – жинхэнэ нууц үг энэ файлд байхгүй.
-- ---------------------------------------------------------------------
insert into public.users (email, password_hash) values
  ('s.gandirsan@gmail.com',
   '$2a$12$pClrpeLMYXYz8PTNygrb1.eyXfOIK11vefN4hIZGFPJNV/00OgSRe')
on conflict (email) do nothing;
