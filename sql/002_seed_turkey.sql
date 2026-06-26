-- ============================================================
-- Football-Sim — Seed 002: Türkiye Lig Piramidi + Örnek Kulüpler
-- PostgreSQL 16+ compatible
-- ÖNCE 001_migration.sql çalıştırılmalıdır.
-- Tüm para değerleri BIGINT minor unit (Türk Lirası kuruş = TL * 100)
-- ============================================================

BEGIN;

-- ============================================================
-- 1. ÜLKE
-- ============================================================

INSERT INTO country (country_id, name, iso2, confederation, flag_url) VALUES
    (1,  'Türkiye',   'TR', 'UEFA',     '/flags/tr.svg'),
    (2,  'Almanya',   'DE', 'UEFA',     '/flags/de.svg'),
    (3,  'İspanya',   'ES', 'UEFA',     '/flags/es.svg'),
    (4,  'İngiltere', 'GB', 'UEFA',     '/flags/gb-eng.svg'),
    (5,  'Brezilya',  'BR', 'CONMEBOL', '/flags/br.svg'),
    (6,  'Arjantin',  'AR', 'CONMEBOL', '/flags/ar.svg'),
    (7,  'Fransa',    'FR', 'UEFA',     '/flags/fr.svg'),
    (8,  'Portekiz',  'PT', 'UEFA',     '/flags/pt.svg'),
    (9,  'Hollanda',  'NL', 'UEFA',     '/flags/nl.svg'),
    (10, 'Hırvatistan','HR','UEFA',     '/flags/hr.svg');

-- ============================================================
-- 2. BÖLGELER (İller — Türkiye)
-- ============================================================

INSERT INTO region (region_id, country_id, parent_region_id, name, type) VALUES
    (1,  1, NULL, 'İstanbul',   'province'),
    (2,  1, NULL, 'Ankara',     'province'),
    (3,  1, NULL, 'İzmir',      'province'),
    (4,  1, NULL, 'Trabzon',    'province'),
    (5,  1, NULL, 'Bursa',      'province'),
    (6,  1, NULL, 'Antalya',    'province'),
    (7,  1, NULL, 'Konya',      'province'),
    (8,  1, NULL, 'Kocaeli',    'province'),
    (9,  1, NULL, 'Samsun',     'province'),
    (10, 1, NULL, 'Gaziantep',  'province'),
    (11, 1, NULL, 'Eskişehir',  'province'),
    (12, 1, NULL, 'Muğla',      'province'),
    (13, 1, NULL, 'Adana',      'province'),
    (14, 1, NULL, 'Kayseri',    'province'),
    (15, 1, NULL, 'Diyarbakır', 'province'),
    -- İstanbul İlçeleri (BAL / İl Ligi için)
    (101, 1, 1, 'Kadıköy',    'district'),
    (102, 1, 1, 'Beşiktaş',   'district'),
    (103, 1, 1, 'Beyoğlu',    'district'),
    (104, 1, 1, 'Fatih',      'district'),
    (105, 1, 1, 'Üsküdar',    'district'),
    (106, 1, 1, 'Bağcılar',   'district'),
    (107, 1, 1, 'Kartal',     'district'),
    -- TFF Bölge Federasyon Bölgeleri
    (201, 1, NULL, 'TFF Bölge 1 (İstanbul)',    'federation_zone'),
    (202, 1, NULL, 'TFF Bölge 2 (İç Anadolu)',  'federation_zone'),
    (203, 1, NULL, 'TFF Bölge 3 (Ege)',         'federation_zone'),
    (204, 1, NULL, 'TFF Bölge 4 (Karadeniz)',   'federation_zone'),
    (205, 1, NULL, 'TFF Bölge 5 (Akdeniz)',     'federation_zone'),
    (206, 1, NULL, 'TFF Bölge 6 (Güneydoğu)',   'federation_zone');

-- ============================================================
-- 3. TÜRKİYE LİG PİRAMİDİ (division_tier)
-- Süper Lig → TFF 1. Lig → TFF 2. Lig → TFF 3. Lig → BAL → Süper Amatör → Amatör
-- ============================================================

INSERT INTO division_tier (tier_id, country_id, level, name, is_professional) VALUES
    (1, 1, 1, 'Süper Lig',                     TRUE),
    (2, 1, 2, 'TFF 1. Lig',                     TRUE),
    (3, 1, 3, 'TFF 2. Lig',                     TRUE),   -- Kırmızı + Beyaz gruplar
    (4, 1, 4, 'TFF 3. Lig',                     TRUE),   -- 4 grup, yarı-profesyonel
    (5, 1, 5, 'Bölgesel Amatör Lig (BAL)',       FALSE),
    (6, 1, 6, 'İl Süper Amatör Ligi',            FALSE),
    (7, 1, 7, 'İl Amatör Ligi',                  FALSE);

-- ============================================================
-- 4. STADYUMLAR
-- ============================================================

INSERT INTO stadium (stadium_id, name, capacity, region_id, pitch_length_m, pitch_width_m, build_year) VALUES
    (1,  'Rams Park',                          52652, 1,   105, 68, 2011),  -- Galatasaray
    (2,  'Ülker Stadyumu Fenerbahçe Şükrü Saracoğlu',  50530, 1,  105, 68, 1908),  -- Fenerbahçe (yenilendi 2014)
    (3,  'Vodafone Park',                      42310, 1,   105, 68, 2016),  -- Beşiktaş
    (4,  'Papara Park',                        40976, 4,   105, 68, 2016),  -- Trabzonspor
    (5,  'Timsah Arena',                       44582, 5,   105, 68, 2015),  -- Bursaspor
    (6,  'Eryaman Stadyumu',                   19209, 2,   105, 68, 2018),  -- Ankaragücü / Başakşehir deplasman
    (7,  'Recep Tayyip Erdoğan Stadyumu',      17323, 14,  105, 68, 2019),  -- Kayserispor
    (8,  'Yeni Adana Stadyumu',                33000, 13,  105, 68, 2021),  -- Adana Demirspor / Adanaspor
    (9,  'Alsancak Mustafa Denizli Stadyumu',  15000, 3,   105, 68, 1931),  -- Altay (yenilendi)
    (10, 'Diyarbakır Yeşilova Stadyumu',       21500, 15,  105, 68, 2019),  -- Diyarbekirspor
    (11, 'Samsun 19 Mayıs Stadyumu',           14234, 9,   105, 68, 1965),  -- Samsunspor
    (12, 'Konya Büyükşehir Stadyumu',          42000, 7,   105, 68, 2014),  -- Konyaspor
    (13, 'İstanbul Başakşehir Fatih Terim Stadyumu', 17319, 1, 105, 68, 2014),
    (14, 'Kadıköy Amatör Sahası',              500,   101, 100, 65, 1995),  -- prototip amatör saha
    (15, 'Bağcılar Belediye Spor Sahası',      300,   106, 100, 64, 2002),  -- prototip amatör saha
    (16, 'Muğla Atatürk Stadyumu',             3000,  12,  105, 68, 1985);  -- Bodrumspor eski saha

