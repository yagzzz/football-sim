# Football-Sim — Sistem Mimarisi & Veritabanı Şeması

> Bu doküman oyunun **beynini** (decision/probability engine) ve **veri katmanını** tanımlar.
> Hiçbir 3D grafik yoktur; her şey istatistik, veri ve algoritmaya dayanır.
> Tasarım ilkesi (bkz. `RESEARCH.md` §1): **"Bir oyuncunun ne yapmaya karar verdiği" ile "bunun nasıl göründüğü" tamamen ayrıştırılır.** Görselleştirme sonradan takılan, değiştirilebilir bir katmandır — bu yüzden şema tamamen headless çalışacak şekilde tasarlanmıştır.

---

## 0. Teknoloji Yığını (Tech Stack) Önerisi

| Katman | Seçim | Gerekçe |
|---|---|---|
| **Birincil veritabanı** | **PostgreSQL 16+** | Güçlü FK/CHECK kısıtları, `JSONB` (esnek taktik/olay verisi), partial index, materialized view, `GENERATED` kolonlar, transaction bütünlüğü. Milyonlarca oyuncu/maç satırını taşır. |
| **Çalışma-anı durum motoru** | In-memory state (Rust/C#/C++ servis) + Postgres kalıcılık | Maç simülasyonu RAM'de döner; sonuçlar transaction ile yazılır. |
| **Analitik/validasyon** | Python (`socceraction`, `kloppy`, `mplsoccer`) + read-replica | xG/xT/Dixon-Coles kalibrasyonu (bkz. RESEARCH §5). |
| **Önbellek/sıralama** | Redis (opsiyonel) | Lig puan durumu, canlı maç state, draft lobi senkronizasyonu. |
| **Şema yönetimi** | Versiyonlu migration (Flyway / Alembic / sqlx-migrate) | Save-game uyumluluğu için şema versiyonu zorunlu. |

> **Not:** Şema saf SQL standardına yakın tutuldu; istenirse SQLite (tek oyunculu offline) veya MySQL'e taşınabilir. `JSONB` kullanılan yerler ayrıca işaretlendi.

---

## 1. Mimari Katmanlar (Layered Architecture)

```mermaid
flowchart TB
    subgraph PRES["6 — Sunum (Swappable)"]
        UI["2D Taktik Görünüm / Metin UI / (sonra 3D)"]
    end
    subgraph APP["5 — Uygulama / Oyun Akışı"]
        GM["Game Mode Orchestrator<br/>(Draft · Kariyer · Turnuva)"]
        SCHED["Fikstür & Takvim Motoru"]
        TXN["Transfer & Sözleşme Motoru"]
        DEV["Gelişim · Form · Moral · Sakatlık Motoru"]
    end
    subgraph SIM["4 — Simülasyon Çekirdeği (Headless Brain)"]
        ME["Match Engine<br/>Possession→Chance→xG-Shot→Goal"]
        DEC["İki Aşamalı Karar Modeli<br/>(Attempt → Execution)"]
        PER["Ajan-bazlı Algı (noisy perception)"]
    end
    subgraph DATA["1-3 — Veri Erişim & Domain Modeli"]
        REPO["Repository / ORM Katmanı"]
    end
    subgraph DB["0 — Kalıcılık"]
        PG[("PostgreSQL<br/>Şema bu dokümanda")]
        RDS[("Redis cache")]
    end

    UI --> GM
    GM --> SCHED & TXN & DEV
    SCHED --> ME
    ME --> DEC --> PER
    GM & SCHED & TXN & DEV & ME --> REPO
    REPO --> PG
    REPO --> RDS
```

**Kritik kural:** Match Engine (katman 4) veritabanına doğrudan yazmaz; maçı RAM'de simüle eder, **olay akışını (event stream)** üretir, Uygulama katmanı bu akışı transaction içinde DB'ye kalıcılaştırır. Böylece aynı motor "hızlı sim" (instant result) ile "canlı izlenen maç" için tek kod yolunu kullanır.

---

## 2. Üst Düzey Varlık-İlişki Haritası (ERD Overview)

```mermaid
erDiagram
    COUNTRY ||--o{ REGION : has
    COUNTRY ||--o{ COMPETITION : hosts
    REGION  ||--o{ CLUB : located_in
    COMPETITION ||--o{ COMPETITION_SEASON : "her sezon"
    COMPETITION_SEASON ||--o{ COMPETITION_ENTRY : "katılan takımlar"
    DIVISION_TIER ||--o{ COMPETITION : ranks

    CLUB ||--o{ CLUB_SEASON : "sezonluk durum"
    CLUB ||--|| STADIUM : owns
    CLUB ||--o{ CLUB_FACILITY : has
    CLUB_SEASON ||--o{ COMPETITION_ENTRY : registers
    CLUB ||--o{ CLUB_TACTIC : "taktik setleri"

    PERSON ||--o| PLAYER : "is_a"
    PERSON ||--o| STAFF : "is_a"
    PLAYER ||--|| PLAYER_ATTRIBUTES : has
    PLAYER ||--|| PLAYER_DYNAMIC_STATE : "form/moral/fitness"
    PLAYER ||--o{ PLAYER_POSITION : plays
    PLAYER ||--o{ CONTRACT : "under"
    CLUB   ||--o{ CONTRACT : "employs"

    CONTRACT ||--o{ CONTRACT_CLAUSE : "bonus/şartlar"
    PLAYER ||--o{ TRANSFER : "involved_in"
    CLUB   ||--o{ TRANSFER : "from/to"
    PLAYER ||--o{ LOAN_SPELL : "kiralık"

    COMPETITION_SEASON ||--o{ FIXTURE : schedules
    FIXTURE ||--|| MATCH_RESULT : produces
    MATCH_RESULT ||--o{ MATCH_EVENT : contains
    MATCH_RESULT ||--o{ MATCH_PLAYER_STAT : "per-player"
    FIXTURE ||--o{ MATCH_LINEUP : "11+yedek"

    SAVE_GAME ||--o{ GAME_MODE_INSTANCE : runs
    GAME_MODE_INSTANCE ||--o{ DRAFT_SESSION : "draft modu"
    GAME_MODE_INSTANCE ||--o{ CAREER_PROFILE : "kariyer modu"
    GAME_MODE_INSTANCE ||--o{ CUSTOM_TOURNAMENT : "turnuva modu"
```

> Aşağıdaki bölümler her tabloyu **kolon / tip / kısıt / FK** düzeyinde tanımlar.

---

## 3. Coğrafya & Rekabet Yapısı (Türkiye amatör liglerine kadar)

Türk futbol piramidi: Süper Lig → 1. Lig → 2. Lig → 3. Lig → **Bölgesel Amatör Lig (BAL)** → **Süper Amatör / Amatör (il bazlı)**. Bunu modellemek için lig "tier" (kademe) ve **coğrafi kapsam** (ülke/bölge/il) gerekir.

### 3.1 `country`
| Kolon | Tip | Kısıt | Açıklama |
|---|---|---|---|
| `country_id` | `SMALLINT` | **PK** | |
| `name` | `VARCHAR(80)` | NOT NULL, UNIQUE | "Türkiye" |
| `iso2` | `CHAR(2)` | UNIQUE | "TR" |
| `confederation` | `VARCHAR(20)` | | UEFA / CONMEBOL... |
| `flag_url` | `TEXT` | | bayrak görseli yolu |

### 3.2 `region` (bölge / il)
Amatör liglerin il bazlı olması için zorunlu.
| Kolon | Tip | Kısıt |
|---|---|---|
| `region_id` | `INT` | **PK** |
| `country_id` | `SMALLINT` | **FK → country** NOT NULL |
| `parent_region_id` | `INT` | **FK → region** (kendine, il→ilçe hiyerarşisi) NULL |
| `name` | `VARCHAR(80)` | NOT NULL — "İstanbul", "Kadıköy" |
| `type` | `VARCHAR(20)` | CHECK IN ('province','district','federation_zone') |

### 3.3 `division_tier` (kademe sözlüğü)
| Kolon | Tip | Kısıt | Örnek |
|---|---|---|---|
| `tier_id` | `SMALLINT` | **PK** | |
| `country_id` | `SMALLINT` | **FK → country** | |
| `level` | `SMALLINT` | NOT NULL | 1=Süper Lig … 6=BAL, 7=Amatör |
| `name` | `VARCHAR(60)` | NOT NULL | "Bölgesel Amatör Lig" |
| `is_professional` | `BOOLEAN` | NOT NULL DEFAULT true | amatörde `false` |

### 3.4 `competition` (lig / kupa / turnuva şablonu)
Lig, kupa ve özel turnuvaların **tanımı**. Sezon-bağımsız.
| Kolon | Tip | Kısıt | Açıklama |
|---|---|---|---|
| `competition_id` | `INT` | **PK** | |
| `country_id` | `SMALLINT` | **FK → country** NULL | uluslararası ise NULL |
| `region_id` | `INT` | **FK → region** NULL | amatör/il ligi ise dolu |
| `tier_id` | `SMALLINT` | **FK → division_tier** NULL | |
| `name` | `VARCHAR(120)` | NOT NULL | |
| `format` | `VARCHAR(20)` | CHECK IN ('league','cup','group_knockout','custom') | |
| `reputation` | `SMALLINT` | CHECK 0–10000 | lig itibarı (oyuncu cazibesi) |
| `promotion_slots` | `SMALLINT` | DEFAULT 0 | yükselme kontenjanı |
| `relegation_slots` | `SMALLINT` | DEFAULT 0 | düşme kontenjanı |
| `logo_url` | `TEXT` | | |

### 3.5 `competition_season` (bir sezonun örneği)
| Kolon | Tip | Kısıt |
|---|---|---|
| `season_id` | `BIGINT` | **PK** |
| `competition_id` | `INT` | **FK → competition** NOT NULL |
| `save_id` | `BIGINT` | **FK → save_game** NOT NULL |
| `season_label` | `VARCHAR(12)` | "2025/26" |
| `start_date` / `end_date` | `DATE` | |
| `status` | `VARCHAR(15)` | CHECK ('scheduled','in_progress','completed') |
| `champion_club_id` | `BIGINT` | **FK → club** NULL |

> **Neden `save_id` her dinamik tabloda var?** Her oyun-kaydı (save) kendi izole evrenidir: aynı oyuncu/kulüp şablonu farklı save'lerde farklı kariyer yaşar. Statik referans verisi (country, division_tier, base player şablonları) save'den bağımsızdır; dinamik durum (form, transfer, maç) `save_id` ile partition'lanır.

---

## 4. Kulüp Veritabanı

### 4.1 `club`
Statik/yarı-statik kulüp kimliği.
| Kolon | Tip | Kısıt | Açıklama |
|---|---|---|---|
| `club_id` | `BIGINT` | **PK** | |
| `name` | `VARCHAR(120)` | NOT NULL | |
| `short_name` | `VARCHAR(40)` | | "GS", "FB" |
| `founded_year` | `SMALLINT` | | |
| `country_id` | `SMALLINT` | **FK → country** NOT NULL | |
| `region_id` | `INT` | **FK → region** NULL | il/şehir |
| `stadium_id` | `BIGINT` | **FK → stadium** NULL | |
| `primary_color` / `secondary_color` | `CHAR(7)` | | hex |
| `logo_url` | `TEXT` | | kulüp arması yolu |
| `is_national_team` | `BOOLEAN` | DEFAULT false | milli takımları da tutar |

### 4.2 `stadium`
| Kolon | Tip | Kısıt |
|---|---|---|
| `stadium_id` | `BIGINT` | **PK** |
| `name` | `VARCHAR(120)` | NOT NULL |
| `capacity` | `INT` | CHECK ≥ 0 |
| `region_id` | `INT` | **FK → region** NULL |
| `pitch_length_m` / `pitch_width_m` | `SMALLINT` | saha boyutu (taktik etkisi) |
| `build_year` | `SMALLINT` | |

### 4.3 `club_season` — **sezonluk dinamik durum** (bütçe/itibar burada)
Bütçe ve itibar zamanla değiştiği için kulüp kimliğinden ayrılır.
| Kolon | Tip | Kısıt | Açıklama |
|---|---|---|---|
| `club_season_id` | `BIGINT` | **PK** | |
| `save_id` | `BIGINT` | **FK → save_game** NOT NULL | |
| `club_id` | `BIGINT` | **FK → club** NOT NULL | |
| `season_label` | `VARCHAR(12)` | NOT NULL | |
| `current_competition_id` | `INT` | **FK → competition** NULL | mevcut lig |
| `reputation` | `SMALLINT` | CHECK 0–10000 | itibar puanı |
| `transfer_budget` | `BIGINT` | NOT NULL DEFAULT 0 | kasada transfere ayrılan (kuruş/cent cinsinden `BIGINT`!) |
| `wage_budget_weekly` | `BIGINT` | NOT NULL DEFAULT 0 | haftalık maaş bütçesi |
| `balance` | `BIGINT` | NOT NULL | toplam nakit |
| `default_tactic_id` | `BIGINT` | **FK → club_tactic** NULL | |
| `manager_staff_id` | `BIGINT` | **FK → staff** NULL | menajer |
| | | **UNIQUE(save_id, club_id, season_label)** | |

> **Para neden `BIGINT` + kuruş?** Float ile para tutmak finansal hata üretir. Tüm parasal alanlar tam sayı **minor unit** (kuruş/cent) cinsindendir; UI'da bölünür.

### 4.4 `club_facility` (altyapı/tesis — gelişim hızını etkiler)
| Kolon | Tip | Kısıt |
|---|---|---|
| `facility_id` | `BIGINT` | **PK** |
| `club_id` | `BIGINT` | **FK → club** NOT NULL |
| `type` | `VARCHAR(20)` | CHECK ('training','youth_academy','medical','data_center') |
| `level` | `SMALLINT` | CHECK 1–20 |

### 4.5 `formation` (diziliş sözlüğü) ve `club_tactic`
Diziliş (4-3-3 vb.) bir **referans veri**, taktik ise kulübün o dizilişi nasıl uyguladığıdır.

`formation`
| Kolon | Tip | Kısıt | Açıklama |
|---|---|---|---|
| `formation_id` | `SMALLINT` | **PK** | |
| `code` | `VARCHAR(12)` | UNIQUE | "4-3-3", "4-2-3-1" |
| `slots` | `JSONB` | NOT NULL | 11 pozisyonun rol+koordinat şablonu |

`club_tactic`
| Kolon | Tip | Kısıt | Açıklama |
|---|---|---|---|
| `club_tactic_id` | `BIGINT` | **PK** | |
| `save_id` | `BIGINT` | **FK → save_game** NOT NULL | |
| `club_id` | `BIGINT` | **FK → club** NOT NULL | |
| `formation_id` | `SMALLINT` | **FK → formation** NOT NULL | |
| `name` | `VARCHAR(60)` | | "Yüksek Pres" |
| `mentality` | `VARCHAR(15)` | CHECK ('very_defensive'…'very_attacking') | |
| `tempo` / `width` / `pressing_intensity` / `defensive_line` | `SMALLINT` | CHECK 0–100 | sürekli taktik parametreleri |
| `instructions` | `JSONB` | | takım talimatları (offside tuzağı, kanat vurgusu…) |

`club_tactic_assignment` — hangi oyuncu hangi slotta + rolde
| Kolon | Tip | Kısıt |
|---|---|---|
| `assignment_id` | `BIGINT` | **PK** |
| `club_tactic_id` | `BIGINT` | **FK → club_tactic** NOT NULL |
| `slot_index` | `SMALLINT` | CHECK 0–10 (ilk 11) veya yedek için ≥11 |
| `player_id` | `BIGINT` | **FK → player** NOT NULL |
| `role` | `VARCHAR(30)` | "ball_playing_def", "inverted_winger" |
| `duty` | `VARCHAR(15)` | CHECK ('defend','support','attack') |

---

## 5. Oyuncu Veritabanı (çekirdek)

İnsan kimliği (`person`) ile oyuncu rolü (`player`) ayrılır — böylece bir kişi kariyeri boyunca oyuncu→antrenör olabilir, milli takım + kulüp ilişkileri temiz durur.

### 5.1 `person`
| Kolon | Tip | Kısıt |
|---|---|---|
| `person_id` | `BIGINT` | **PK** |
| `first_name` / `last_name` | `VARCHAR(60)` | NOT NULL |
| `known_as` | `VARCHAR(80)` | takma/sahne adı |
| `birth_date` | `DATE` | NOT NULL |
| `nationality_id` | `SMALLINT` | **FK → country** NOT NULL |
| `second_nationality_id` | `SMALLINT` | **FK → country** NULL |
| `birth_region_id` | `INT` | **FK → region** NULL |
| `photo_url` | `TEXT` | oyuncu fotoğrafı yolu |
| `height_cm` / `weight_kg` | `SMALLINT` | |
| `preferred_foot` | `VARCHAR(5)` | CHECK ('left','right','both') |

> **Yaş** ayrı kolon DEĞİL: `birth_date` + oyun-içi tarihten **türetilir** (`GENERATED` view veya hesap). Böylece oyun ilerledikçe yaş otomatik artar, veri tutarsızlığı olmaz.

### 5.2 `player` (oyuncu rolü + sözleşme-üstü statik nitelikler)
| Kolon | Tip | Kısıt | Açıklama |
|---|---|---|---|
| `player_id` | `BIGINT` | **PK**, **FK → person** | person_id ile 1:1 |
| `save_id` | `BIGINT` | **FK → save_game** NOT NULL | |
| `current_overall` | `SMALLINT` | CHECK **1–99** | Genel Reyting (türetilmiş, cache'lenir) |
| `potential` | `SMALLINT` | CHECK **1–99** | Potansiyel tavan |
| `potential_is_hidden` | `BOOLEAN` | DEFAULT true | scout görene kadar gizli (FM tarzı) |
| `consistency` | `SMALLINT` | CHECK 1–99 | performans **varyansını** etkiler (peak'i değil) |
| `injury_proneness` | `SMALLINT` | CHECK 1–99 | sakatlanma eğilimi |
| `dirtiness` | `SMALLINT` | CHECK 1–99 | sert oyun / kart eğilimi |
| `reputation` | `SMALLINT` | CHECK 0–10000 | yetenekten bağımsız şöhret |
| `value` | `BIGINT` | hesaplanan piyasa değeri (minor unit) |
| `current_club_id` | `BIGINT` | **FK → club** NULL | NULL = serbest oyuncu |
| `status` | `VARCHAR(15)` | CHECK ('active','retired','injured_long','on_loan') | |

> `current_overall` ve `value` **türetilmiş** değerlerdir (alt niteliklerden + pozisyon ağırlıklarından hesaplanır), ama sorgu performansı için cache'lenir; her nitelik değişiminde trigger/serviste yeniden hesaplanır.

### 5.3 `player_attributes` — Alt Nitelikler (1–99)
İstenen 6 grup: Hız, Şut, Pas, Defans, Fizik, Mental. Bunları FM-tarzı **granüler** alt-niteliklere açıyoruz ki Overall hesabı ve maç motoru zengin olsun. Tüm değerler `SMALLINT CHECK BETWEEN 1 AND 99`.

| Grup | Kolonlar |
|---|---|
| **Hız (Pace)** | `acceleration`, `sprint_speed` |
| **Şut (Shooting)** | `finishing`, `shot_power`, `long_shots`, `penalties`, `volleys` |
| **Pas (Passing)** | `short_passing`, `long_passing`, `vision`, `crossing`, `curve` |
| **Dribbling/Teknik** | `dribbling`, `ball_control`, `agility`, `balance`, `first_touch` |
| **Defans (Defending)** | `marking`, `standing_tackle`, `sliding_tackle`, `interceptions`, `heading` |
| **Fizik (Physical)** | `strength`, `stamina`, `jumping`, `aggression`, `natural_fitness` |
| **Mental** | `positioning`, `composure`, `work_rate_att`, `work_rate_def`, `decisions`, `anticipation`, `concentration`, `leadership`, `flair`, `teamwork` |
| **Kaleci (GK)** | `gk_diving`, `gk_handling`, `gk_kicking`, `gk_reflexes`, `gk_positioning`, `gk_one_on_one` |

Şema:
| Kolon | Tip | Kısıt |
|---|---|---|
| `player_id` | `BIGINT` | **PK**, **FK → player** (1:1) |
| `<her nitelik>` | `SMALLINT` | CHECK 1–99 |
| `updated_at` | `TIMESTAMP` | son gelişim/düşüş zamanı |

> **Neden tek geniş tablo (EAV değil)?** 40+ nitelik sabit ve her oyuncuda var; geniş tablo sorgu/hesap için EAV'den çok daha hızlıdır ve CHECK kısıtı kolon başına uygulanabilir. Pozisyon-ağırlıklı Overall hesabı (RESEARCH §3D) bu kolonların üzerinde tanımlı bir fonksiyonla yapılır.

### 5.4 `player_position` (çok pozisyonluluk + yetkinlik)
| Kolon | Tip | Kısıt |
|---|---|---|
| `player_id` | `BIGINT` | **FK → player** NOT NULL |
| `position_code` | `VARCHAR(4)` | CHECK ('GK','CB','LB','RB','DM','CM','AM','LW','RW','ST'...) |
| `proficiency` | `SMALLINT` | CHECK 1–99 (o pozisyondaki uyum) |
| | | **PK(player_id, position_code)** |

### 5.5 `player_dynamic_state` — **Form / Moral / Fitness (canlı durum)**
Bu tablo oyunun "nabzı"dır; sık güncellenir. Statik nitelikten ayrı tutulur (RESEARCH §2/§3E: dramı gizli global çarpanla değil, **incelenebilir per-entity state** ile üretiriz).
| Kolon | Tip | Kısıt | Açıklama |
|---|---|---|---|
| `player_id` | `BIGINT` | **PK**, **FK → player** | |
| `save_id` | `BIGINT` | **FK → save_game** NOT NULL | |
| `form` | `SMALLINT` | CHECK -100…+100 | son maçların performans eğilimi |
| `morale` | `SMALLINT` | CHECK -100…+100 | moral seviyesi |
| `match_sharpness` | `SMALLINT` | CHECK 0–100 | maç keskinliği (antrenman/maç eksikliği) |
| `condition` | `SMALLINT` | CHECK 0–100 | anlık fiziksel kondisyon (yorgunluk) |
| `fatigue_accumulated` | `SMALLINT` | CHECK 0–100 | birikmiş yorgunluk |
| `happiness_club` | `SMALLINT` | CHECK -100…+100 | kulüpten memnuniyet |
| `happiness_playtime` | `SMALLINT` | CHECK -100…+100 | süre memnuniyeti |
| `last_updated` | `TIMESTAMP` | | |

### 5.6 `player_attribute_history` — gelişim/düşüş izi
Formdan düşme ve gelişimi **denetlenebilir** kılmak için (asla gizli çarpan değil).
| Kolon | Tip | Kısıt |
|---|---|---|
| `history_id` | `BIGINT` | **PK** |
| `save_id` | `BIGINT` | **FK → save_game** NOT NULL |
| `player_id` | `BIGINT` | **FK → player** NOT NULL |
| `game_date` | `DATE` | NOT NULL |
| `attribute_name` | `VARCHAR(30)` | NOT NULL |
| `old_value` / `new_value` | `SMALLINT` | |
| `reason` | `VARCHAR(30)` | CHECK ('training','match_growth','aging_decline','injury','form_swing') |

---

## 6. Sözleşmeler, Maaş, Bonservis, Serbest Kalma Bedeli

İstenen tüm finansal alanlar burada modellenir. Sözleşme **oyuncu ↔ kulüp** ilişkisinin zaman-sınırlı halidir.

### 6.1 `contract`
| Kolon | Tip | Kısıt | Açıklama |
|---|---|---|---|
| `contract_id` | `BIGINT` | **PK** | |
| `save_id` | `BIGINT` | **FK → save_game** NOT NULL | |
| `player_id` | `BIGINT` | **FK → player** NOT NULL | |
| `club_id` | `BIGINT` | **FK → club** NOT NULL | |
| `start_date` | `DATE` | NOT NULL | |
| `end_date` | `DATE` | NOT NULL | sözleşme bitişi |
| `weekly_wage` | `BIGINT` | NOT NULL | **Mevcut Maaş** (minor unit/hafta) |
| `signing_bonus` | `BIGINT` | DEFAULT 0 | imza bonusu |
| `release_clause` | `BIGINT` | NULL | **Serbest Kalma Bedeli** (NULL = yok) |
| `transfer_value_estimate` | `BIGINT` | | **Bonservis Bedeli** (piyasa tahmini, pazarlık tabanı) |
| `squad_status` | `VARCHAR(20)` | CHECK ('key_player','first_team','rotation','prospect','surplus') | |
| `is_active` | `BOOLEAN` | DEFAULT true | feshte/transferde false |
| | | **UNIQUE(player_id, club_id, start_date)** | |
| | | partial index: `WHERE is_active` | aktif sözleşme tekliği |

> **Bonservis vs Serbest Kalma farkı:**
> - `release_clause` (serbest kalma) = sözleşmede yazılı, alıcı kulüp bu bedeli **öderse pazarlık olmadan** oyuncuyla görüşme hakkı kazanır.
> - `transfer_value_estimate` (bonservis) = sistemin hesapladığı **pazarlık başlangıç değeri**; gerçek satış fiyatı `transfer` tablosunda pazarlıkla belirlenir.

### 6.2 `contract_clause` (performans bonusları & şartlar)
| Kolon | Tip | Kısıt | Açıklama |
|---|---|---|---|
| `clause_id` | `BIGINT` | **PK** | |
| `contract_id` | `BIGINT` | **FK → contract** NOT NULL | |
| `type` | `VARCHAR(30)` | CHECK ('appearance_fee','goal_bonus','clean_sheet','promotion','sell_on_pct','loyalty') | |
| `threshold` | `INT` | NULL | tetikleyici (örn. 10 gol) |
| `amount` | `BIGINT` | NULL | tutar |
| `percentage` | `NUMERIC(5,2)` | NULL | sell-on % gibi |

---

## 7. Transfer & Kiralık Yönetimi (senaryolar dahil)

Bu, kuralın özellikle istediği kısım: **bir oyuncunun transfer edilmesi / kiralık gönderilmesi / formdan düşmesi DB'de tam olarak nasıl yönetilir.**

### 7.1 `transfer_window` (transfer dönemi)
| Kolon | Tip | Kısıt |
|---|---|---|
| `window_id` | `BIGINT` | **PK** |
| `save_id` | `BIGINT` | **FK → save_game** |
| `country_id` | `SMALLINT` | **FK → country** NULL (global ise NULL) |
| `opens_on` / `closes_on` | `DATE` | NOT NULL |
| `type` | `VARCHAR(10)` | CHECK ('summer','winter') |

### 7.2 `transfer_negotiation` (pazarlık süreci — durum makinesi)
Transfer anlık değil, çok adımlı bir süreçtir. Bunu bir **state machine** olarak modelliyoruz.
| Kolon | Tip | Kısıt | Açıklama |
|---|---|---|---|
| `negotiation_id` | `BIGINT` | **PK** | |
| `save_id` | `BIGINT` | **FK → save_game** NOT NULL | |
| `player_id` | `BIGINT` | **FK → player** NOT NULL | |
| `from_club_id` | `BIGINT` | **FK → club** NULL | NULL = serbest oyuncu |
| `to_club_id` | `BIGINT` | **FK → club** NOT NULL | |
| `type` | `VARCHAR(12)` | CHECK ('permanent','loan','loan_to_buy','free') | |
| `status` | `VARCHAR(20)` | CHECK ('proposed','club_negotiating','club_agreed','player_negotiating','player_agreed','medical','completed','rejected','withdrawn','expired') | |
| `offered_fee` | `BIGINT` | NULL | teklif edilen bonservis |
| `agreed_fee` | `BIGINT` | NULL | anlaşılan bedel |
| `offered_wage` | `BIGINT` | NULL | oyuncuya teklif maaş |
| `clause_proposal` | `JSONB` | NULL | sell-on, taksit, bonuslar |
| `deadline` | `DATE` | | teklifin geçerlilik sonu |
| `created_at` / `updated_at` | `TIMESTAMP` | | |

```mermaid
stateDiagram-v2
    [*] --> proposed
    proposed --> club_negotiating: karşı teklif
    club_negotiating --> club_agreed: bedel kabul
    club_negotiating --> rejected
    club_agreed --> player_negotiating: oyuncuya görüşme
    player_negotiating --> player_agreed: maaş kabul
    player_agreed --> medical: sağlık kontrolü
    medical --> completed: TRANSFER tablosuna yazılır
    medical --> rejected: sağlıktan kaldı
    proposed --> expired: deadline geçti
    club_negotiating --> withdrawn
```

### 7.3 `transfer` (tamamlanmış transfer kaydı — değişmez tarihçe)
Pazarlık `completed` olunca buraya **immutable** bir satır yazılır.
| Kolon | Tip | Kısıt | Açıklama |
|---|---|---|---|
| `transfer_id` | `BIGINT` | **PK** | |
| `save_id` | `BIGINT` | **FK → save_game** NOT NULL | |
| `negotiation_id` | `BIGINT` | **FK → transfer_negotiation** NULL | kaynağı |
| `player_id` | `BIGINT` | **FK → player** NOT NULL | |
| `from_club_id` | `BIGINT` | **FK → club** NULL | |
| `to_club_id` | `BIGINT` | **FK → club** NOT NULL | |
| `transfer_date` | `DATE` | NOT NULL | |
| `type` | `VARCHAR(12)` | CHECK ('permanent','loan','free','loan_to_buy') | |
| `fee` | `BIGINT` | NOT NULL DEFAULT 0 | ödenen bonservis |
| `wage_at_transfer` | `BIGINT` | | |
| `installments` | `JSONB` | NULL | taksit planı |

> **Kalıcı transfer atomik işlemi (transaction içinde):**
> 1. `transfer` satırı eklenir.
> 2. Eski `contract.is_active = false` (fesih).
> 3. Yeni `contract` satırı (yeni kulüp, yeni maaş/şartlar) eklenir.
> 4. `player.current_club_id = to_club_id`, `player.status = 'active'`.
> 5. `club_season.balance`/`transfer_budget` her iki kulüpte güncellenir (bonservis + maaş yükü).
> 6. `club_tactic_assignment`'tan eski takımda varsa kaldırılır.
> 7. Varsa `sell_on_pct` clause'u önceki kulübe ödeme tetikler.
> Hepsi tek transaction; herhangi biri başarısızsa rollback → tutarlılık garanti.

### 7.4 `loan_spell` (kiralık dönemi — kiralık göndermenin tam modeli)
Kiralıkta oyuncu **iki kulübe** bağlıdır: sahip (parent) ve kiralayan (loan). Bu yüzden ayrı tablo.
| Kolon | Tip | Kısıt | Açıklama |
|---|---|---|---|
| `loan_id` | `BIGINT` | **PK** | |
| `save_id` | `BIGINT` | **FK → save_game** NOT NULL | |
| `player_id` | `BIGINT` | **FK → player** NOT NULL | |
| `parent_club_id` | `BIGINT` | **FK → club** NOT NULL | sahip kulüp |
| `loan_club_id` | `BIGINT` | **FK → club** NOT NULL | kiralayan kulüp |
| `start_date` / `end_date` | `DATE` | NOT NULL | |
| `wage_split_pct` | `NUMERIC(5,2)` | maaşın % kaçını kiralayan öder | |
| `loan_fee` | `BIGINT` | DEFAULT 0 | kiralama ücreti |
| `option_to_buy` | `BIGINT` | NULL | satın alma opsiyon bedeli |
| `mandatory_buy` | `BOOLEAN` | DEFAULT false | zorunlu satın alma |
| `recall_allowed` | `BOOLEAN` | DEFAULT true | geri çağırma hakkı |
| `status` | `VARCHAR(12)` | CHECK ('active','completed','recalled','converted') | |

> **Kiralık gönderme senaryosu (transaction):**
> 1. `loan_spell` satırı (`status='active'`) eklenir.
> 2. `player.current_club_id` **değişmez** (sahibi parent kalır) ama `player.status = 'on_loan'`.
> 3. Maaş `wage_split_pct`'e göre iki `club_season.wage_budget` arasında bölünür.
> 4. Oyuncu artık `loan_club`'ın `club_tactic_assignment`'ında oynayabilir; raporlama "etkin kulüp" olarak loan_club'ı gösterir.
> 5. Kiralık bitince (`end_date` veya `recall`): `status` güncellenir, oyuncu parent kadrosuna döner, maaş yükü tekrar parent'a geçer.
> 6. `mandatory_buy=true` veya opsiyon kullanılırsa → `status='converted'` + 7.3'teki kalıcı transfer akışı tetiklenir.
>
> **"Etkin kulüp" sorgusu** bir view ile çözülür: `COALESCE(active_loan.loan_club_id, player.current_club_id)`.

### 7.5 Formdan Düşme Senaryosu (kuralın sorduğu)
Form **gizli çarpan değildir**; izlenebilir state üzerinden işler:
1. Maç sonrası her oyuncuya `match_player_stat` ile bir **performans puanı** (rating) yazılır.
2. `player_dynamic_state.form` son N maçın rating'lerinin yumuşatılmış (EWMA) fonksiyonu olarak güncellenir — bu güncelleme `player_attribute_history`'ye `reason='form_swing'` ile loglanır.
3. Düşük `form` + düşük `morale` + yüksek `fatigue_accumulated`, maç motorunda **execution-stage** olasılıklarını düşürür (RESEARCH §3B). Yani form, statik niteliği bozmaz; sadece o niteliğin maçtaki **gerçekleşme olasılığını** ve varyansını (`consistency` ile birlikte) etkiler.
4. Uzun süreli düşük form, `aging_decline` değil ama geçici bir `current_overall` cache düşüşü olarak yansıtılabilir; kalıcı nitelik düşüşü yalnızca yaşlanma/sakatlıkla olur.

> Bu sayede kullanıcı "neden formdan düştü?" diye sorduğunda sistem **denetlenebilir** cevap verir: son maç rating'leri, moral olayları, yorgunluk — hepsi tabloda.

---

## 8. Sakatlık, Ceza, Antrenman, Altyapı

### 8.1 `injury`
| Kolon | Tip | Kısıt |
|---|---|---|
| `injury_id` | `BIGINT` | **PK** |
| `save_id` / `player_id` | `BIGINT` | **FK** NOT NULL |
| `type` | `VARCHAR(40)` | "hamstring strain" |
| `severity` | `VARCHAR(10)` | CHECK ('minor','moderate','severe','career') |
| `start_date` | `DATE` | NOT NULL |
| `expected_return` | `DATE` | |
| `actual_return` | `DATE` | NULL |
| `occurred_in_match_id` | `BIGINT` | **FK → match_result** NULL |

### 8.2 `suspension`
| Kolon | Tip | Kısıt |
|---|---|---|
| `suspension_id` | `BIGINT` | **PK** |
| `player_id` | `BIGINT` | **FK** NOT NULL |
| `competition_id` | `INT` | **FK → competition** (ceza lige özel) |
| `reason` | `VARCHAR(20)` | CHECK ('red_card','accumulation','misconduct') |
| `matches_banned` | `SMALLINT` | |
| `matches_served` | `SMALLINT` | DEFAULT 0 |

### 8.3 `training_plan` & `youth_intake`
- `training_plan`: kulüp/oyuncu odak alanı; `player_attribute_history`'ye `reason='training'` ile gelişim yazar. Gelişim hızı `club_facility(level)` + `player.potential` + yaş eğrisi fonksiyonudur.
- `youth_intake`: altyapıdan gelen yeni `person`+`player` partileri (her sezon üretilir; `club_facility('youth_academy').level` kaliteyi belirler).

---

## 9. Personel (Menajer / Antrenör) — Kariyer modunun temeli

### 9.1 `staff`
| Kolon | Tip | Kısıt |
|---|---|---|
| `staff_id` | `BIGINT` | **PK**, **FK → person** |
| `save_id` | `BIGINT` | **FK → save_game** NOT NULL |
| `role` | `VARCHAR(20)` | CHECK ('manager','assistant','coach','scout','physio','director') |
| `current_club_id` | `BIGINT` | **FK → club** NULL |
| `tactical_skill` / `man_management` / `judging_ability` / `judging_potential` | `SMALLINT` | CHECK 1–99 |
| `is_human_controlled` | `BOOLEAN` | DEFAULT false | **oyuncunun kontrol ettiği menajer** |

---

## 10. Maç & Fikstür Katmanı

Match Engine (RESEARCH §3) olay akışı üretir; bu tablolar onu kalıcılaştırır.

### 10.1 `competition_entry` (hangi takım hangi sezona kayıtlı)
| Kolon | Tip | Kısıt |
|---|---|---|
| `entry_id` | `BIGINT` | **PK** |
| `season_id` | `BIGINT` | **FK → competition_season** NOT NULL |
| `club_id` | `BIGINT` | **FK → club** NOT NULL |
| `group_label` | `VARCHAR(10)` | NULL (grup aşaması için "A","B") |
| | | **UNIQUE(season_id, club_id)** |

### 10.2 `fixture` (planlanmış maç)
| Kolon | Tip | Kısıt |
|---|---|---|
| `fixture_id` | `BIGINT` | **PK** |
| `save_id` | `BIGINT` | **FK → save_game** NOT NULL |
| `season_id` | `BIGINT` | **FK → competition_season** NOT NULL |
| `stage_id` | `BIGINT` | **FK → competition_stage** NULL |
| `round` | `SMALLINT` | hafta/tur |
| `home_club_id` / `away_club_id` | `BIGINT` | **FK → club** NOT NULL |
| `scheduled_date` | `DATE` | NOT NULL |
| `stadium_id` | `BIGINT` | **FK → stadium** NULL |
| `status` | `VARCHAR(12)` | CHECK ('scheduled','live','played','postponed') |
| | | CHECK(home_club_id <> away_club_id) |

### 10.3 `competition_stage` (grup / eleme yapısı — turnuva & kupa için)
| Kolon | Tip | Kısıt |
|---|---|---|
| `stage_id` | `BIGINT` | **PK** |
| `season_id` | `BIGINT` | **FK → competition_season** NOT NULL |
| `name` | `VARCHAR(40)` | "Group Stage","Round of 16","Final" |
| `order_index` | `SMALLINT` | sıralama |
| `type` | `VARCHAR(15)` | CHECK ('round_robin','single_elim','double_elim','two_legged') |
| `leg` | `SMALLINT` | NULL (çift maç için 1/2) |

### 10.4 `match_result`
| Kolon | Tip | Kısıt |
|---|---|---|
| `match_id` | `BIGINT` | **PK**, **FK → fixture** (1:1) |
| `home_goals` / `away_goals` | `SMALLINT` | NOT NULL DEFAULT 0 |
| `home_xg` / `away_xg` | `NUMERIC(4,2)` | beklenen gol (validasyon için) |
| `home_shots` / `away_shots` | `SMALLINT` | |
| `possession_home_pct` | `SMALLINT` | CHECK 0–100 |
| `attendance` | `INT` | |
| `extra_time` / `penalties` | `BOOLEAN` | |
| `pen_home` / `pen_away` | `SMALLINT` | NULL |
| `seed` | `BIGINT` | **deterministik tekrar için RNG tohumu** |

> `seed` kolonu sayesinde bir maç **bire bir yeniden oynatılabilir** (debugging + "highlight" yeniden üretimi). Determinizm, validasyon disiplininin (RESEARCH §3F) gereği.

### 10.5 `match_event` (olay akışı — pas, şut, gol, faul...)
| Kolon | Tip | Kısıt |
|---|---|---|
| `event_id` | `BIGINT` | **PK** |
| `match_id` | `BIGINT` | **FK → match_result** NOT NULL |
| `minute` | `SMALLINT` | |
| `second` | `SMALLINT` | |
| `team_club_id` | `BIGINT` | **FK → club** |
| `player_id` | `BIGINT` | **FK → player** NULL |
| `secondary_player_id` | `BIGINT` | **FK → player** NULL (asist/faul yapılan) |
| `event_type` | `VARCHAR(20)` | CHECK ('pass','shot','goal','tackle','foul','card','sub','injury','offside','corner') |
| `x` / `y` | `SMALLINT` | saha koordinatı (0–100 normalize) |
| `xg` | `NUMERIC(4,3)` | şut olayları için |
| `outcome` | `VARCHAR(15)` | 'success'/'fail'/'blocked'... |
| `detail` | `JSONB` | olaya özel ek veri |

### 10.6 `match_lineup` & `match_player_stat`
`match_lineup`
| Kolon | Tip | Kısıt |
|---|---|---|
| `lineup_id` | `BIGINT` | **PK** |
| `match_id` | `BIGINT` | **FK → match_result** |
| `club_id` | `BIGINT` | **FK → club** |
| `player_id` | `BIGINT` | **FK → player** |
| `is_starter` | `BOOLEAN` | |
| `position_code` | `VARCHAR(4)` | |
| `minute_on` / `minute_off` | `SMALLINT` | NULL |

`match_player_stat` (form motorunu besler)
| Kolon | Tip | Kısıt |
|---|---|---|
| `match_id`+`player_id` | | **PK (composite)**, **FK** |
| `rating` | `NUMERIC(3,1)` | CHECK 0.0–10.0 — **form hesabının girdisi** |
| `goals` / `assists` / `shots` / `passes` / `passes_completed` | `SMALLINT` | |
| `tackles` / `interceptions` / `xg` / `xa` | sayısal | |
| `distance_covered_km` | `NUMERIC(4,2)` | |
| `yellow` / `red` | `BOOLEAN` | |

### 10.7 `standings` (puan durumu — materialized veya türetilmiş)
| Kolon | Tip | Kısıt |
|---|---|---|
| `season_id`+`club_id` | | **PK (composite)** |
| `played`/`won`/`drawn`/`lost` | `SMALLINT` | |
| `goals_for`/`goals_against` | `SMALLINT` | |
| `points` | `SMALLINT` | |
| `rank` | `SMALLINT` | |

> Puan durumu maç sonuçlarından **türetilebilir** ama performans için materialized table olarak tutulur; her maç sonrası transaction içinde güncellenir.

---

## 11. Oyun Modları & Save Mimarisi

Tüm modlar tek bir `save_game` çatısı altında izole evrenlerdir. `GAME_MODE_INSTANCE` polimorfik üst tablodur; her mod kendi alt tablosuna detayını yazar.

### 11.1 `save_game`
| Kolon | Tip | Kısıt |
|---|---|---|
| `save_id` | `BIGINT` | **PK** |
| `name` | `VARCHAR(120)` | |
| `created_at` | `TIMESTAMP` | |
| `game_date` | `DATE` | **oyun-içi şu anki tarih** (yaş/sözleşme hesabı buna bağlı) |
| `schema_version` | `INT` | migration uyumu |
| `mode` | `VARCHAR(15)` | CHECK ('draft','career','tournament') |

### 11.2 `game_mode_instance` (polimorfik)
| Kolon | Tip | Kısıt |
|---|---|---|
| `instance_id` | `BIGINT` | **PK** |
| `save_id` | `BIGINT` | **FK → save_game** NOT NULL |
| `mode_type` | `VARCHAR(15)` | CHECK ('draft','career','tournament') |
| `status` | `VARCHAR(12)` | CHECK ('setup','running','finished') |
| `config` | `JSONB` | moda özel ayarlar |

---

### 11.3 Modül A — **Draft Modu**

Oyuncular bir havuzdan sırayla seçilir (fantasy draft).

`draft_session`
| Kolon | Tip | Kısıt |
|---|---|---|
| `draft_id` | `BIGINT` | **PK** |
| `instance_id` | `BIGINT` | **FK → game_mode_instance** NOT NULL |
| `type` | `VARCHAR(12)` | CHECK ('snake','linear','auction') |
| `total_rounds` | `SMALLINT` | |
| `current_pick` | `INT` | sıradaki seçim no |
| `pool_filter` | `JSONB` | hangi oyuncular havuzda (lig/overall aralığı) |

`draft_participant`
| Kolon | Tip | Kısıt |
|---|---|---|
| `participant_id` | `BIGINT` | **PK** |
| `draft_id` | `BIGINT` | **FK → draft_session** |
| `controller` | `VARCHAR(8)` | CHECK ('human','ai') |
| `assigned_club_id` | `BIGINT` | **FK → club** NULL (draft sonu oluşturulan takım) |
| `draft_order` | `SMALLINT` | |
| `budget` | `BIGINT` | (auction draft için) |

`draft_pick`
| Kolon | Tip | Kısıt |
|---|---|---|
| `pick_id` | `BIGINT` | **PK** |
| `draft_id` | `BIGINT` | **FK → draft_session** |
| `round` / `pick_number` | `SMALLINT` | |
| `participant_id` | `BIGINT` | **FK → draft_participant** |
| `player_id` | `BIGINT` | **FK → player** NOT NULL |
| `bid_amount` | `BIGINT` | NULL (auction) |
| | | **UNIQUE(draft_id, player_id)** — bir oyuncu iki kez seçilemez |

> Draft bitince her `draft_participant` için sentetik `club` + `contract` satırları üretilir ve isteğe bağlı bir `competition_season`'a (örn. mini lig) kaydedilir → aynı maç motoru kullanılır.

---

### 11.4 Modül B — **FC26-Tarzı Derin Kariyer Modu**

İnsan oyuncu bir menajerdir; sezonlar boyu ilerler, hedefler/board ile uğraşır.

`career_profile`
| Kolon | Tip | Kısıt |
|---|---|---|
| `career_id` | `BIGINT` | **PK** |
| `instance_id` | `BIGINT` | **FK → game_mode_instance** NOT NULL |
| `manager_staff_id` | `BIGINT` | **FK → staff** NOT NULL (`is_human_controlled=true`) |
| `current_club_id` | `BIGINT` | **FK → club** NULL |
| `start_season` | `VARCHAR(12)` | |
| `reputation` | `SMALLINT` | menajer itibarı |

`career_season_objective` (board hedefleri)
| Kolon | Tip | Kısıt |
|---|---|---|
| `objective_id` | `BIGINT` | **PK** |
| `career_id` | `BIGINT` | **FK → career_profile** |
| `season_label` | `VARCHAR(12)` | |
| `type` | `VARCHAR(20)` | CHECK ('league_position','cup_run','avoid_relegation','financial','youth_development') |
| `target_value` | `INT` | |
| `status` | `VARCHAR(12)` | CHECK ('ongoing','met','failed') |

`career_event` (kariyer tarihçesi: işe alım, kovulma, ödül)
| Kolon | Tip | Kısıt |
|---|---|---|
| `event_id` | `BIGINT` | **PK** |
| `career_id` | `BIGINT` | **FK → career_profile** |
| `game_date` | `DATE` | |
| `type` | `VARCHAR(20)` | CHECK ('hired','sacked','contract_renewed','trophy_won','board_confidence') |
| `detail` | `JSONB` | |

`board_confidence`
| Kolon | Tip | Kısıt |
|---|---|---|
| `career_id`+`season_label` | | **PK** |
| `fans` / `board` / `players` / `finances` | `SMALLINT` | CHECK -100…100 |

> Kariyer modu mevcut tüm tabloları (transfer, kiralık, antrenman, maç) **olduğu gibi** kullanır — ek bir veri evreni gerektirmez; sadece insan-kontrollü menajer + hedef/board katmanı ekler. Bu, "ayrı mock kurma" yasağına uygun: tek gerçek dünya, üstüne mod-katmanı.

---

### 11.5 Modül C — **Custom Turnuva (örn. Dünya Kupası)**

Kullanıcının seçtiği takımlarla (kulüp veya milli) özel format turnuva.

`custom_tournament`
| Kolon | Tip | Kısıt |
|---|---|---|
| `tournament_id` | `BIGINT` | **PK** |
| `instance_id` | `BIGINT` | **FK → game_mode_instance** NOT NULL |
| `name` | `VARCHAR(120)` | "Dünya Kupası 2026" |
| `format` | `VARCHAR(20)` | CHECK ('groups_then_knockout','league','knockout_only','swiss') |
| `team_count` | `SMALLINT` | |
| `group_count` | `SMALLINT` | NULL |
| `teams_per_group` | `SMALLINT` | NULL |
| `advance_per_group` | `SMALLINT` | NULL |
| `legs` | `SMALLINT` | tek/çift maç |
| `seeding_rule` | `VARCHAR(20)` | CHECK ('reputation','random','manual','pot_based') |

`tournament_team`
| Kolon | Tip | Kısıt |
|---|---|---|
| `tt_id` | `BIGINT` | **PK** |
| `tournament_id` | `BIGINT` | **FK → custom_tournament** |
| `club_id` | `BIGINT` | **FK → club** NOT NULL (milli takım da `club`'tır, `is_national_team=true`) |
| `pot` / `seed` | `SMALLINT` | NULL |
| `group_label` | `VARCHAR(10)` | NULL |

> Turnuva, bir `competition` + `competition_season` + `competition_stage` üreterek **standart fikstür/maç tablolarını** kullanır. Yani "Dünya Kupası" özel bir mod arayüzüdür ama altında lig/kupa ile aynı maç motoru ve aynı tablolar çalışır → kod tekrarı yok, mock yok.

---

## 12. Bütünlük, Performans ve Ölçeklenebilirlik Kararları

| Konu | Karar | Gerekçe |
|---|---|---|
| **Para** | Tüm tutarlar `BIGINT` minor unit | Float yuvarlama hatası finansal tutarsızlık yapar |
| **Yaş** | `birth_date` + `save_game.game_date`'ten türetilir | Çift veri/tutarsızlık önlenir |
| **Overall (1–99)** | Alt niteliklerden **türetilir**, `player.current_overall`'da cache'lenir | Sorgu hızı + tek doğruluk kaynağı (alt nitelikler) |
| **save izolasyonu** | Her dinamik tabloda `save_id` + composite/partition index | Save'ler birbirini etkilemez; büyük save'lerde partition mümkün |
| **Referans verisi** | `country`, `division_tier`, `formation`, base `person` şablonları save-bağımsız, salt-okunur | Disk/bellek tasarrufu; tüm save'ler paylaşır |
| **Transfer/maç tarihçesi** | Immutable append-only tablolar | Denetlenebilirlik (RESEARCH §2: gizli mekanik yok) |
| **Form/Moral** | Ayrı `player_dynamic_state` tablosu, sık güncellenir | Geniş statik tabloyu şişirmeden hot-path güncelleme |
| **Maç determinizmi** | `match_result.seed` ile RNG tohumu saklanır | Tekrar oynatma + validasyon |
| **Büyük tablolar** (`match_event` milyonlarca satır) | `save_id`/`season_id`'e göre partition + BRIN index (`minute`/`scheduled_date`) | Amatör liglere kadar inen geniş veri hacmini taşır |
| **Esnek alanlar** | Sadece gerçekten şema-dışı veride `JSONB` (taktik talimat, clause detayı, mod config) | Çekirdek ilişkiler katı FK; esneklik gerektiğinde JSONB |

### 12.1 Kritik Index Önerileri
```sql
-- Aktif sözleşme tekliği & hızlı kadro sorgusu
CREATE UNIQUE INDEX ux_contract_active ON contract(player_id) WHERE is_active;
CREATE INDEX ix_contract_club ON contract(save_id, club_id) WHERE is_active;

-- Etkin kulüp (kiralık dahil) hızlı çözümü
CREATE INDEX ix_loan_active ON loan_spell(save_id, player_id) WHERE status='active';

-- Form motoru: son N maç rating'i
CREATE INDEX ix_mps_player_recent ON match_player_stat(player_id, match_id DESC);

-- Maç olay akışı zaman bazlı
CREATE INDEX brin_event_minute ON match_event USING BRIN(minute);

-- Transfer pazarlık durum makinesi
CREATE INDEX ix_negotiation_status ON transfer_negotiation(save_id, status) WHERE status NOT IN ('completed','rejected','expired','withdrawn');

-- Oyuncu arama (overall/yaş/pozisyon filtreleri)
CREATE INDEX ix_player_search ON player(save_id, current_overall DESC, current_club_id);
```

### 12.2 "Etkin Kulüp" View örneği (kiralık mantığını tek yerde toplar)
```sql
CREATE VIEW v_player_effective_club AS
SELECT p.player_id,
       p.current_club_id              AS owning_club_id,
       COALESCE(l.loan_club_id, p.current_club_id) AS effective_club_id,
       (l.loan_id IS NOT NULL)         AS is_on_loan
FROM   player p
LEFT JOIN loan_spell l
       ON l.player_id = p.player_id
      AND l.save_id   = p.save_id
      AND l.status    = 'active';
```

---

## 13. Bu Şema Kuralın Sorduğu Senaryoları Nasıl Karşılıyor (özet)

| Senaryo | Çözüm |
|---|---|
| **Transfer** | `transfer_negotiation` (state machine) → `transfer` (immutable) + atomik contract/budget/tactic güncellemesi (§7.3) |
| **Kiralık gönderme** | `loan_spell` çift-kulüp bağı, `player.status='on_loan'`, maaş bölüşümü, `v_player_effective_club` view (§7.4) |
| **Formdan düşme** | `match_player_stat.rating` → `player_dynamic_state.form` (EWMA) → execution-stage olasılık etkisi, `player_attribute_history` ile loglu, gizli çarpan yok (§7.5) |
| **Amatör ligler** | `division_tier(level)` + `region` + `competition(region_id)` ile İl Amatör'e kadar piramit (§3) |
| **1–99 Overall + alt nitelikler** | `player_attributes` geniş tablo, `current_overall` türetilmiş cache (§5.3) |
| **Bütçe/itibar/stadyum/diziliş** | `club_season` (bütçe/itibar) + `stadium` + `club_tactic`/`formation` (§4) |
| **Maaş/bonservis/serbest kalma** | `contract.weekly_wage` / `transfer_value_estimate` / `release_clause` ayrı kolonlar (§6) |
| **Resim yolları** | `person.photo_url`, `club.logo_url`, `stadium`/`competition.logo_url`, `country.flag_url` |
| **Draft / Kariyer / Turnuva** | Tek `save_game` + polimorfik `game_mode_instance`; her mod standart maç/transfer tablolarını paylaşır (§11) |

---

## 14. Sonraki Adım

Bu şema implementasyona **hazırdır**. Önerilen başlangıç (RESEARCH §6 fazlı planına bağlı):
1. Referans tabloları + `save_game`/`game_mode_instance` migration'ı.
2. `country`/`region`/`division_tier`/`competition` + Türkiye piramidi seed verisi.
3. `person`/`player`/`player_attributes`/`club`/`club_season`/`contract`.
4. Headless Match Engine'in yazacağı `fixture`/`match_result`/`match_event` tabloları.
5. Transfer + kiralık + form motoru tabloları ve transaction servisleri.

> Hazırsan bir sonraki adımda bu şemayı **çalışan SQL migration dosyalarına** (PostgreSQL `CREATE TABLE` + kısıtlar + index + seed) dönüştürebilirim.