-- ============================================================
-- 5. KULÜPLER
-- Süper Lig (4) + TFF 1. Lig (2) + TFF 2. Lig (1) + TFF 3. Lig (1) + BAL (1) + Amatör (1)
-- ============================================================

INSERT INTO club (club_id, name, short_name, founded_year, country_id, region_id, stadium_id,
                  primary_color, secondary_color, logo_url, is_national_team) VALUES
    -- ── Süper Lig ──────────────────────────────────────────
    (1,  'Galatasaray SK',          'GS',     1905, 1, 1,   1,  '#FF0000', '#FFA500', '/logos/galatasaray.svg',   FALSE),
    (2,  'Fenerbahçe SK',           'FB',     1907, 1, 1,   2,  '#003DA5', '#FFED00', '/logos/fenerbahce.svg',    FALSE),
    (3,  'Beşiktaş JK',             'BJK',    1903, 1, 1,   3,  '#000000', '#FFFFFF', '/logos/besiktas.svg',      FALSE),
    (4,  'Trabzonspor AŞ',          'TS',     1967, 1, 4,   4,  '#8B0000', '#1E90FF', '/logos/trabzonspor.svg',   FALSE),
    (5,  'Konyaspor',               'KON',    1922, 1, 7,   12, '#006633', '#FFFFFF', '/logos/konyaspor.svg',     FALSE),
    (6,  'İstanbul Başakşehir FK',  'IBB',    1990, 1, 1,   13, '#FF6600', '#003366', '/logos/basaksehir.svg',    FALSE),
    (7,  'Adana Demirspor',         'ADS',    1940, 1, 13,  8,  '#003B8E', '#FFFFFF', '/logos/adanademir.svg',    FALSE),
    -- ── TFF 1. Lig (2. kademe) ─────────────────────────────
    (8,  'Bursaspor',               'BUR',    1963, 1, 5,   5,  '#008000', '#FFFFFF', '/logos/bursaspor.svg',     FALSE),
    (9,  'Ankaragücü',              'AKG',    1910, 1, 2,   6,  '#FF6600', '#000080', '/logos/ankaragucu.svg',    FALSE),
    (10, 'Samsunspor',              'SMS',    1965, 1, 9,   11, '#CC0000', '#FFFFFF', '/logos/samsunspor.svg',    FALSE),
    -- ── TFF 2. Lig (3. kademe) — prototip ──────────────────
    (11, 'Altay SK',                'ALT',    1914, 1, 3,   9,  '#000080', '#FFFFFF', '/logos/altay.svg',         FALSE),
    (12, 'Kayserispor',             'KAY',    1966, 1, 14,  7,  '#FF0000', '#FFFF00', '/logos/kayserispor.svg',   FALSE),
    -- ── TFF 3. Lig (4. kademe) — prototip ──────────────────
    (13, 'Bodrumspor',              'BDS',    1973, 1, 12,  16, '#003399', '#FFFFFF', '/logos/bodrumspor.svg',    FALSE),
    (14, 'Diyarbekirspor',          'DYB',    1968, 1, 15,  10, '#CC0000', '#006600', '/logos/diyarbekirspor.svg',FALSE),
    -- ── BAL (5. kademe, bölgesel amatör) — prototip ────────
    (15, 'Kadıköy Spor Kulübü',     'KDS',    1962, 1, 101, 14, '#FF0000', '#000000', '/logos/kadikoysk.svg',    FALSE),
    -- ── İl Amatör Ligi (7. kademe) — prototip ──────────────
    (16, 'Bağcılar Belediyespor',   'BBG',    2001, 1, 106, 15, '#008080', '#FFFFFF', '/logos/bagcilar.svg',     FALSE),
    -- ── Milli Takım ────────────────────────────────────────
    (17, 'Türkiye Milli Futbol Takımı', 'TUR', 1923, 1, NULL, NULL, '#CC0000', '#FFFFFF', '/logos/turkey_nt.svg', TRUE);

-- ============================================================
-- 6. KULÜP TESİSLERİ (altyapı seviyeleri, gelişim hızını etkiler)
-- ============================================================

INSERT INTO club_facility (club_id, type, level) VALUES
    -- Galatasaray
    (1, 'training',      18), (1, 'youth_academy', 17), (1, 'medical', 18), (1, 'data_center', 15),
    -- Fenerbahçe
    (2, 'training',      18), (2, 'youth_academy', 17), (2, 'medical', 17), (2, 'data_center', 14),
    -- Beşiktaş
    (3, 'training',      16), (3, 'youth_academy', 15), (3, 'medical', 16), (3, 'data_center', 13),
    -- Trabzonspor
    (4, 'training',      14), (4, 'youth_academy', 13), (4, 'medical', 13), (4, 'data_center', 10),
    -- Konyaspor
    (5, 'training',      10), (5, 'youth_academy',  9), (5, 'medical', 10), (5, 'data_center',  6),
    -- Başakşehir
    (6, 'training',      14), (6, 'youth_academy', 12), (6, 'medical', 13), (6, 'data_center', 12),
    -- Adana Demirspor
    (7, 'training',       9), (7, 'youth_academy',  8), (7, 'medical',  9), (7, 'data_center',  5),
    -- Bursaspor (1. Lig)
    (8, 'training',       8), (8, 'youth_academy', 10), (8, 'medical',  8), (8, 'data_center',  4),
    -- Ankaragücü
    (9, 'training',       7), (9, 'youth_academy',  7), (9, 'medical',  7), (9, 'data_center',  3),
    -- Samsunspor
    (10, 'training',      7), (10, 'youth_academy', 6), (10, 'medical', 7), (10, 'data_center', 3),
    -- Altay (2. Lig)
    (11, 'training',      5), (11, 'youth_academy', 6), (11, 'medical', 5), (11, 'data_center', 2),
    -- Kayserispor
    (12, 'training',      6), (12, 'youth_academy', 5), (12, 'medical', 6), (12, 'data_center', 2),
    -- Bodrumspor (3. Lig)
    (13, 'training',      3), (13, 'youth_academy', 3), (13, 'medical', 3), (13, 'data_center', 1),
    -- Diyarbekirspor (3. Lig)
    (14, 'training',      3), (14, 'youth_academy', 3), (14, 'medical', 3), (14, 'data_center', 1),
    -- Kadıköy SK (BAL)
    (15, 'training',      2), (15, 'youth_academy', 2), (15, 'medical', 2), (15, 'data_center', 1),
    -- Bağcılar Belediyespor (İl Amatör)
    (16, 'training',      1), (16, 'youth_academy', 1), (16, 'medical', 1), (16, 'data_center', 1);

-- ============================================================
-- 7. KOMPETİSYONLAR (Türkiye lig yapısı + Türkiye Kupası)
-- ============================================================

INSERT INTO competition (competition_id, country_id, region_id, tier_id, name, format,
                          reputation, promotion_slots, relegation_slots, logo_url) VALUES
    -- Süper Lig
    (1,  1, NULL, 1, 'Süper Lig',                        'league',           9000, 0, 3, '/comp/superlig.svg'),
    -- TFF 1. Lig
    (2,  1, NULL, 2, 'TFF 1. Lig',                       'league',           6500, 3, 3, '/comp/tff1lig.svg'),
    -- TFF 2. Lig — iki grup (aynı tier_id=3, farklı rekabet)
    (3,  1, NULL, 3, 'TFF 2. Lig Kırmızı Grup',          'league',           4000, 2, 2, '/comp/tff2kirmizi.svg'),
    (4,  1, NULL, 3, 'TFF 2. Lig Beyaz Grup',             'league',           4000, 2, 2, '/comp/tff2beyaz.svg'),
    -- TFF 3. Lig — dört grup
    (5,  1, NULL, 4, 'TFF 3. Lig 1. Grup',               'league',           2000, 2, 2, '/comp/tff3lig1.svg'),
    (6,  1, NULL, 4, 'TFF 3. Lig 2. Grup',               'league',           2000, 2, 2, '/comp/tff3lig2.svg'),
    (7,  1, NULL, 4, 'TFF 3. Lig 3. Grup',               'league',           2000, 2, 2, '/comp/tff3lig3.svg'),
    (8,  1, NULL, 4, 'TFF 3. Lig 4. Grup',               'league',           2000, 2, 2, '/comp/tff3lig4.svg'),
    -- Bölgesel Amatör Lig (BAL) — bölge bazlı gruplar; örnek: 6 bölge
    (9,  1, 201,  5, 'BAL İstanbul Bölgesi',             'league',           500,  2, 2, '/comp/bal_ist.svg'),
    (10, 1, 202,  5, 'BAL İç Anadolu Bölgesi',           'league',           500,  2, 2, '/comp/bal_ic.svg'),
    (11, 1, 203,  5, 'BAL Ege Bölgesi',                  'league',           500,  2, 2, '/comp/bal_ege.svg'),
    (12, 1, 204,  5, 'BAL Karadeniz Bölgesi',            'league',           500,  2, 2, '/comp/bal_kd.svg'),
    (13, 1, 205,  5, 'BAL Akdeniz Bölgesi',              'league',           500,  2, 2, '/comp/bal_akd.svg'),
    (14, 1, 206,  5, 'BAL Güneydoğu Bölgesi',            'league',           500,  2, 2, '/comp/bal_gd.svg'),
    -- İl Süper Amatör Ligleri (örnek: İstanbul, Ankara, İzmir)
    (15, 1, 1,    6, 'İstanbul Süper Amatör Ligi',       'league',           150,  2, 2, '/comp/ist_super_am.svg'),
    (16, 1, 2,    6, 'Ankara Süper Amatör Ligi',         'league',           150,  2, 2, '/comp/ank_super_am.svg'),
    (17, 1, 3,    6, 'İzmir Süper Amatör Ligi',          'league',           150,  2, 2, '/comp/izm_super_am.svg'),
    -- İl Amatör Ligleri (örnek: İstanbul 1. Amatör, 2. Amatör)
    (18, 1, 1,    7, 'İstanbul 1. Amatör Ligi',          'league',           50,   2, 2, '/comp/ist_1am.svg'),
    (19, 1, 1,    7, 'İstanbul 2. Amatör Ligi',          'league',           20,   2, 2, '/comp/ist_2am.svg'),
    (20, 1, 2,    7, 'Ankara 1. Amatör Ligi',            'league',           50,   2, 2, '/comp/ank_1am.svg'),
    -- Türkiye Kupası (lig piramidinden bağımsız, tüm profesyonel takımlar)
    (21, 1, NULL, NULL, 'Türkiye Kupası',                'group_knockout',   8000, 0, 0, '/comp/turkiye_kupasi.svg'),
    -- Süper Kupa
    (22, 1, NULL, NULL, 'Türkiye Süper Kupası',          'group_knockout',   7000, 0, 0, '/comp/super_kupa.svg');

-- ============================================================
-- 8. DİZİLİŞ ŞABLONLARI (formation)
-- slots: JSONB — 11 pozisyon, x=0(kendi kale)→100(rakip), y=0(sol)→100(sağ)
-- ============================================================

INSERT INTO formation (formation_id, code, slots) VALUES
(1, '4-3-3', '[
    {"slot":0,  "role":"GK",  "default_pos":"GK",  "x":5,  "y":50},
    {"slot":1,  "role":"RB",  "default_pos":"RB",  "x":28, "y":82},
    {"slot":2,  "role":"RCB", "default_pos":"CB",  "x":20, "y":64},
    {"slot":3,  "role":"LCB", "default_pos":"CB",  "x":20, "y":36},
    {"slot":4,  "role":"LB",  "default_pos":"LB",  "x":28, "y":18},
    {"slot":5,  "role":"RCM", "default_pos":"CM",  "x":52, "y":68},
    {"slot":6,  "role":"CM",  "default_pos":"CM",  "x":50, "y":50},
    {"slot":7,  "role":"LCM", "default_pos":"CM",  "x":52, "y":32},
    {"slot":8,  "role":"RW",  "default_pos":"RW",  "x":78, "y":84},
    {"slot":9,  "role":"LW",  "default_pos":"LW",  "x":78, "y":16},
    {"slot":10, "role":"ST",  "default_pos":"ST",  "x":88, "y":50}
]'::jsonb),

(2, '4-2-3-1', '[
    {"slot":0,  "role":"GK",  "default_pos":"GK",  "x":5,  "y":50},
    {"slot":1,  "role":"RB",  "default_pos":"RB",  "x":28, "y":82},
    {"slot":2,  "role":"RCB", "default_pos":"CB",  "x":20, "y":64},
    {"slot":3,  "role":"LCB", "default_pos":"CB",  "x":20, "y":36},
    {"slot":4,  "role":"LB",  "default_pos":"LB",  "x":28, "y":18},
    {"slot":5,  "role":"RDM", "default_pos":"DM",  "x":40, "y":62},
    {"slot":6,  "role":"LDM", "default_pos":"DM",  "x":40, "y":38},
    {"slot":7,  "role":"RAM", "default_pos":"AM",  "x":62, "y":74},
    {"slot":8,  "role":"CAM", "default_pos":"AM",  "x":64, "y":50},
    {"slot":9,  "role":"LAM", "default_pos":"AM",  "x":62, "y":26},
    {"slot":10, "role":"ST",  "default_pos":"ST",  "x":88, "y":50}
]'::jsonb),

(3, '4-4-2', '[
    {"slot":0,  "role":"GK",  "default_pos":"GK",  "x":5,  "y":50},
    {"slot":1,  "role":"RB",  "default_pos":"RB",  "x":28, "y":82},
    {"slot":2,  "role":"RCB", "default_pos":"CB",  "x":20, "y":64},
    {"slot":3,  "role":"LCB", "default_pos":"CB",  "x":20, "y":36},
    {"slot":4,  "role":"LB",  "default_pos":"LB",  "x":28, "y":18},
    {"slot":5,  "role":"RM",  "default_pos":"RM",  "x":52, "y":84},
    {"slot":6,  "role":"RCM", "default_pos":"CM",  "x":52, "y":62},
    {"slot":7,  "role":"LCM", "default_pos":"CM",  "x":52, "y":38},
    {"slot":8,  "role":"LM",  "default_pos":"LM",  "x":52, "y":16},
    {"slot":9,  "role":"RSS", "default_pos":"SS",  "x":82, "y":62},
    {"slot":10, "role":"LSS", "default_pos":"SS",  "x":82, "y":38}
]'::jsonb),

(4, '3-5-2', '[
    {"slot":0,  "role":"GK",  "default_pos":"GK",  "x":5,  "y":50},
    {"slot":1,  "role":"RCB", "default_pos":"CB",  "x":22, "y":70},
    {"slot":2,  "role":"CB",  "default_pos":"CB",  "x":20, "y":50},
    {"slot":3,  "role":"LCB", "default_pos":"CB",  "x":22, "y":30},
    {"slot":4,  "role":"RWB", "default_pos":"RWB", "x":48, "y":88},
    {"slot":5,  "role":"RCM", "default_pos":"CM",  "x":50, "y":66},
    {"slot":6,  "role":"CM",  "default_pos":"CM",  "x":50, "y":50},
    {"slot":7,  "role":"LCM", "default_pos":"CM",  "x":50, "y":34},
    {"slot":8,  "role":"LWB", "default_pos":"LWB", "x":48, "y":12},
    {"slot":9,  "role":"RSS", "default_pos":"SS",  "x":82, "y":62},
    {"slot":10, "role":"LSS", "default_pos":"SS",  "x":82, "y":38}
]'::jsonb),

(5, '4-1-4-1', '[
    {"slot":0,  "role":"GK",  "default_pos":"GK",  "x":5,  "y":50},
    {"slot":1,  "role":"RB",  "default_pos":"RB",  "x":28, "y":82},
    {"slot":2,  "role":"RCB", "default_pos":"CB",  "x":20, "y":64},
    {"slot":3,  "role":"LCB", "default_pos":"CB",  "x":20, "y":36},
    {"slot":4,  "role":"LB",  "default_pos":"LB",  "x":28, "y":18},
    {"slot":5,  "role":"DM",  "default_pos":"DM",  "x":38, "y":50},
    {"slot":6,  "role":"RM",  "default_pos":"RM",  "x":58, "y":82},
    {"slot":7,  "role":"RCM", "default_pos":"CM",  "x":56, "y":62},
    {"slot":8,  "role":"LCM", "default_pos":"CM",  "x":56, "y":38},
    {"slot":9,  "role":"LM",  "default_pos":"LM",  "x":58, "y":18},
    {"slot":10, "role":"ST",  "default_pos":"ST",  "x":88, "y":50}
]'::jsonb),

(6, '5-3-2', '[
    {"slot":0,  "role":"GK",  "default_pos":"GK",  "x":5,  "y":50},
    {"slot":1,  "role":"RWB", "default_pos":"RWB", "x":30, "y":88},
    {"slot":2,  "role":"RCB", "default_pos":"CB",  "x":20, "y":72},
    {"slot":3,  "role":"CB",  "default_pos":"CB",  "x":18, "y":50},
    {"slot":4,  "role":"LCB", "default_pos":"CB",  "x":20, "y":28},
    {"slot":5,  "role":"LWB", "default_pos":"LWB", "x":30, "y":12},
    {"slot":6,  "role":"RCM", "default_pos":"CM",  "x":52, "y":66},
    {"slot":7,  "role":"CM",  "default_pos":"CM",  "x":50, "y":50},
    {"slot":8,  "role":"LCM", "default_pos":"CM",  "x":52, "y":34},
    {"slot":9,  "role":"RSS", "default_pos":"SS",  "x":82, "y":60},
    {"slot":10, "role":"LSS", "default_pos":"SS",  "x":82, "y":40}
]'::jsonb);

-- ============================================================
-- 9. DEMO SAVE GAME (test ve geliştirme için — 2025/26 sezonu)
-- ============================================================

INSERT INTO save_game (save_id, name, game_date, schema_version, mode) VALUES
    (1, 'Demo Kariyer 2025/26', '2025-07-01', 1, 'career');

-- ============================================================
-- 10. DEMO SEZONLAYı COMPETITION_SEASON GİRİŞLERİ
-- ============================================================

INSERT INTO competition_season (season_id, competition_id, save_id, season_label,
                                  start_date, end_date, status) VALUES
    (1,  1,  1, '2025/26', '2025-08-15', '2026-05-30', 'scheduled'),  -- Süper Lig
    (2,  2,  1, '2025/26', '2025-08-10', '2026-05-25', 'scheduled'),  -- TFF 1. Lig
    (3,  3,  1, '2025/26', '2025-09-01', '2026-04-30', 'scheduled'),  -- TFF 2. Lig Kırmızı
    (4,  4,  1, '2025/26', '2025-09-01', '2026-04-30', 'scheduled'),  -- TFF 2. Lig Beyaz
    (5,  5,  1, '2025/26', '2025-09-15', '2026-04-15', 'scheduled'),  -- TFF 3. Lig 1.Grup
    (6,  9,  1, '2025/26', '2025-10-01', '2026-04-01', 'scheduled'),  -- BAL İstanbul
    (7,  15, 1, '2025/26', '2025-10-01', '2026-03-31', 'scheduled'),  -- İst. Süper Amatör
    (8,  18, 1, '2025/26', '2025-10-15', '2026-03-15', 'scheduled'),  -- İst. 1. Amatör Lig
    (9,  21, 1, '2025/26', '2025-09-25', '2026-05-15', 'scheduled');  -- Türkiye Kupası

-- ============================================================
-- 11. COMPETITION ENTRY — Hangi kulüp hangi liga kayıtlı
-- ============================================================

INSERT INTO competition_entry (season_id, club_id) VALUES
    -- Süper Lig 2025/26 (season_id=1)
    (1, 1), (1, 2), (1, 3), (1, 4), (1, 5), (1, 6), (1, 7),
    -- TFF 1. Lig 2025/26 (season_id=2)
    (2, 8), (2, 9), (2, 10),
    -- TFF 2. Lig Kırmızı (season_id=3)
    (3, 11),
    -- TFF 2. Lig Beyaz (season_id=4)
    (4, 12),
    -- TFF 3. Lig 1. Grup (season_id=5)
    (5, 13), (5, 14),
    -- BAL İstanbul (season_id=6)
    (6, 15),
    -- İst. 1. Amatör Lig (season_id=8)
    (8, 16),
    -- Türkiye Kupası (season_id=9) — tüm profesyoneller katılır
    (9, 1), (9, 2), (9, 3), (9, 4), (9, 5), (9, 6), (9, 7),
    (9, 8), (9, 9), (9, 10), (9, 11), (9, 12), (9, 13), (9, 14);

-- ============================================================
-- 12. STANDINGS BAŞLANGIÇ SATIRI (her kayıtlı kulüp için 0 puanla)
-- ============================================================

INSERT INTO standings (season_id, club_id, played, won, drawn, lost,
                        goals_for, goals_against, points, rank)
SELECT
    ce.season_id,
    ce.club_id,
    0, 0, 0, 0, 0, 0, 0,
    ROW_NUMBER() OVER (PARTITION BY ce.season_id ORDER BY ce.club_id)::SMALLINT
FROM competition_entry ce
WHERE ce.season_id IN (1, 2, 3, 4, 5, 6, 7, 8);  -- Türkiye Kupası'nın puan durumu yok

-- ============================================================
-- 13. DEMO CLUB_TACTIC (büyük 4 kulübün varsayılan taktikleri)
-- save_id=1 için; gerçek oyunda save oluşturunca üretilir.
-- ============================================================

INSERT INTO club_tactic (club_tactic_id, save_id, club_id, formation_id, name,
                          mentality, tempo, width, pressing_intensity, defensive_line,
                          instructions) VALUES
    -- Galatasaray — Yüksek Pres 4-3-3
    (1, 1, 1, 1, 'Yüksek Pres',         'attacking',      72, 68, 80, 70,
     '{"high_press":true,"offside_trap":false,"counter_attack":false}'::jsonb),
    -- Galatasaray — Ofansif 4-2-3-1
    (2, 1, 1, 2, 'Ofansif Yapı',         'very_attacking', 78, 72, 65, 55,
     '{"high_press":false,"wide_play":true,"early_crosses":true}'::jsonb),
    -- Fenerbahçe — Kontrollü Oyun 4-2-3-1
    (3, 1, 2, 2, 'Kontrollü Oyun',       'balanced',       55, 52, 50, 52,
     '{"possession_focus":true,"patient_build_up":true}'::jsonb),
    -- Fenerbahçe — Kontr 4-4-2
    (4, 1, 2, 3, 'Hızlı Kontr',          'defensive',      65, 45, 40, 35,
     '{"counter_attack":true,"direct_play":true}'::jsonb),
    -- Beşiktaş — Kanat Oyunu 4-3-3
    (5, 1, 3, 1, 'Kanat Vurgusu',        'attacking',      68, 80, 65, 60,
     '{"overlap":true,"cross_focus":true,"wide_play":true}'::jsonb),
    -- Beşiktaş — Defansif Blok 5-3-2
    (6, 1, 3, 6, 'Defansif Blok',        'very_defensive', 42, 35, 45, 28,
     '{"low_block":true,"compact_shape":true}'::jsonb),
    -- Trabzonspor — Geçiş Oyunu 4-3-3
    (7, 1, 4, 1, 'Hızlı Geçiş',          'attacking',      74, 65, 70, 58,
     '{"high_press":true,"direct_play":true,"wide_play":false}'::jsonb),
    -- Trabzonspor — Çift Santrafor 4-4-2
    (8, 1, 4, 3, '4-4-2 Güç Oyunu',      'balanced',       60, 55, 55, 50,
     '{"long_balls":true,"target_man":true}'::jsonb),
    -- Bursaspor (1.Lig) — Dengeli 4-4-2
    (9, 1, 8, 3, 'Dengeli Yapı',          'balanced',       50, 50, 50, 50,
     '{}'::jsonb),
    -- Bodrumspor (3.Lig) — Savunma 5-3-2
    (10, 1, 13, 6, 'Savunmaya Çekil',     'very_defensive', 38, 32, 35, 25,
     '{"low_block":true}'::jsonb);

-- ============================================================
-- 14. CLUB_SEASON (demo save bütçe/itibar verileri)
-- Para: BIGINT kuruş (TL * 100)
-- Örnek: 500_000_000 TL = 50_000_000_000 kuruş
-- ============================================================

INSERT INTO club_season (save_id, club_id, season_label, current_competition_id,
                          reputation, transfer_budget, wage_budget_weekly, balance,
                          default_tactic_id, manager_staff_id)
VALUES
    -- Galatasaray
    (1, 1,  '2025/26', 1, 9200,  50000000000,  12000000000, 180000000000, 1,  NULL),
    -- Fenerbahçe
    (1, 2,  '2025/26', 1, 9100,  45000000000,  11000000000, 160000000000, 3,  NULL),
    -- Beşiktaş
    (1, 3,  '2025/26', 1, 8700,  30000000000,   8000000000, 110000000000, 5,  NULL),
    -- Trabzonspor
    (1, 4,  '2025/26', 1, 8300,  20000000000,   5000000000,  80000000000, 7,  NULL),
    -- Konyaspor
    (1, 5,  '2025/26', 1, 6500,   8000000000,   2000000000,  30000000000, NULL, NULL),
    -- Başakşehir
    (1, 6,  '2025/26', 1, 7200,  15000000000,   3500000000,  55000000000, NULL, NULL),
    -- Adana Demirspor
    (1, 7,  '2025/26', 1, 6800,  10000000000,   2500000000,  35000000000, NULL, NULL),
    -- Bursaspor (1. Lig)
    (1, 8,  '2025/26', 2, 5500,   4000000000,   1000000000,  15000000000, 9,  NULL),
    -- Ankaragücü (1. Lig)
    (1, 9,  '2025/26', 2, 5200,   3000000000,    800000000,  12000000000, NULL, NULL),
    -- Samsunspor (1. Lig)
    (1, 10, '2025/26', 2, 5000,   2500000000,    700000000,  10000000000, NULL, NULL),
    -- Altay (2. Lig Kırmızı)
    (1, 11, '2025/26', 3, 3800,   1000000000,    300000000,   5000000000, NULL, NULL),
    -- Kayserispor (2. Lig Beyaz)
    (1, 12, '2025/26', 4, 4000,   1200000000,    350000000,   6000000000, NULL, NULL),
    -- Bodrumspor (3. Lig)
    (1, 13, '2025/26', 5, 2200,    200000000,     60000000,    800000000, 10, NULL),
    -- Diyarbekirspor (3. Lig)
    (1, 14, '2025/26', 5, 2100,    150000000,     50000000,    600000000, NULL, NULL),
    -- Kadıköy SK (BAL)
    (1, 15, '2025/26', 9, 800,      10000000,      5000000,     30000000, NULL, NULL),
    -- Bağcılar Belediyespor (İl Amatör)
    (1, 16, '2025/26', 18, 200,     1000000,       500000,      3000000, NULL, NULL);

-- ============================================================
-- 15. ÖRNEK OYUNCULAR — Beşiktaş'tan 5, Galatasaray'dan 5 (prototip)
-- Gerçek oyunda FBref/Kaggle verisiyle toplu import yapılır.
-- person_id = player_id (1:1 pattern)
-- ============================================================

-- ── Persons ─────────────────────────────────────────────────
INSERT INTO person (person_id, first_name, last_name, known_as,
                    birth_date, nationality_id, photo_url,
                    height_cm, weight_kg, preferred_foot) VALUES
    -- Beşiktaş
    (1001, 'Mert',    'Günok',    'Mert Günok',   '1989-03-01', 1, '/photos/1001.jpg', 188, 82, 'right'),
    (1002, 'Rıdvan',  'Yılmaz',   'Rıdvan',       '2001-04-04', 1, '/photos/1002.jpg', 180, 70, 'left'),
    (1003, 'Gedson',  'Fernandes','Gedson',        '1999-01-09', 8, '/photos/1003.jpg', 184, 78, 'right'),
    (1004, 'Rachid',  'Ghezzal',  'Ghezzal',       '1992-05-09', 7, '/photos/1004.jpg', 183, 77, 'left'),
    (1005, 'Ciro',    'Immobile', 'Immobile',      '1990-02-20', 3, '/photos/1005.jpg', 185, 80, 'right'),
    -- Galatasaray
    (2001, 'Fernando','Muslera',  'Muslera',       '1986-06-16', 6, '/photos/2001.jpg', 189, 85, 'right'),
    (2002, 'Sacha',   'Boey',     'Boey',          '2000-11-22', 7, '/photos/2002.jpg', 176, 70, 'right'),
    (2003, 'Davinson','Sanchez',  'Davinson',      '1996-06-12', 5, '/photos/2003.jpg', 192, 88, 'right'),
    (2004, 'Dries',   'Mertens',  'Mertens',       '1987-05-06', 9, '/photos/2004.jpg', 169, 61, 'right'),
    (2005, 'Mauro',   'Icardi',   'Icardi',        '1993-02-19', 6, '/photos/2005.jpg', 181, 75, 'right');

-- ── Players (save_id=1) ─────────────────────────────────────
INSERT INTO player (player_id, save_id, current_overall, potential,
                    potential_is_hidden, consistency, injury_proneness, dirtiness,
                    reputation, value, current_club_id, status) VALUES
    -- Beşiktaş oyuncuları
    (1001, 1, 79, 80, FALSE, 82, 20, 15, 6800, 80000000000,  3, 'active'),  -- Mert Günok, ~800K EUR
    (1002, 1, 78, 85, FALSE, 70, 25, 30, 5500, 120000000000, 3, 'active'),  -- Rıdvan, ~1.2M EUR
    (1003, 1, 80, 82, FALSE, 72, 30, 25, 6200, 150000000000, 3, 'active'),  -- Gedson
    (1004, 1, 77, 78, FALSE, 68, 35, 20, 5800, 100000000000, 3, 'active'),  -- Ghezzal
    (1005, 1, 82, 82, FALSE, 75, 42, 20, 7500, 180000000000, 3, 'active'),  -- Immobile
    -- Galatasaray oyuncuları
    (2001, 1, 80, 80, FALSE, 85, 15, 10, 7200,  90000000000, 1, 'active'),  -- Muslera
    (2002, 1, 79, 84, FALSE, 72, 28, 22, 5900, 130000000000, 1, 'active'),  -- Boey
    (2003, 1, 82, 83, FALSE, 78, 32, 35, 7000, 200000000000, 1, 'active'),  -- Davinson
    (2004, 1, 80, 80, FALSE, 80, 25, 15, 7400, 120000000000, 1, 'active'),  -- Mertens
    (2005, 1, 83, 83, FALSE, 65, 45, 30, 7600, 250000000000, 1, 'active');  -- Icardi

-- ── Player Positions ────────────────────────────────────────
INSERT INTO player_position (player_id, position_code, proficiency) VALUES
    (1001, 'GK',  99),
    (1002, 'LB',  92), (1002, 'LWB', 80),
    (1003, 'CM',  88), (1003, 'DM',  75), (1003, 'AM', 65),
    (1004, 'LW',  85), (1004, 'AM',  72), (1004, 'RW', 65),
    (1005, 'ST',  95), (1005, 'SS',  80),
    (2001, 'GK',  99),
    (2002, 'RB',  92), (2002, 'RWB', 80),
    (2003, 'CB',  94),
    (2004, 'AM',  88), (2004, 'LW',  82), (2004, 'CM', 70),
    (2005, 'ST',  96), (2005, 'SS',  82);

-- ── Player Attributes (tüm 43 alt nitelik) ─────────────────
INSERT INTO player_attributes (
    player_id,
    -- Pace
    acceleration, sprint_speed,
    -- Shooting
    finishing, shot_power, long_shots, penalties, volleys,
    -- Passing
    short_passing, long_passing, vision, crossing, curve,
    -- Dribbling/Technical
    dribbling, ball_control, agility, balance, first_touch,
    -- Defending
    marking, standing_tackle, sliding_tackle, interceptions, heading,
    -- Physical
    strength, stamina, jumping, aggression, natural_fitness,
    -- Mental
    positioning, composure, work_rate_att, work_rate_def, decisions,
    anticipation, concentration, leadership, flair, teamwork,
    -- GK
    gk_diving, gk_handling, gk_kicking, gk_reflexes, gk_positioning, gk_one_on_one
) VALUES
-- 1001 Mert Günok (GK)
(1001, 45,40, 15,20,15,55,10, 55,40,50,20,15, 25,30,40,45,35, 30,25,20,35,60, 72,75,72,50,78,
 65,82,20,55,72, 70,80,70,20,45, 85,82,68,84,83,80),

-- 1002 Rıdvan Yılmaz (LB/LWB)
(1002, 88,86, 48,52,40,45,38, 74,62,68,72,60, 75,74,82,78,72, 70,72,70,72,60, 70,80,72,65,80,
 72,62,72,80,68, 70,68,55,60,78, 12,12,14,12,12,12),

-- 1003 Gedson Fernandes (CM/DM)
(1003, 72,70, 55,58,52,50,42, 78,72,76,58,60, 70,72,72,68,74, 74,75,72,78,65, 78,82,68,75,80,
 76,74,70,78,78, 76,78,60,60,80, 14,14,52,14,14,14),

-- 1004 Rachid Ghezzal (LW/AM)
(1004, 82,78, 72,68,65,60,62, 76,65,78,78,80, 84,82,84,80,80, 45,42,40,48,55, 62,72,68,58,72,
 78,72,74,55,78, 74,68,55,82,72, 12,12,14,12,12,12),

-- 1005 Ciro Immobile (ST)
(1005, 82,84, 91,82,72,80,72, 68,58,72,42,50, 78,76,78,74,78, 52,55,48,52,72, 76,80,75,65,80,
 90,82,72,52,84, 82,78,65,65,74, 12,12,14,12,12,12),

-- 2001 Fernando Muslera (GK)
(2001, 42,40, 12,18,12,50,10, 52,42,48,18,12, 22,28,38,42,32, 28,22,18,32,58, 70,72,70,48,80,
 60,84,18,52,74, 72,82,72,18,42, 84,82,70,83,85,82),

-- 2002 Sacha Boey (RB/RWB)
(2002, 86,84, 50,55,42,45,40, 72,60,65,70,58, 72,70,80,75,70, 72,74,72,74,58, 72,82,70,62,82,
 70,60,70,78,66, 68,66,52,58,76, 12,12,14,12,12,12),

-- 2003 Davinson Sanchez (CB)
(2003, 75,72, 38,48,35,40,30, 62,58,55,32,38, 52,55,55,58,56, 86,88,85,82,84, 84,78,82,82,84,
 82,74,55,82,76, 80,84,68,40,74, 12,12,14,12,12,12),

-- 2004 Dries Mertens (AM/LW)
(2004, 80,76, 80,72,74,72,75, 84,72,86,72,82, 88,86,86,84,86, 42,40,38,45,52, 62,75,68,58,74,
 84,82,78,52,86, 84,78,62,86,78, 12,12,14,12,12,12),

-- 2005 Mauro Icardi (ST)
(2005, 72,74, 90,80,68,78,72, 65,55,72,40,48, 74,76,72,72,76, 55,58,52,55,75, 78,76,78,68,78,
 92,86,68,52,86, 86,80,68,62,70, 12,12,14,12,12,12);

-- ── Player Dynamic State (başlangıç değerleri) ──────────────
INSERT INTO player_dynamic_state (player_id, save_id, form, morale, match_sharpness,
                                   condition, fatigue_accumulated,
                                   happiness_club, happiness_playtime)
SELECT player_id, save_id, 0, 20, 60, 95, 5, 25, 15
FROM player
WHERE save_id = 1;

-- ============================================================
-- 16. ÖRNEK SÖZLEŞMELER (büyük oyuncular için)
-- Haftalık maaş BIGINT kuruş; örn: 500_000 TL/hafta = 50_000_000 kuruş
-- ============================================================

INSERT INTO contract (save_id, player_id, club_id, start_date, end_date,
                       weekly_wage, signing_bonus, release_clause,
                       transfer_value_estimate, squad_status, is_active) VALUES
    -- Beşiktaş sözleşmeleri
    (1, 1001, 3, '2023-07-01', '2026-06-30',  12000000,  50000000,  NULL,         80000000000,  'key_player', TRUE),
    (1, 1002, 3, '2024-07-01', '2028-06-30',  18000000, 100000000,  NULL,        120000000000,  'first_team', TRUE),
    (1, 1003, 3, '2022-08-01', '2026-06-30',  22000000, 200000000,  NULL,        150000000000,  'first_team', TRUE),
    (1, 1004, 3, '2023-07-01', '2025-06-30',  15000000,  80000000,  NULL,        100000000000,  'first_team', TRUE),
    (1, 1005, 3, '2023-08-01', '2025-06-30',  55000000, 500000000,  500000000000, 180000000000, 'key_player', TRUE),
    -- Galatasaray sözleşmeleri
    (1, 2001, 1, '2019-07-01', '2026-06-30',  20000000, 100000000,  NULL,         90000000000,  'key_player', TRUE),
    (1, 2002, 1, '2023-08-01', '2027-06-30',  25000000, 150000000,  NULL,        130000000000,  'first_team', TRUE),
    (1, 2003, 1, '2023-07-01', '2026-06-30',  30000000, 200000000,  300000000000,200000000000,  'key_player', TRUE),
    (1, 2004, 1, '2022-07-01', '2026-06-30',  35000000, 300000000,  NULL,        120000000000,  'key_player', TRUE),
    (1, 2005, 1, '2023-07-01', '2026-06-30',  60000000, 600000000,  600000000000,250000000000,  'key_player', TRUE);

-- Immobile için gol bonusu clause örneği
INSERT INTO contract_clause (contract_id, type, threshold, amount, percentage)
SELECT contract_id, 'goal_bonus', 15, 5000000, NULL
FROM contract
WHERE player_id = 1005 AND is_active;

-- Davinson Sanchez için sell-on clause örneği (%15)
INSERT INTO contract_clause (contract_id, type, threshold, amount, percentage)
SELECT contract_id, 'sell_on_pct', NULL, NULL, 15.00
FROM contract
WHERE player_id = 2003 AND is_active;

-- ============================================================
-- 17. TRANSFER PENCERELERİ (2025/26 sezonu için Türkiye)
-- ============================================================

INSERT INTO transfer_window (save_id, country_id, opens_on, closes_on, type) VALUES
    (1, 1, '2025-06-01', '2025-09-02', 'summer'),
    (1, 1, '2026-01-06', '2026-02-03', 'winter');

-- ============================================================
-- 18. ÖRNEK TRANSFER MÜZAKERELERİ (state machine gösterimi)
-- ============================================================

-- Örnek 1: Fenerbahçe → Icardi için teklif (proposed aşamasında)
INSERT INTO transfer_negotiation (save_id, player_id, from_club_id, to_club_id,
                                   type, status, offered_fee, offered_wage,
                                   deadline, created_at) VALUES
    (1, 2005, 1, 2, 'permanent', 'proposed',
     300000000000, 65000000,  -- 3M EUR teklif, 650K TL/hafta teklif
     '2025-08-28', NOW());

-- Örnek 2: Başakşehir → Rıdvan için kiralık teklif (club_agreed)
INSERT INTO transfer_negotiation (save_id, player_id, from_club_id, to_club_id,
                                   type, status, offered_fee, agreed_fee, offered_wage,
                                   deadline, created_at) VALUES
    (1, 1002, 3, 6, 'loan', 'club_agreed',
     0, 0, 18000000,
     '2025-09-01', NOW() - INTERVAL '2 days');

-- ============================================================
-- 19. ÖRNEK KİRALIK (aktif loan_spell — BAL takımından 3. Lig'e)
-- Kadıköy SK'dan Bodrumspor'a kiralık oyuncu prototipi
-- (gerçek oyuncu yoksa sadece FK uyumu için)
-- ============================================================
-- Bu INSERT gerçek bir oyuncu olmadan çalışmaz; yorum olarak bırakılmıştır.
-- Gerçek oyuncu eklenince aktif edilebilir:
/*
INSERT INTO loan_spell (save_id, player_id, parent_club_id, loan_club_id,
                         start_date, end_date, wage_split_pct, loan_fee,
                         option_to_buy, mandatory_buy, recall_allowed, status)
VALUES (1, <player_id>, 15, 13, '2025-09-01', '2026-01-31', 50.00, 10000000, NULL, FALSE, TRUE, 'active');
*/

-- ============================================================
-- 20. SEQUENCE'LERI GÜNCELLE (explicit ID insert sonrası)
-- ============================================================

SELECT setval(pg_get_serial_sequence('country',       'country_id'),    (SELECT MAX(country_id)   FROM country));
SELECT setval(pg_get_serial_sequence('region',        'region_id'),     (SELECT MAX(region_id)    FROM region));
SELECT setval(pg_get_serial_sequence('division_tier', 'tier_id'),       (SELECT MAX(tier_id)      FROM division_tier));
SELECT setval(pg_get_serial_sequence('stadium',       'stadium_id'),    (SELECT MAX(stadium_id)   FROM stadium));
SELECT setval(pg_get_serial_sequence('club',          'club_id'),       (SELECT MAX(club_id)      FROM club));
SELECT setval(pg_get_serial_sequence('club_facility', 'facility_id'),   (SELECT MAX(facility_id)  FROM club_facility));
SELECT setval(pg_get_serial_sequence('competition',   'competition_id'),(SELECT MAX(competition_id) FROM competition));
SELECT setval(pg_get_serial_sequence('formation',     'formation_id'),  (SELECT MAX(formation_id) FROM formation));
SELECT setval(pg_get_serial_sequence('save_game',     'save_id'),       (SELECT MAX(save_id)      FROM save_game));
SELECT setval(pg_get_serial_sequence('club_tactic',   'club_tactic_id'),(SELECT MAX(club_tactic_id) FROM club_tactic));
SELECT setval(pg_get_serial_sequence('person',        'person_id'),     (SELECT MAX(person_id)    FROM person));
SELECT setval(pg_get_serial_sequence('competition_season', 'season_id'),(SELECT MAX(season_id)    FROM competition_season));
SELECT setval(pg_get_serial_sequence('competition_entry',  'entry_id'), (SELECT MAX(entry_id)     FROM competition_entry));

COMMIT;
