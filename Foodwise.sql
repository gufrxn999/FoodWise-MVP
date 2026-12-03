-- =====================================================================
-- FoodWise - Food Waste Prediction and Redistribution Management System
-- MySQL 8.0+ | ONE continuous script (copy-paste ready)
--
-- Execution order:
--   1 Database -> 2 Tables -> 3 Indexes -> 4 Sample data -> 5 Views ->
--   6 Stored procedures -> 7 Triggers -> 8 Demand prediction ->
--   9 SELECT / JOIN / GROUP BY / subquery examples ->
--  10 INSERT / UPDATE / DELETE examples (triggers + procedures in action) ->
--  11 Testing section
--
-- WARNING: Step 1 drops and recreates foodwise_db so the script is re-runnable.
-- Sample data is simulated. Passwords are demo SHA2 hashes only; a real app
-- should hash passwords (bcrypt/argon2) in the application layer.
-- =====================================================================

-- =====================================================================
-- 1. DATABASE
-- =====================================================================
DROP DATABASE IF EXISTS foodwise_db;
CREATE DATABASE foodwise_db CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
USE foodwise_db;
SET NAMES utf8mb4;

-- =====================================================================
-- 2. TABLES (parents first, so foreign keys never fail)
-- =====================================================================

-- Providers (restaurant / hotel / canteen) and receivers (NGO) share one table.
CREATE TABLE organizations (
    org_id           INT UNSIGNED NOT NULL AUTO_INCREMENT,
    org_name         VARCHAR(120) NOT NULL,
    org_type         ENUM('RESTAURANT','HOTEL','COLLEGE_CANTEEN','NGO') NOT NULL,
    registration_no  VARCHAR(40)  NOT NULL,              -- FSSAI no. or NGO registration no.
    address          VARCHAR(200) NOT NULL,
    city             VARCHAR(60)  NOT NULL,
    state            VARCHAR(60)  NOT NULL DEFAULT 'West Bengal',
    pincode          CHAR(6)      NOT NULL,
    phone            VARCHAR(15)  NOT NULL,
    email            VARCHAR(120) NOT NULL,
    capacity_people  INT UNSIGNED NULL COMMENT 'NGOs only: people they can feed per day',
    is_active        BOOLEAN      NOT NULL DEFAULT TRUE,
    created_at       TIMESTAMP    NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (org_id),
    UNIQUE KEY uq_org_registration (registration_no),
    UNIQUE KEY uq_org_email (email),
    CONSTRAINT chk_org_capacity CHECK (capacity_people IS NULL OR capacity_people > 0)
) ENGINE=InnoDB;

-- Staff of providers, NGO coordinators, volunteers, platform admins, safety officers.
CREATE TABLE users (
    user_id        INT UNSIGNED NOT NULL AUTO_INCREMENT,
    org_id         INT UNSIGNED NULL,                    -- NULL for platform-level users
    full_name      VARCHAR(100) NOT NULL,
    email          VARCHAR(120) NOT NULL,
    phone          VARCHAR(15)  NULL,
    password_hash  CHAR(64)     NOT NULL,
    role           ENUM('ADMIN','MANAGER','STAFF','NGO_COORDINATOR','VOLUNTEER','SAFETY_OFFICER') NOT NULL,
    is_active      BOOLEAN      NOT NULL DEFAULT TRUE,
    created_at     TIMESTAMP    NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (user_id),
    UNIQUE KEY uq_user_email (email),
    CONSTRAINT fk_users_org FOREIGN KEY (org_id) REFERENCES organizations (org_id)
        ON UPDATE CASCADE ON DELETE SET NULL
) ENGINE=InnoDB;

CREATE TABLE food_categories (
    category_id       INT UNSIGNED NOT NULL AUTO_INCREMENT,
    category_name     VARCHAR(60)  NOT NULL,
    description       VARCHAR(200) NULL,
    is_perishable     BOOLEAN      NOT NULL DEFAULT TRUE,
    shelf_life_hours  SMALLINT UNSIGNED NOT NULL COMMENT 'Safe hours after cooking/packing',
    PRIMARY KEY (category_id),
    UNIQUE KEY uq_category_name (category_name)
) ENGINE=InnoDB;

CREATE TABLE food_items (
    item_id        INT UNSIGNED NOT NULL AUTO_INCREMENT,
    category_id    INT UNSIGNED NOT NULL,
    item_name      VARCHAR(100) NOT NULL,
    unit           ENUM('KG','LITRE','PIECE') NOT NULL,
    cost_per_unit  DECIMAL(8,2) NOT NULL,                -- approximate cost in INR
    is_vegetarian  BOOLEAN      NOT NULL DEFAULT TRUE,
    is_active      BOOLEAN      NOT NULL DEFAULT TRUE,
    PRIMARY KEY (item_id),
    UNIQUE KEY uq_item_name (item_name),
    CONSTRAINT chk_item_cost CHECK (cost_per_unit >= 0),
    CONSTRAINT fk_items_category FOREIGN KEY (category_id) REFERENCES food_categories (category_id)
        ON UPDATE CASCADE ON DELETE RESTRICT
) ENGINE=InnoDB;

-- Many-to-many: which food categories each NGO can accept.
CREATE TABLE ngo_food_preferences (
    ngo_org_id   INT UNSIGNED NOT NULL,
    category_id  INT UNSIGNED NOT NULL,
    PRIMARY KEY (ngo_org_id, category_id),
    CONSTRAINT fk_pref_ngo FOREIGN KEY (ngo_org_id) REFERENCES organizations (org_id)
        ON UPDATE CASCADE ON DELETE CASCADE,
    CONSTRAINT fk_pref_category FOREIGN KEY (category_id) REFERENCES food_categories (category_id)
        ON UPDATE CASCADE ON DELETE CASCADE
) ENGINE=InnoDB;

-- One row per organization + item + date + meal: what was cooked and what was eaten.
CREATE TABLE production_records (
    production_id      INT UNSIGNED NOT NULL AUTO_INCREMENT,
    org_id             INT UNSIGNED NOT NULL,
    item_id            INT UNSIGNED NOT NULL,
    production_date    DATE         NOT NULL,
    meal_type          ENUM('BREAKFAST','LUNCH','SNACKS','DINNER') NOT NULL,
    quantity_produced  DECIMAL(10,2) NOT NULL,
    quantity_consumed  DECIMAL(10,2) NOT NULL DEFAULT 0,
    quantity_surplus   DECIMAL(10,2) GENERATED ALWAYS AS (quantity_produced - quantity_consumed) STORED,
    customers_served   INT UNSIGNED NULL,                -- footfall: useful ML feature
    recorded_by        INT UNSIGNED NULL,
    remarks            VARCHAR(200) NULL,
    created_at         TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (production_id),
    UNIQUE KEY uq_production (org_id, item_id, production_date, meal_type),
    CONSTRAINT chk_produced_positive CHECK (quantity_produced > 0),
    CONSTRAINT chk_consumed_range CHECK (quantity_consumed >= 0 AND quantity_consumed <= quantity_produced),
    CONSTRAINT fk_prod_org  FOREIGN KEY (org_id)  REFERENCES organizations (org_id) ON UPDATE CASCADE ON DELETE CASCADE,
    CONSTRAINT fk_prod_item FOREIGN KEY (item_id) REFERENCES food_items (item_id)   ON UPDATE CASCADE ON DELETE RESTRICT,
    CONSTRAINT fk_prod_user FOREIGN KEY (recorded_by) REFERENCES users (user_id)    ON UPDATE CASCADE ON DELETE SET NULL
) ENGINE=InnoDB;

CREATE TABLE waste_records (
    waste_id         INT UNSIGNED NOT NULL AUTO_INCREMENT,
    production_id    INT UNSIGNED NULL,                  -- NULL when waste is not tied to one production batch
    org_id           INT UNSIGNED NOT NULL,
    item_id          INT UNSIGNED NOT NULL,
    waste_date       DATE         NOT NULL,
    quantity_wasted  DECIMAL(10,2) NOT NULL,
    waste_reason     ENUM('OVERPRODUCTION','SPOILAGE','PLATE_WASTE','PREPARATION','EXPIRED','OTHER') NOT NULL,
    estimated_cost   DECIMAL(10,2) NULL,                 -- auto-filled by trigger if omitted
    recorded_by      INT UNSIGNED NULL,
    notes            VARCHAR(200) NULL,
    created_at       TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (waste_id),
    CONSTRAINT chk_waste_qty CHECK (quantity_wasted > 0),
    CONSTRAINT fk_waste_prod FOREIGN KEY (production_id) REFERENCES production_records (production_id) ON UPDATE CASCADE ON DELETE SET NULL,
    CONSTRAINT fk_waste_org  FOREIGN KEY (org_id)  REFERENCES organizations (org_id) ON UPDATE CASCADE ON DELETE CASCADE,
    CONSTRAINT fk_waste_item FOREIGN KEY (item_id) REFERENCES food_items (item_id)   ON UPDATE CASCADE ON DELETE RESTRICT,
    CONSTRAINT fk_waste_user FOREIGN KEY (recorded_by) REFERENCES users (user_id)    ON UPDATE CASCADE ON DELETE SET NULL
) ENGINE=InnoDB;

-- Donation header (one pickup offer) ...
CREATE TABLE donations (
    donation_id    INT UNSIGNED NOT NULL AUTO_INCREMENT,
    donor_org_id   INT UNSIGNED NOT NULL,
    donation_date  DATE     NOT NULL,
    pickup_start   DATETIME NOT NULL,
    pickup_end     DATETIME NOT NULL,
    status         ENUM('AVAILABLE','REQUESTED','ACCEPTED','IN_TRANSIT','DELIVERED','EXPIRED','CANCELLED')
                   NOT NULL DEFAULT 'AVAILABLE',
    created_by     INT UNSIGNED NULL,
    notes          VARCHAR(255) NULL,
    created_at     TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (donation_id),
    CONSTRAINT chk_pickup_window CHECK (pickup_end > pickup_start),
    CONSTRAINT fk_don_org  FOREIGN KEY (donor_org_id) REFERENCES organizations (org_id) ON UPDATE CASCADE ON DELETE CASCADE,
    CONSTRAINT fk_don_user FOREIGN KEY (created_by)   REFERENCES users (user_id)        ON UPDATE CASCADE ON DELETE SET NULL
) ENGINE=InnoDB;

-- ... and its line items (many-to-many between donations and food_items).
CREATE TABLE donation_items (
    donation_item_id  INT UNSIGNED NOT NULL AUTO_INCREMENT,
    donation_id       INT UNSIGNED NOT NULL,
    item_id           INT UNSIGNED NOT NULL,
    quantity          DECIMAL(10,2) NOT NULL,
    prepared_at       DATETIME NOT NULL,
    best_before       DATETIME NOT NULL,
    PRIMARY KEY (donation_item_id),
    UNIQUE KEY uq_donation_item (donation_id, item_id),
    CONSTRAINT chk_don_qty CHECK (quantity > 0),
    CONSTRAINT chk_best_before CHECK (best_before > prepared_at),
    CONSTRAINT fk_di_donation FOREIGN KEY (donation_id) REFERENCES donations (donation_id) ON UPDATE CASCADE ON DELETE CASCADE,
    CONSTRAINT fk_di_item     FOREIGN KEY (item_id)     REFERENCES food_items (item_id)    ON UPDATE CASCADE ON DELETE RESTRICT
) ENGINE=InnoDB;

-- Many NGOs can request the same donation (many-to-many donations <-> NGOs).
CREATE TABLE donation_requests (
    request_id       INT UNSIGNED NOT NULL AUTO_INCREMENT,
    donation_id      INT UNSIGNED NOT NULL,
    ngo_org_id       INT UNSIGNED NOT NULL,
    requested_by     INT UNSIGNED NOT NULL,
    requested_at     DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    people_to_serve  INT UNSIGNED NOT NULL,
    status           ENUM('PENDING','APPROVED','REJECTED','CANCELLED') NOT NULL DEFAULT 'PENDING',
    responded_at     DATETIME NULL,
    remarks          VARCHAR(200) NULL,
    PRIMARY KEY (request_id),
    UNIQUE KEY uq_request_once (donation_id, ngo_org_id),
    CONSTRAINT chk_people CHECK (people_to_serve > 0),
    CONSTRAINT fk_req_donation FOREIGN KEY (donation_id)  REFERENCES donations (donation_id) ON UPDATE CASCADE ON DELETE CASCADE,
    CONSTRAINT fk_req_ngo      FOREIGN KEY (ngo_org_id)   REFERENCES organizations (org_id)  ON UPDATE CASCADE ON DELETE CASCADE,
    CONSTRAINT fk_req_user     FOREIGN KEY (requested_by) REFERENCES users (user_id)         ON UPDATE CASCADE ON DELETE RESTRICT
) ENGINE=InnoDB;

-- One delivery per approved request.
CREATE TABLE delivery_records (
    delivery_id    INT UNSIGNED NOT NULL AUTO_INCREMENT,
    request_id     INT UNSIGNED NOT NULL,
    volunteer_id   INT UNSIGNED NOT NULL,
    status         ENUM('ASSIGNED','PICKED_UP','DELIVERED','FAILED') NOT NULL DEFAULT 'ASSIGNED',
    assigned_at    DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    pickup_time    DATETIME NULL,
    delivery_time  DATETIME NULL,
    distance_km    DECIMAL(5,1) NULL,
    vehicle_type   ENUM('BICYCLE','MOTORBIKE','CAR','VAN') NOT NULL DEFAULT 'MOTORBIKE',
    notes          VARCHAR(200) NULL,
    PRIMARY KEY (delivery_id),
    UNIQUE KEY uq_delivery_request (request_id),
    CONSTRAINT chk_delivery_times CHECK (pickup_time IS NULL OR delivery_time IS NULL OR delivery_time >= pickup_time),
    CONSTRAINT fk_del_request   FOREIGN KEY (request_id)   REFERENCES donation_requests (request_id) ON UPDATE CASCADE ON DELETE CASCADE,
    CONSTRAINT fk_del_volunteer FOREIGN KEY (volunteer_id) REFERENCES users (user_id)                ON UPDATE CASCADE ON DELETE RESTRICT
) ENGINE=InnoDB;

CREATE TABLE food_safety_checks (
    check_id           INT UNSIGNED NOT NULL AUTO_INCREMENT,
    donation_id        INT UNSIGNED NOT NULL,
    checked_by         INT UNSIGNED NOT NULL,
    checked_at         DATETIME NOT NULL,
    storage_type       ENUM('HOT','COLD','AMBIENT') NOT NULL,
    temperature_c      DECIMAL(4,1) NULL,
    appearance_ok      BOOLEAN NOT NULL,
    smell_ok           BOOLEAN NOT NULL,
    packaging_ok       BOOLEAN NOT NULL,
    within_time_limit  BOOLEAN NOT NULL,
    result             ENUM('PASSED','FAILED') NOT NULL DEFAULT 'FAILED',  -- set by trigger on insert
    remarks            VARCHAR(200) NULL,
    PRIMARY KEY (check_id),
    CONSTRAINT fk_fsc_donation FOREIGN KEY (donation_id) REFERENCES donations (donation_id) ON UPDATE CASCADE ON DELETE CASCADE,
    CONSTRAINT fk_fsc_user     FOREIGN KEY (checked_by)  REFERENCES users (user_id)         ON UPDATE CASCADE ON DELETE RESTRICT
) ENGINE=InnoDB;

-- Audit trail of donation status changes (filled by a trigger).
CREATE TABLE donation_status_log (
    log_id       INT UNSIGNED NOT NULL AUTO_INCREMENT,
    donation_id  INT UNSIGNED NOT NULL,
    old_status   ENUM('AVAILABLE','REQUESTED','ACCEPTED','IN_TRANSIT','DELIVERED','EXPIRED','CANCELLED') NOT NULL,
    new_status   ENUM('AVAILABLE','REQUESTED','ACCEPTED','IN_TRANSIT','DELIVERED','EXPIRED','CANCELLED') NOT NULL,
    changed_at   DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (log_id),
    CONSTRAINT fk_log_donation FOREIGN KEY (donation_id) REFERENCES donations (donation_id) ON UPDATE CASCADE ON DELETE CASCADE
) ENGINE=InnoDB;

-- Predicted demand per org/item/date/meal. actual_demand is filled later so accuracy can be measured.
CREATE TABLE production_predictions (
    prediction_id       INT UNSIGNED NOT NULL AUTO_INCREMENT,
    org_id              INT UNSIGNED NOT NULL,
    item_id             INT UNSIGNED NOT NULL,
    target_date         DATE NOT NULL,
    meal_type           ENUM('BREAKFAST','LUNCH','SNACKS','DINNER') NOT NULL,
    predicted_quantity  DECIMAL(10,2) NOT NULL,
    based_on_days       TINYINT UNSIGNED NOT NULL,       -- how many historical days were averaged
    model_version       VARCHAR(30) NOT NULL DEFAULT 'SAME_WEEKDAY_AVG_V1',  -- later: 'PYTHON_RF_V1' etc.
    actual_demand       DECIMAL(10,2) NULL,
    generated_at        TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (prediction_id),
    UNIQUE KEY uq_prediction (org_id, item_id, target_date, meal_type, model_version),
    CONSTRAINT chk_pred_qty CHECK (predicted_quantity >= 0),
    CONSTRAINT fk_pred_org  FOREIGN KEY (org_id)  REFERENCES organizations (org_id) ON UPDATE CASCADE ON DELETE CASCADE,
    CONSTRAINT fk_pred_item FOREIGN KEY (item_id) REFERENCES food_items (item_id)   ON UPDATE CASCADE ON DELETE CASCADE
) ENGINE=InnoDB;

-- =====================================================================
-- 3. INDEXES (speed up common reports; foreign-key columns are indexed automatically)
-- =====================================================================
CREATE INDEX idx_orgs_type_city        ON organizations (org_type, city);
CREATE INDEX idx_users_role            ON users (role);
CREATE INDEX idx_production_date       ON production_records (production_date);
CREATE INDEX idx_production_org_date   ON production_records (org_id, production_date);
CREATE INDEX idx_production_item_date  ON production_records (item_id, production_date);
CREATE INDEX idx_waste_org_date        ON waste_records (org_id, waste_date);
CREATE INDEX idx_waste_reason          ON waste_records (waste_reason);
CREATE INDEX idx_donations_status_date ON donations (status, donation_date);
CREATE INDEX idx_requests_status       ON donation_requests (status);
CREATE INDEX idx_delivery_status       ON delivery_records (status);
CREATE INDEX idx_predictions_target    ON production_predictions (target_date);

-- =====================================================================
-- 4. SAMPLE DATA (inserted BEFORE triggers exist, so seeded statuses stay exactly as written)
-- =====================================================================

-- 4.1 Organizations: 2 restaurants/hotels, 2 college canteens, 4 NGOs
INSERT INTO organizations (org_id, org_name, org_type, registration_no, address, city, state, pincode, phone, email, capacity_people) VALUES
(1, 'Spice Garden Restaurant',      'RESTAURANT',      'FSSAI-12821001000101', '12 Park Street',                  'Kolkata', 'West Bengal', '700016', '9830011001', 'info@spicegarden.example.com',      NULL),
(2, 'Hotel Grand Bengal',           'HOTEL',           'FSSAI-12821001000202', '45 Salt Lake Sector V',           'Kolkata', 'West Bengal', '700091', '9830022001', 'info@grandbengal.example.com',      NULL),
(3, 'Techno Valley College Canteen','COLLEGE_CANTEEN', 'FSSAI-12821001000303', 'Techno Valley Campus, Rajarhat',  'Kolkata', 'West Bengal', '700160', '9830033001', 'canteen@technovalley.example.com',  NULL),
(4, 'Eastern Institute Hostel Mess','COLLEGE_CANTEEN', 'FSSAI-12821001000404', 'EI Campus, Kalyani',              'Kalyani', 'West Bengal', '741235', '9830044001', 'mess@easterninstitute.example.com', NULL),
(5, 'Annapurna Food Foundation',    'NGO',             'NGO-WB-2015-0457',     '22 Gariahat Road',                'Kolkata', 'West Bengal', '700019', '9830055001', 'contact@annapurna.example.org',     300),
(6, 'Asha Kiran Shelter Home',      'NGO',             'NGO-WB-2011-0189',     '7 Howrah Maidan Road',            'Howrah',  'West Bengal', '711101', '9830066001', 'contact@ashakiran.example.org',     120),
(7, 'Helping Hands Kolkata',        'NGO',             'NGO-WB-2018-0733',     'Behala Chowrasta',                'Kolkata', 'West Bengal', '700034', '9830077001', 'contact@helpinghands.example.org',  200),
(8, 'Seva Sangh Orphanage',         'NGO',             'NGO-WB-2009-0094',     'Barasat Station Road',            'Barasat', 'West Bengal', '700124', '9830088001', 'contact@sevasangh.example.org',      90);

-- 4.2 Users (demo password for everyone: FoodWise@123)
INSERT INTO users (user_id, org_id, full_name, email, phone, password_hash, role) VALUES
(1,  NULL, 'Rahul Sen',           'rahul.sen@foodwise.example.com',         '9830000001', SHA2('FoodWise@123',256), 'ADMIN'),
(2,  1,    'Anita Das',           'anita.das@spicegarden.example.com',      '9830011002', SHA2('FoodWise@123',256), 'MANAGER'),
(3,  1,    'Sourav Ghosh',        'sourav.ghosh@spicegarden.example.com',   '9830011003', SHA2('FoodWise@123',256), 'STAFF'),
(4,  2,    'Meera Kapoor',        'meera.kapoor@grandbengal.example.com',   '9830022002', SHA2('FoodWise@123',256), 'MANAGER'),
(5,  2,    'Imran Sheikh',        'imran.sheikh@grandbengal.example.com',   '9830022003', SHA2('FoodWise@123',256), 'STAFF'),
(6,  3,    'Debasish Roy',        'debasish.roy@technovalley.example.com',  '9830033002', SHA2('FoodWise@123',256), 'MANAGER'),
(7,  3,    'Pooja Mondal',        'pooja.mondal@technovalley.example.com',  '9830033003', SHA2('FoodWise@123',256), 'STAFF'),
(8,  4,    'Kunal Saha',          'kunal.saha@easterninstitute.example.com','9830044002', SHA2('FoodWise@123',256), 'MANAGER'),
(9,  5,    'Sunita Verma',        'sunita.verma@annapurna.example.org',     '9830055002', SHA2('FoodWise@123',256), 'NGO_COORDINATOR'),
(10, 6,    'Ramesh Pal',          'ramesh.pal@ashakiran.example.org',       '9830066002', SHA2('FoodWise@123',256), 'NGO_COORDINATOR'),
(11, 7,    'Farhan Ali',          'farhan.ali@helpinghands.example.org',    '9830077002', SHA2('FoodWise@123',256), 'NGO_COORDINATOR'),
(12, 8,    'Lakshmi Naskar',      'lakshmi.naskar@sevasangh.example.org',   '9830088002', SHA2('FoodWise@123',256), 'NGO_COORDINATOR'),
(13, 5,    'Arjun Mukherjee',     'arjun.m@example.com',                    '9830055003', SHA2('FoodWise@123',256), 'VOLUNTEER'),
(14, 5,    'Sneha Paul',          'sneha.paul@example.com',                 '9830055004', SHA2('FoodWise@123',256), 'VOLUNTEER'),
(15, 7,    'Vikram Singh',        'vikram.singh@example.com',               '9830077003', SHA2('FoodWise@123',256), 'VOLUNTEER'),
(16, 6,    'Tania Biswas',        'tania.biswas@example.com',               '9830066003', SHA2('FoodWise@123',256), 'VOLUNTEER'),
(17, NULL, 'Dr. Rina Chatterjee', 'rina.chatterjee@foodwise.example.com',   '9830000002', SHA2('FoodWise@123',256), 'SAFETY_OFFICER'),
(18, 8,    'Debojit Chowdhury',   'debojit.c@example.com',                  '9830088003', SHA2('FoodWise@123',256), 'VOLUNTEER');

-- 4.3 Food categories and items
INSERT INTO food_categories (category_id, category_name, description, is_perishable, shelf_life_hours) VALUES
(1, 'Rice & Grains',     'Cooked rice, biryani, pulao and noodles',  TRUE,  4),
(2, 'Curries & Dals',    'Gravies, dals and cooked vegetables',      TRUE,  5),
(3, 'Breads',            'Roti, paratha and other flatbreads',       TRUE,  6),
(4, 'Snacks',            'Fried and baked snacks',                   TRUE,  6),
(5, 'Sweets & Desserts', 'Mithai and desserts',                      TRUE, 24),
(6, 'Salads & Sides',    'Fresh salads and accompaniments',          TRUE,  3),
(7, 'Packaged Foods',    'Sealed packaged items (non-perishable)',   FALSE, 4320);

INSERT INTO food_items (item_id, category_id, item_name, unit, cost_per_unit, is_vegetarian) VALUES
(1,  1, 'Steamed Rice',            'KG',     60.00, TRUE),
(2,  1, 'Veg Biryani',             'KG',    140.00, TRUE),
(3,  1, 'Chicken Biryani',         'KG',    280.00, FALSE),
(4,  2, 'Dal Tadka',               'KG',     90.00, TRUE),
(5,  2, 'Paneer Butter Masala',    'KG',    320.00, TRUE),
(6,  2, 'Chicken Curry',           'KG',    300.00, FALSE),
(7,  3, 'Chapati (Roti)',          'PIECE',   5.00, TRUE),
(8,  3, 'Paratha',                 'PIECE',  12.00, TRUE),
(9,  4, 'Veg Samosa',              'PIECE',  10.00, TRUE),
(10, 4, 'Veg Chowmein',            'KG',    110.00, TRUE),
(11, 5, 'Rasgulla',                'PIECE',  12.00, TRUE),
(12, 5, 'Gulab Jamun',             'PIECE',  15.00, TRUE),
(13, 6, 'Mixed Veg Salad',         'KG',     70.00, TRUE),
(14, 2, 'Aloo Dum',                'KG',    100.00, TRUE),
(15, 2, 'Fish Curry (Macher Jhol)','KG',    380.00, FALSE),
(16, 7, 'Packaged Biscuit Packet', 'PIECE',  10.00, TRUE);

-- 4.4 NGO food preferences (many-to-many)
INSERT INTO ngo_food_preferences (ngo_org_id, category_id) VALUES
(5,1),(5,2),(5,3),(5,4),
(6,1),(6,2),(6,3),(6,6),
(7,1),(7,2),(7,3),(7,4),(7,5),
(8,1),(8,2),(8,3),(8,5);

-- 4.5 Daily production & consumption: 28 days (Mon 2026-10-05 to Sun 2026-11-01), 10 org/item/meal profiles.
-- A recursive CTE simulates realistic patterns so the history is deterministic and repeatable:
--   * restaurants/hotels sell more on weekends, canteens/hostel mess sell less (weekend multiplier)
--   * small day-to-day variation (+/-4%) and 10-18% of cooked food left unconsumed
INSERT INTO production_records
    (org_id, item_id, production_date, meal_type, quantity_produced, quantity_consumed, customers_served, recorded_by, remarks)
WITH RECURSIVE
day_seq (n) AS (
    SELECT 0
    UNION ALL
    SELECT n + 1 FROM day_seq WHERE n < 27
),
prod_profiles AS (
    SELECT 1 AS org_id, 3 AS item_id, 'DINNER' AS meal_type,  40.00 AS base_qty, 110 AS base_cust, 1.35 AS we_mult, 3 AS rec_by
    UNION ALL SELECT 1,  5, 'DINNER',  22.00, 110, 1.30, 3
    UNION ALL SELECT 1,  7, 'DINNER', 220.00, 110, 1.35, 3
    UNION ALL SELECT 2,  2, 'LUNCH',   55.00, 160, 1.40, 5
    UNION ALL SELECT 2,  6, 'DINNER',  45.00, 150, 1.40, 5
    UNION ALL SELECT 3,  1, 'LUNCH',  120.00, 900, 0.35, 7
    UNION ALL SELECT 3,  4, 'LUNCH',   70.00, 900, 0.35, 7
    UNION ALL SELECT 3,  9, 'SNACKS', 600.00, 500, 0.30, 7
    UNION ALL SELECT 4,  1, 'DINNER',  90.00, 650, 0.70, 8
    UNION ALL SELECT 4,  7, 'DINNER', 700.00, 650, 0.70, 8
),
gen_raw AS (
    SELECT p.org_id, p.item_id, p.meal_type, p.base_qty, p.base_cust, p.rec_by, fi.unit, d.n,
           DATE_ADD(DATE '2026-10-05', INTERVAL d.n DAY) AS prod_date,
           p.base_qty
             * IF(WEEKDAY(DATE_ADD(DATE '2026-10-05', INTERVAL d.n DAY)) >= 5, p.we_mult, 1)
             * (1 + (MOD(d.n * 7 + p.item_id * 3 + p.org_id, 5) - 2) * 0.02) AS raw_qty
    FROM prod_profiles p
    CROSS JOIN day_seq d
    JOIN food_items fi ON fi.item_id = p.item_id
),
gen_base AS (
    SELECT g.*, IF(g.unit = 'PIECE', ROUND(g.raw_qty, 0), ROUND(g.raw_qty, 2)) AS produced
    FROM gen_raw g
)
SELECT org_id, item_id, prod_date, meal_type, produced,
       IF(unit = 'PIECE',
          ROUND(produced * (0.82 + MOD(n * 3 + item_id + org_id, 5) * 0.02), 0),
          ROUND(produced * (0.82 + MOD(n * 3 + item_id + org_id, 5) * 0.02), 2)),
       ROUND(base_cust * produced / base_qty),
       rec_by,
       'Simulated sample history'
FROM gen_base;

-- 4.6 Waste records
-- (a) For every production row, 35% of the surplus was thrown away (the rest was reused or donated).
INSERT INTO waste_records
    (production_id, org_id, item_id, waste_date, quantity_wasted, waste_reason, estimated_cost, recorded_by, notes)
SELECT pr.production_id, pr.org_id, pr.item_id, pr.production_date,
       ROUND(pr.quantity_surplus * 0.35, 2),
       IF(MOD(pr.production_id, 4) = 0, 'PLATE_WASTE', 'OVERPRODUCTION'),
       ROUND(pr.quantity_surplus * 0.35 * fi.cost_per_unit, 2),
       pr.recorded_by,
       'Unsold surplus not reused (simulated)'
FROM production_records pr
JOIN food_items fi ON fi.item_id = pr.item_id;

-- (b) Hand-entered waste incidents with other reasons
INSERT INTO waste_records (production_id, org_id, item_id, waste_date, quantity_wasted, waste_reason, estimated_cost, recorded_by, notes) VALUES
(NULL, 1, 3,  '2026-10-12',  2.50, 'SPOILAGE',    700.00, 3, 'Display counter cooling failed'),
(NULL, 2, 2,  '2026-10-15',  4.00, 'OTHER',       560.00, 5, 'Banquet cancelled at short notice'),
(NULL, 3, 13, '2026-10-14',  3.00, 'SPOILAGE',    210.00, 7, 'Salad left out of refrigeration'),
(NULL, 4, 4,  '2026-10-16',  5.00, 'PLATE_WASTE', 450.00, 8, 'Plate waste observed in dinner audit'),
(NULL, 3, 11, '2026-10-18', 80.00, 'EXPIRED',     960.00, 7, 'Festival sweets left over'),
(NULL, 2, 15, '2026-10-21',  1.50, 'PREPARATION', 570.00, 5, 'Over-trimmed fish batch'),
(NULL, 1, 9,  '2026-10-26', 40.00, 'EXPIRED',     400.00, 3, 'Samosas held past safe time'),
(NULL, 4, 1,  '2026-10-25',  7.00, 'OVERPRODUCTION', 420.00, 8, 'Mess attendance dropped due to exam holiday');

-- 4.7 Donations (header) and donation_items (lines)
INSERT INTO donations (donation_id, donor_org_id, donation_date, pickup_start, pickup_end, status, created_by, notes) VALUES
(1, 1, '2026-10-20', '2026-10-20 21:30:00', '2026-10-20 22:30:00', 'DELIVERED',  2, 'Dinner surplus after weekday service'),
(2, 2, '2026-10-22', '2026-10-22 15:30:00', '2026-10-22 16:30:00', 'DELIVERED',  4, 'Buffet lunch surplus'),
(3, 3, '2026-10-23', '2026-10-23 14:30:00', '2026-10-23 15:30:00', 'DELIVERED',  6, 'Unsold lunch from canteen'),
(4, 4, '2026-10-27', '2026-10-27 21:30:00', '2026-10-27 22:30:00', 'DELIVERED',  8, 'Hostel mess dinner surplus'),
(5, 1, '2026-10-29', '2026-10-29 21:30:00', '2026-10-29 22:30:00', 'AVAILABLE',  2, 'Paneer left after dinner; nobody collected it (stale listing)'),
(6, 2, '2026-11-01', '2026-11-01 21:30:00', '2026-11-01 22:30:00', 'AVAILABLE',  4, 'Sunday dinner surplus'),
(7, 1, '2026-11-01', '2026-11-01 21:30:00', '2026-11-01 22:30:00', 'REQUESTED',  2, 'Sunday dinner surplus'),
(8, 4, '2026-11-01', '2026-11-01 21:00:00', '2026-11-01 22:00:00', 'IN_TRANSIT', 8, 'Hostel mess Sunday dinner surplus');

INSERT INTO donation_items (donation_id, item_id, quantity, prepared_at, best_before) VALUES
(1, 3,  4.00, '2026-10-20 20:30:00', '2026-10-21 00:30:00'),
(1, 7, 40.00, '2026-10-20 20:30:00', '2026-10-21 02:30:00'),
(2, 2,  6.00, '2026-10-22 13:00:00', '2026-10-22 17:00:00'),
(2, 14, 4.00, '2026-10-22 13:00:00', '2026-10-22 18:00:00'),
(3, 1, 15.00, '2026-10-23 12:00:00', '2026-10-23 16:00:00'),
(3, 4,  8.00, '2026-10-23 12:00:00', '2026-10-23 17:00:00'),
(4, 7, 90.00, '2026-10-27 20:00:00', '2026-10-28 02:00:00'),
(4, 1, 10.00, '2026-10-27 20:00:00', '2026-10-28 00:00:00'),
(5, 5,  3.00, '2026-10-29 20:00:00', '2026-10-30 01:00:00'),
(6, 6,  7.00, '2026-11-01 19:30:00', '2026-11-01 23:30:00'),
(6, 1,  9.00, '2026-11-01 19:30:00', '2026-11-01 23:30:00'),
(7, 5,  3.50, '2026-11-01 20:00:00', '2026-11-02 01:00:00'),
(7, 7, 60.00, '2026-11-01 20:00:00', '2026-11-02 02:00:00'),
(8, 1,  6.00, '2026-11-01 19:30:00', '2026-11-01 23:30:00'),
(8, 7, 60.00, '2026-11-01 19:30:00', '2026-11-02 01:30:00');

-- 4.8 Donation requests by NGOs
INSERT INTO donation_requests (request_id, donation_id, ngo_org_id, requested_by, requested_at, people_to_serve, status, responded_at, remarks) VALUES
(1, 1, 5, 9,  '2026-10-20 18:30:00',  60, 'APPROVED', '2026-10-20 18:45:00', 'First request received'),
(2, 1, 7, 11, '2026-10-20 18:35:00',  40, 'REJECTED', '2026-10-20 18:45:00', 'Another NGO requested earlier'),
(3, 2, 6, 10, '2026-10-22 14:00:00',  45, 'APPROVED', '2026-10-22 14:10:00', NULL),
(4, 3, 7, 11, '2026-10-23 13:00:00', 120, 'APPROVED', '2026-10-23 13:15:00', NULL),
(5, 3, 8, 12, '2026-10-23 13:10:00',  50, 'REJECTED', '2026-10-23 13:15:00', 'Quantity allocated to Helping Hands'),
(6, 4, 8, 12, '2026-10-27 19:30:00',  70, 'APPROVED', '2026-10-27 19:40:00', NULL),
(7, 7, 7, 11, '2026-11-01 18:30:00',  55, 'PENDING',  NULL,                  'Can pick up before 22:00'),
(8, 8, 5, 9,  '2026-11-01 18:45:00',  80, 'APPROVED', '2026-11-01 19:00:00', NULL);

-- 4.9 Deliveries for approved requests
INSERT INTO delivery_records (delivery_id, request_id, volunteer_id, status, assigned_at, pickup_time, delivery_time, distance_km, vehicle_type, notes) VALUES
(1, 1, 13, 'DELIVERED', '2026-10-20 18:50:00', '2026-10-20 21:40:00', '2026-10-20 22:25:00',  9.5, 'MOTORBIKE', NULL),
(2, 3, 16, 'DELIVERED', '2026-10-22 14:20:00', '2026-10-22 15:40:00', '2026-10-22 16:20:00', 15.0, 'VAN',       NULL),
(3, 4, 15, 'DELIVERED', '2026-10-23 13:30:00', '2026-10-23 14:40:00', '2026-10-23 15:20:00', 14.0, 'CAR',       NULL),
(4, 6, 18, 'DELIVERED', '2026-10-27 19:50:00', '2026-10-27 21:40:00', '2026-10-27 22:35:00', 40.0, 'CAR',       'Long route via Kalyani Expressway'),
(5, 8, 14, 'PICKED_UP', '2026-11-01 19:10:00', '2026-11-01 21:10:00', NULL,                   52.0, 'CAR',       NULL);

-- 4.10 Food safety checks (HOT food must be >= 60 C, COLD <= 5 C, plus visual/time checks)
INSERT INTO food_safety_checks (donation_id, checked_by, checked_at, storage_type, temperature_c, appearance_ok, smell_ok, packaging_ok, within_time_limit, result, remarks) VALUES
(1, 17, '2026-10-20 21:45:00', 'HOT', 68.5, 1, 1, 1, 1, 'PASSED', 'Sealed steel containers, fresh'),
(2, 17, '2026-10-22 15:40:00', 'HOT', 71.0, 1, 1, 1, 1, 'PASSED', 'Collected straight from buffet line'),
(3, 17, '2026-10-23 14:45:00', 'HOT', 66.0, 1, 1, 1, 1, 'PASSED', NULL),
(4, 8,  '2026-10-27 21:40:00', 'HOT', 63.5, 1, 1, 1, 1, 'PASSED', 'Checked by mess manager'),
(5, 3,  '2026-10-29 22:00:00', 'HOT', 48.0, 1, 1, 1, 0, 'FAILED', 'Held below 60 C for over 2 hours; unsafe to donate'),
(6, 5,  '2026-11-01 21:25:00', 'HOT', 64.0, 1, 1, 1, 1, 'PASSED', NULL),
(8, 8,  '2026-11-01 20:55:00', 'HOT', 62.0, 1, 1, 1, 1, 'PASSED', NULL);

-- =====================================================================
-- 5. VIEWS
-- =====================================================================

-- Daily money-value summary per organization (values, not quantities, because units differ: KG vs PIECE).
CREATE OR REPLACE VIEW vw_org_daily_summary AS
SELECT o.org_id, o.org_name, o.org_type, p.production_date AS summary_date,
       p.production_value, p.consumed_value, p.surplus_value,
       COALESCE(w.waste_value, 0) AS waste_value,
       ROUND(COALESCE(w.waste_value, 0) / p.production_value * 100, 2) AS waste_pct_of_production
FROM (
    SELECT pr.org_id, pr.production_date,
           ROUND(SUM(pr.quantity_produced * fi.cost_per_unit), 2) AS production_value,
           ROUND(SUM(pr.quantity_consumed * fi.cost_per_unit), 2) AS consumed_value,
           ROUND(SUM(pr.quantity_surplus  * fi.cost_per_unit), 2) AS surplus_value
    FROM production_records pr
    JOIN food_items fi ON fi.item_id = pr.item_id
    GROUP BY pr.org_id, pr.production_date
) p
JOIN organizations o ON o.org_id = p.org_id
LEFT JOIN (
    SELECT org_id, waste_date, SUM(estimated_cost) AS waste_value
    FROM waste_records
    GROUP BY org_id, waste_date
) w ON w.org_id = p.org_id AND w.waste_date = p.production_date;

-- Which items waste the most (same item = same unit, so quantity % is meaningful).
CREATE OR REPLACE VIEW vw_item_waste_ranking AS
SELECT fi.item_id, fi.item_name, fc.category_name, fi.unit,
       p.total_produced,
       COALESCE(w.total_wasted, 0) AS total_wasted,
       ROUND(COALESCE(w.total_wasted, 0) / p.total_produced * 100, 2) AS waste_pct,
       COALESCE(w.waste_cost, 0) AS waste_cost
FROM food_items fi
JOIN food_categories fc ON fc.category_id = fi.category_id
LEFT JOIN (SELECT item_id, SUM(quantity_produced) AS total_produced
           FROM production_records GROUP BY item_id) p ON p.item_id = fi.item_id
LEFT JOIN (SELECT item_id, SUM(quantity_wasted) AS total_wasted, SUM(estimated_cost) AS waste_cost
           FROM waste_records GROUP BY item_id) w ON w.item_id = fi.item_id
WHERE p.total_produced IS NOT NULL OR w.total_wasted IS NOT NULL;

-- Open donations that NGOs can still request.
CREATE OR REPLACE VIEW vw_available_donations AS
SELECT d.donation_id, o.org_name AS donor, o.org_type, o.city,
       d.donation_date, d.pickup_start, d.pickup_end, d.status,
       GROUP_CONCAT(CONCAT(fi.item_name, ' - ', di.quantity, ' ', fi.unit)
                    ORDER BY fi.item_name SEPARATOR '; ') AS items
FROM donations d
JOIN organizations o   ON o.org_id = d.donor_org_id
JOIN donation_items di ON di.donation_id = d.donation_id
JOIN food_items fi     ON fi.item_id = di.item_id
WHERE d.status IN ('AVAILABLE', 'REQUESTED')
GROUP BY d.donation_id, o.org_name, o.org_type, o.city, d.donation_date, d.pickup_start, d.pickup_end, d.status;

-- Impact per NGO: completed deliveries and people served.
CREATE OR REPLACE VIEW vw_ngo_impact_summary AS
SELECT n.org_id AS ngo_id, n.org_name AS ngo_name, n.city,
       COUNT(dl.delivery_id) AS deliveries_completed,
       SUM(CASE WHEN dl.delivery_id IS NOT NULL THEN dr.people_to_serve ELSE 0 END) AS people_served
FROM organizations n
LEFT JOIN donation_requests dr ON dr.ngo_org_id = n.org_id AND dr.status = 'APPROVED'
LEFT JOIN delivery_records dl  ON dl.request_id = dr.request_id AND dl.status = 'DELIVERED'
WHERE n.org_type = 'NGO'
GROUP BY n.org_id, n.org_name, n.city;

-- Prediction accuracy and how much overproduction a prediction would have avoided.
CREATE OR REPLACE VIEW vw_prediction_accuracy AS
SELECT pp.target_date, o.org_name, fi.item_name, fi.unit, pp.meal_type,
       pp.predicted_quantity, pp.actual_demand,
       pr.quantity_produced AS actual_produced,
       ROUND(pp.predicted_quantity - pp.actual_demand, 2) AS error_qty,
       ROUND(ABS(pp.predicted_quantity - pp.actual_demand) / pp.actual_demand * 100, 2) AS abs_pct_error,
       ROUND(pr.quantity_produced - pp.predicted_quantity, 2) AS overproduction_avoided
FROM production_predictions pp
JOIN organizations o ON o.org_id = pp.org_id
JOIN food_items fi   ON fi.item_id = pp.item_id
JOIN production_records pr ON pr.org_id = pp.org_id AND pr.item_id = pp.item_id
                          AND pr.production_date = pp.target_date AND pr.meal_type = pp.meal_type
WHERE pp.actual_demand IS NOT NULL;

-- Feature table ready to export to Python (pandas / scikit-learn) for future ML models.
CREATE OR REPLACE VIEW vw_ml_training_data AS
SELECT pr.org_id, pr.item_id, pr.meal_type, pr.production_date,
       DAYOFWEEK(pr.production_date)       AS day_of_week,
       (WEEKDAY(pr.production_date) >= 5)  AS is_weekend,
       MONTH(pr.production_date)           AS month_no,
       pr.customers_served,
       LAG(pr.quantity_consumed, 7) OVER (PARTITION BY pr.org_id, pr.item_id, pr.meal_type
                                          ORDER BY pr.production_date) AS consumed_same_day_last_week,
       AVG(pr.quantity_consumed) OVER (PARTITION BY pr.org_id, pr.item_id, pr.meal_type
                                       ORDER BY pr.production_date
                                       ROWS BETWEEN 7 PRECEDING AND 1 PRECEDING) AS avg_consumed_prev_7_rows,
       pr.quantity_consumed                AS target_demand
FROM production_records pr;

-- =====================================================================
-- 6. STORED PROCEDURES
-- =====================================================================
DELIMITER $$

-- Record (or correct) a day's production; re-running for the same key updates the row.
CREATE PROCEDURE sp_record_production (
    IN p_org_id INT UNSIGNED, IN p_item_id INT UNSIGNED, IN p_date DATE, IN p_meal_type VARCHAR(10),
    IN p_produced DECIMAL(10,2), IN p_consumed DECIMAL(10,2), IN p_customers INT UNSIGNED,
    IN p_user_id INT UNSIGNED, IN p_remarks VARCHAR(200))
BEGIN
    INSERT INTO production_records
        (org_id, item_id, production_date, meal_type, quantity_produced, quantity_consumed, customers_served, recorded_by, remarks)
    VALUES
        (p_org_id, p_item_id, p_date, p_meal_type, p_produced, p_consumed, p_customers, p_user_id, p_remarks)
    ON DUPLICATE KEY UPDATE
        quantity_produced = p_produced, quantity_consumed = p_consumed,
        customers_served = p_customers, recorded_by = p_user_id, remarks = p_remarks;
END$$

-- Approve one NGO request: rejects the other pending requests, accepts the donation, assigns a volunteer.
CREATE PROCEDURE sp_approve_request (IN p_request_id INT UNSIGNED, IN p_volunteer_id INT UNSIGNED)
BEGIN
    DECLARE v_donation_id INT UNSIGNED DEFAULT NULL;
    DECLARE v_req_status  VARCHAR(20)  DEFAULT NULL;
    DECLARE v_vol_count   INT DEFAULT 0;

    DECLARE EXIT HANDLER FOR SQLEXCEPTION
    BEGIN
        ROLLBACK;
        RESIGNAL;
    END;

    SELECT donation_id, status INTO v_donation_id, v_req_status
    FROM donation_requests WHERE request_id = p_request_id;

    IF v_donation_id IS NULL THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Request not found';
    END IF;
    IF v_req_status <> 'PENDING' THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Only PENDING requests can be approved';
    END IF;

    SELECT COUNT(*) INTO v_vol_count FROM users
    WHERE user_id = p_volunteer_id AND role = 'VOLUNTEER' AND is_active = TRUE;
    IF v_vol_count = 0 THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Volunteer not found or inactive';
    END IF;

    START TRANSACTION;
        UPDATE donation_requests SET status = 'APPROVED', responded_at = NOW()
        WHERE request_id = p_request_id;

        UPDATE donation_requests
        SET status = 'REJECTED', responded_at = NOW(), remarks = 'Donation allocated to another NGO'
        WHERE donation_id = v_donation_id AND request_id <> p_request_id AND status = 'PENDING';

        UPDATE donations SET status = 'ACCEPTED' WHERE donation_id = v_donation_id;

        INSERT INTO delivery_records (request_id, volunteer_id) VALUES (p_request_id, p_volunteer_id);
    COMMIT;
END$$

-- Expire donations whose pickup window has passed (as_of passed in so results are repeatable).
CREATE PROCEDURE sp_expire_old_donations (IN p_as_of DATETIME, OUT p_expired_count INT)
BEGIN
    UPDATE donation_requests dr
    JOIN donations d ON d.donation_id = dr.donation_id
    SET dr.status = 'CANCELLED', dr.responded_at = p_as_of
    WHERE d.status IN ('AVAILABLE', 'REQUESTED') AND d.pickup_end < p_as_of AND dr.status = 'PENDING';

    UPDATE donations SET status = 'EXPIRED'
    WHERE status IN ('AVAILABLE', 'REQUESTED') AND pickup_end < p_as_of;

    SET p_expired_count = ROW_COUNT();
END$$

-- BASIC PREDICTION MODEL: average consumption on the SAME WEEKDAY over the last N weeks,
-- plus a safety buffer (e.g. 5%). Simple, explainable, and easy to replace with ML later.
CREATE PROCEDURE sp_generate_predictions (
    IN p_target_date DATE, IN p_lookback_weeks INT, IN p_buffer_pct DECIMAL(5,2))
BEGIN
    INSERT INTO production_predictions
        (org_id, item_id, target_date, meal_type, predicted_quantity, based_on_days, model_version)
    SELECT pr.org_id, pr.item_id, p_target_date, pr.meal_type,
           ROUND(AVG(pr.quantity_consumed) * (1 + p_buffer_pct / 100), 2),
           COUNT(*),
           'SAME_WEEKDAY_AVG_V1'
    FROM production_records pr
    WHERE DAYOFWEEK(pr.production_date) = DAYOFWEEK(p_target_date)
      AND pr.production_date < p_target_date
      AND pr.production_date >= DATE_SUB(p_target_date, INTERVAL p_lookback_weeks WEEK)
    GROUP BY pr.org_id, pr.item_id, pr.meal_type
    ON DUPLICATE KEY UPDATE
        predicted_quantity = VALUES(predicted_quantity),
        based_on_days      = VALUES(based_on_days),
        generated_at       = CURRENT_TIMESTAMP;
END$$

-- Generate predictions for several consecutive days.
CREATE PROCEDURE sp_generate_predictions_range (
    IN p_start_date DATE, IN p_days INT, IN p_lookback_weeks INT, IN p_buffer_pct DECIMAL(5,2))
BEGIN
    DECLARE v_i INT DEFAULT 0;
    WHILE v_i < p_days DO
        CALL sp_generate_predictions(DATE_ADD(p_start_date, INTERVAL v_i DAY), p_lookback_weeks, p_buffer_pct);
        SET v_i = v_i + 1;
    END WHILE;
END$$

-- Surplus report for one organization over a date range.
CREATE PROCEDURE sp_org_surplus_report (IN p_org_id INT UNSIGNED, IN p_from DATE, IN p_to DATE)
BEGIN
    SELECT fi.item_name, fi.unit,
           SUM(pr.quantity_produced) AS total_produced,
           SUM(pr.quantity_consumed) AS total_consumed,
           SUM(pr.quantity_surplus)  AS total_surplus,
           ROUND(SUM(pr.quantity_surplus) / SUM(pr.quantity_produced) * 100, 2) AS surplus_pct
    FROM production_records pr
    JOIN food_items fi ON fi.item_id = pr.item_id
    WHERE pr.org_id = p_org_id AND pr.production_date BETWEEN p_from AND p_to
    GROUP BY fi.item_id, fi.item_name, fi.unit
    ORDER BY surplus_pct DESC;
END$$

-- =====================================================================
-- 7. TRIGGERS
-- =====================================================================

-- Only NGOs may request, and only for donations that are still open.
CREATE TRIGGER trg_requests_before_insert BEFORE INSERT ON donation_requests
FOR EACH ROW
BEGIN
    DECLARE v_status VARCHAR(20);
    DECLARE v_type   VARCHAR(20);
    SELECT status   INTO v_status FROM donations     WHERE donation_id = NEW.donation_id;
    SELECT org_type INTO v_type   FROM organizations WHERE org_id = NEW.ngo_org_id;
    IF v_type <> 'NGO' THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Only NGO organizations can request donations';
    END IF;
    IF v_status NOT IN ('AVAILABLE', 'REQUESTED') THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Donation is not open for requests';
    END IF;
END$$

-- First request moves the donation from AVAILABLE to REQUESTED.
CREATE TRIGGER trg_requests_after_insert AFTER INSERT ON donation_requests
FOR EACH ROW
BEGIN
    UPDATE donations SET status = 'REQUESTED'
    WHERE donation_id = NEW.donation_id AND status = 'AVAILABLE';
END$$

-- Audit log of every donation status change.
CREATE TRIGGER trg_donations_after_update AFTER UPDATE ON donations
FOR EACH ROW
BEGIN
    IF OLD.status <> NEW.status THEN
        INSERT INTO donation_status_log (donation_id, old_status, new_status)
        VALUES (NEW.donation_id, OLD.status, NEW.status);
    END IF;
END$$

-- Safety rule: HOT >= 60 C, COLD <= 5 C, and all visual/time checks must be OK.
CREATE TRIGGER trg_safety_before_insert BEFORE INSERT ON food_safety_checks
FOR EACH ROW
BEGIN
    DECLARE v_temp_ok BOOLEAN;
    SET v_temp_ok = CASE NEW.storage_type
        WHEN 'HOT'  THEN (NEW.temperature_c IS NOT NULL AND NEW.temperature_c >= 60)
        WHEN 'COLD' THEN (NEW.temperature_c IS NOT NULL AND NEW.temperature_c <= 5)
        ELSE TRUE
    END;
    IF v_temp_ok AND NEW.appearance_ok AND NEW.smell_ok AND NEW.packaging_ok AND NEW.within_time_limit THEN
        SET NEW.result = 'PASSED';
    ELSE
        SET NEW.result = 'FAILED';
    END IF;
END$$

-- Auto-calculate waste cost when it is not supplied.
CREATE TRIGGER trg_waste_before_insert BEFORE INSERT ON waste_records
FOR EACH ROW
BEGIN
    IF NEW.estimated_cost IS NULL THEN
        SET NEW.estimated_cost = ROUND(NEW.quantity_wasted *
            (SELECT cost_per_unit FROM food_items WHERE item_id = NEW.item_id), 2);
    END IF;
END$$

-- Fill pickup/delivery timestamps automatically when the status changes.
CREATE TRIGGER trg_delivery_before_update BEFORE UPDATE ON delivery_records
FOR EACH ROW
BEGIN
    IF NEW.status = 'PICKED_UP' AND NEW.pickup_time IS NULL THEN
        SET NEW.pickup_time = NOW();
    END IF;
    IF NEW.status = 'DELIVERED' AND NEW.delivery_time IS NULL THEN
        SET NEW.delivery_time = NOW();
    END IF;
END$$

-- Keep donation status in sync with delivery progress.
CREATE TRIGGER trg_delivery_after_update AFTER UPDATE ON delivery_records
FOR EACH ROW
BEGIN
    IF NEW.status <> OLD.status THEN
        IF NEW.status = 'PICKED_UP' THEN
            UPDATE donations SET status = 'IN_TRANSIT'
            WHERE donation_id = (SELECT donation_id FROM donation_requests WHERE request_id = NEW.request_id);
        ELSEIF NEW.status = 'DELIVERED' THEN
            UPDATE donations SET status = 'DELIVERED'
            WHERE donation_id = (SELECT donation_id FROM donation_requests WHERE request_id = NEW.request_id);
        END IF;
    END IF;
END$$

DELIMITER ;

-- =====================================================================
-- 8. FOOD WASTE PREDICTION (simple SQL approach; improve later with Python/ML)
-- =====================================================================
-- Idea: tomorrow's demand ~ average consumption on the same weekday in recent weeks, plus a 5% buffer.

-- Step A - Look at the weekday pattern (restaurant vs weekends):
SELECT DAYNAME(production_date) AS weekday, ROUND(AVG(quantity_consumed), 2) AS avg_consumed_kg
FROM production_records
WHERE org_id = 1 AND item_id = 3
GROUP BY DAYOFWEEK(production_date), DAYNAME(production_date)
ORDER BY DAYOFWEEK(production_date);

-- Step B - Back-test: predict the last week (26 Oct - 1 Nov) using only earlier data (3 weeks, 5% buffer).
CALL sp_generate_predictions_range('2026-10-26', 7, 3, 5.00);

-- Step C - Attach the real demand so accuracy can be measured.
set sql_safe_updates=0;
UPDATE production_predictions pp
JOIN production_records pr ON pr.org_id = pp.org_id AND pr.item_id = pp.item_id
                          AND pr.production_date = pp.target_date AND pr.meal_type = pp.meal_type
SET pp.actual_demand = pr.quantity_consumed
WHERE pp.actual_demand IS NULL;

-- Step D - Forecast the coming week (2 - 8 Nov) using the last 4 weeks.
CALL sp_generate_predictions_range('2026-11-02', 7, 4, 5.00);

-- Step E - Model accuracy (MAPE = mean absolute percentage error) and waste-reduction potential.
SELECT COUNT(*) AS backtested_predictions,
       ROUND(AVG(abs_pct_error), 2) AS mape_pct,
       ROUND(AVG(overproduction_avoided / actual_produced * 100), 2) AS avg_overproduction_avoided_pct
FROM vw_prediction_accuracy;

-- Step F - Tomorrow's production plan (Mon 2026-11-02).
SELECT o.org_name, fi.item_name, pp.meal_type, pp.predicted_quantity, fi.unit, pp.based_on_days
FROM production_predictions pp
JOIN organizations o ON o.org_id = pp.org_id
JOIN food_items fi   ON fi.item_id = pp.item_id
WHERE pp.target_date = '2026-11-02'
ORDER BY o.org_name, fi.item_name;

-- Python/ML later: export  SELECT * FROM vw_ml_training_data;  with pandas, train a model, then INSERT its
-- output into production_predictions with a new model_version (e.g. 'PYTHON_RF_V1').

-- =====================================================================
-- 9. SELECT, JOIN, GROUP BY, SUBQUERY EXAMPLES (read-only)
-- =====================================================================

-- 9.1 Simple SELECT: active food providers in Kolkata
SELECT org_id, org_name, org_type, city
FROM organizations
WHERE org_type <> 'NGO' AND city = 'Kolkata' AND is_active = TRUE
ORDER BY org_name;

-- 9.2 JOIN: production, consumption and surplus on 2026-11-01
SELECT o.org_name, fi.item_name, pr.meal_type, pr.quantity_produced, pr.quantity_consumed,
       pr.quantity_surplus, fi.unit,
       ROUND(pr.quantity_surplus / pr.quantity_produced * 100, 1) AS surplus_pct
FROM production_records pr
JOIN organizations o ON o.org_id = pr.org_id
JOIN food_items fi   ON fi.item_id = pr.item_id
WHERE pr.production_date = '2026-11-01'
ORDER BY surplus_pct DESC;

-- 9.3 GROUP BY + aggregates: waste by reason
SELECT waste_reason, COUNT(*) AS incidents, ROUND(SUM(estimated_cost), 2) AS total_cost,
       ROUND(AVG(estimated_cost), 2) AS avg_cost
FROM waste_records
GROUP BY waste_reason
ORDER BY total_cost DESC;

-- 9.4 GROUP BY + HAVING: organizations that wasted more than Rs. 5,000
SELECT o.org_name, ROUND(SUM(w.estimated_cost), 2) AS total_waste_cost
FROM waste_records w
JOIN organizations o ON o.org_id = w.org_id
GROUP BY o.org_id, o.org_name
HAVING SUM(w.estimated_cost) > 5000
ORDER BY total_waste_cost DESC;

-- 9.5 Subquery: organizations wasting more than the average organization
SELECT o.org_name, ROUND(SUM(w.estimated_cost), 2) AS total_waste_cost
FROM waste_records w
JOIN organizations o ON o.org_id = w.org_id
GROUP BY o.org_id, o.org_name
HAVING SUM(w.estimated_cost) > (
    SELECT AVG(t.total_cost)
    FROM (SELECT SUM(estimated_cost) AS total_cost FROM waste_records GROUP BY org_id) t
);

-- 9.6 NOT EXISTS subquery: donations that have no safety check yet
SELECT d.donation_id, o.org_name AS donor, d.donation_date, d.status
FROM donations d
JOIN organizations o ON o.org_id = d.donor_org_id
WHERE NOT EXISTS (SELECT 1 FROM food_safety_checks f WHERE f.donation_id = d.donation_id);

-- 9.7 IN subquery: NGOs that have received at least one delivery
SELECT org_id, org_name
FROM organizations
WHERE org_id IN (SELECT dr.ngo_org_id
                 FROM donation_requests dr
                 JOIN delivery_records dl ON dl.request_id = dr.request_id
                 WHERE dl.status = 'DELIVERED');

-- 9.8 Multi-table JOIN: full donation journey (donor -> items -> NGO -> volunteer -> safety)
SELECT d.donation_id, donor.org_name AS donor, fi.item_name, di.quantity,
       ngo.org_name AS ngo, v.full_name AS volunteer, dl.status AS delivery_status,
       fsc.result AS safety_result
FROM donations d
JOIN organizations donor    ON donor.org_id = d.donor_org_id
JOIN donation_items di      ON di.donation_id = d.donation_id
JOIN food_items fi          ON fi.item_id = di.item_id
JOIN donation_requests dr   ON dr.donation_id = d.donation_id AND dr.status = 'APPROVED'
JOIN organizations ngo      ON ngo.org_id = dr.ngo_org_id
LEFT JOIN delivery_records dl ON dl.request_id = dr.request_id
LEFT JOIN users v           ON v.user_id = dl.volunteer_id
LEFT JOIN food_safety_checks fsc ON fsc.donation_id = d.donation_id
ORDER BY d.donation_id, fi.item_name;

-- 9.9 Many-to-many: which NGOs accept the food categories in donation #6?
SELECT n.org_name, COUNT(DISTINCT fi.category_id) AS matching_categories
FROM donation_items di
JOIN food_items fi ON fi.item_id = di.item_id
JOIN ngo_food_preferences np ON np.category_id = fi.category_id
JOIN organizations n ON n.org_id = np.ngo_org_id
WHERE di.donation_id = 6
GROUP BY n.org_id, n.org_name
ORDER BY matching_categories DESC, n.org_name;

-- 9.10 Window function: top 2 costliest wasted items per organization
SELECT org_name, item_name, total_waste_cost, waste_rank
FROM (
    SELECT t.*, RANK() OVER (PARTITION BY org_name ORDER BY total_waste_cost DESC) AS waste_rank
    FROM (
        SELECT o.org_name, fi.item_name, ROUND(SUM(w.estimated_cost), 2) AS total_waste_cost
        FROM waste_records w
        JOIN organizations o ON o.org_id = w.org_id
        JOIN food_items fi   ON fi.item_id = w.item_id
        GROUP BY o.org_name, fi.item_name
    ) t
) ranked
WHERE waste_rank <= 2
ORDER BY org_name, waste_rank;

-- 9.11 Using views and procedures
SELECT * FROM vw_available_donations;
SELECT * FROM vw_item_waste_ranking ORDER BY waste_cost DESC LIMIT 5;
SELECT * FROM vw_org_daily_summary WHERE summary_date = '2026-10-28' ORDER BY org_name;
CALL sp_org_surplus_report(3, '2026-10-05', '2026-11-01');

-- =====================================================================
-- 10. INSERT / UPDATE / DELETE EXAMPLES (triggers and procedures fire here)
-- =====================================================================

-- 10.1 Expire stale listings (donation #5 passed its pickup window and failed its safety check)
CALL sp_expire_old_donations('2026-10-30 08:00:00', @expired);
SELECT @expired AS donations_expired;                       -- expect 1

-- 10.2 Daily data entry via procedure (adds paratha for Sunday dinner at Spice Garden)
CALL sp_record_production(1, 8, '2026-11-01', 'DINNER', 90, 78, 62, 3, 'Paratha added to Sunday menu');

-- 10.3 INSERT: two NGOs request donation #6 (trigger moves it to REQUESTED)
INSERT INTO donation_requests (donation_id, ngo_org_id, requested_by, people_to_serve, remarks)
VALUES (6, 5, 9, 80, 'Can collect with our van');
SET @req_annapurna = LAST_INSERT_ID();

INSERT INTO donation_requests (donation_id, ngo_org_id, requested_by, people_to_serve, remarks)
VALUES (6, 8, 12, 50, 'Evening meal for children');
SET @req_seva = LAST_INSERT_ID();

-- (This would FAIL by design, because donation #1 is already DELIVERED:)
-- INSERT INTO donation_requests (donation_id, ngo_org_id, requested_by, people_to_serve) VALUES (1, 5, 9, 10);

-- 10.4 Approve Annapurna's request: the other request is rejected, a delivery is created
CALL sp_approve_request(@req_annapurna, 14);

-- 10.5 UPDATE: delivery progress (triggers set timestamps and donation status automatically)
UPDATE delivery_records SET status = 'PICKED_UP' WHERE request_id = @req_annapurna;
UPDATE delivery_records SET status = 'DELIVERED', distance_km = 11.5 WHERE request_id = @req_annapurna;

-- 10.6 INSERT without result/cost: triggers calculate them
INSERT INTO food_safety_checks (donation_id, checked_by, checked_at, storage_type, temperature_c,
                                appearance_ok, smell_ok, packaging_ok, within_time_limit, remarks)
VALUES (7, 17, '2026-11-01 21:20:00', 'HOT', 65.5, 1, 1, 1, 1, 'Checked before pickup');

INSERT INTO waste_records (org_id, item_id, waste_date, quantity_wasted, waste_reason, recorded_by, notes)
VALUES (3, 11, '2026-10-30', 25, 'EXPIRED', 7, 'Unsold rasgulla after festival');

-- 10.7 UPDATE: 5% price rise for sweets
UPDATE food_items SET cost_per_unit = ROUND(cost_per_unit * 1.05, 2) WHERE category_id = 5;

-- 10.8 DELETE: add and remove a temporary test item
INSERT INTO food_items (item_name, category_id, unit, cost_per_unit, is_vegetarian)
VALUES ('Temporary Test Item', 6, 'KG', 1.00, TRUE);
DELETE FROM food_items WHERE item_name = 'Temporary Test Item';

-- =====================================================================
-- 11. TESTING SECTION - verify database, tables, relationships and sample data
-- =====================================================================

-- 11.1 Database and tables (expect 14 tables)
SELECT DATABASE() AS current_database;
SHOW TABLES;

-- 11.2 Row counts. Expected: organizations 8, users 18, food_categories 7, food_items 16,
-- production_records 281, waste_records 289, donations 8, donation_items 15, donation_requests 10,
-- delivery_records 6, food_safety_checks 8, production_predictions 140, ngo_food_preferences 17,
-- donation_status_log 5
SELECT 'organizations' AS table_name, COUNT(*) AS row_count FROM organizations
UNION ALL SELECT 'users',                 COUNT(*) FROM users
UNION ALL SELECT 'food_categories',       COUNT(*) FROM food_categories
UNION ALL SELECT 'food_items',            COUNT(*) FROM food_items
UNION ALL SELECT 'ngo_food_preferences',  COUNT(*) FROM ngo_food_preferences
UNION ALL SELECT 'production_records',    COUNT(*) FROM production_records
UNION ALL SELECT 'waste_records',         COUNT(*) FROM waste_records
UNION ALL SELECT 'donations',             COUNT(*) FROM donations
UNION ALL SELECT 'donation_items',        COUNT(*) FROM donation_items
UNION ALL SELECT 'donation_requests',     COUNT(*) FROM donation_requests
UNION ALL SELECT 'delivery_records',      COUNT(*) FROM delivery_records
UNION ALL SELECT 'food_safety_checks',    COUNT(*) FROM food_safety_checks
UNION ALL SELECT 'production_predictions',COUNT(*) FROM production_predictions
UNION ALL SELECT 'donation_status_log',   COUNT(*) FROM donation_status_log;

-- 11.3 Foreign-key relationships
SELECT TABLE_NAME, COLUMN_NAME, CONSTRAINT_NAME, REFERENCED_TABLE_NAME, REFERENCED_COLUMN_NAME
FROM information_schema.KEY_COLUMN_USAGE
WHERE TABLE_SCHEMA = 'foodwise_db' AND REFERENCED_TABLE_NAME IS NOT NULL
ORDER BY TABLE_NAME, CONSTRAINT_NAME;

-- 11.4 Views, procedures, triggers, custom indexes (expect 6 views, 6 procedures, 7 triggers, 11 indexes)
SELECT TABLE_NAME AS view_name FROM information_schema.VIEWS WHERE TABLE_SCHEMA = 'foodwise_db';
SELECT ROUTINE_NAME, ROUTINE_TYPE FROM information_schema.ROUTINES WHERE ROUTINE_SCHEMA = 'foodwise_db';
SELECT TRIGGER_NAME, ACTION_TIMING, EVENT_MANIPULATION, EVENT_OBJECT_TABLE
FROM information_schema.TRIGGERS WHERE TRIGGER_SCHEMA = 'foodwise_db';
SELECT TABLE_NAME, INDEX_NAME, GROUP_CONCAT(COLUMN_NAME ORDER BY SEQ_IN_INDEX) AS indexed_columns
FROM information_schema.STATISTICS
WHERE TABLE_SCHEMA = 'foodwise_db' AND INDEX_NAME LIKE 'idx\_%'
GROUP BY TABLE_NAME, INDEX_NAME
ORDER BY TABLE_NAME, INDEX_NAME;

-- 11.5 Data-integrity checks (every row should say PASS)
SELECT 'Consumed never exceeds produced' AS test_name, IF(COUNT(*) = 0, 'PASS', 'FAIL') AS result
FROM production_records WHERE quantity_consumed > quantity_produced
UNION ALL
SELECT 'Delivered donations have a delivered delivery', IF(COUNT(*) = 0, 'PASS', 'FAIL')
FROM donations d
WHERE d.status = 'DELIVERED' AND NOT EXISTS (
    SELECT 1 FROM donation_requests dr
    JOIN delivery_records dl ON dl.request_id = dr.request_id
    WHERE dr.donation_id = d.donation_id AND dl.status = 'DELIVERED')
UNION ALL
SELECT 'At most one approved request per donation', IF(COUNT(*) = 0, 'PASS', 'FAIL')
FROM (SELECT donation_id FROM donation_requests WHERE status = 'APPROVED'
      GROUP BY donation_id HAVING COUNT(*) > 1) x
UNION ALL
SELECT 'No accepted/in-transit/delivered donation has a FAILED safety check', IF(COUNT(*) = 0, 'PASS', 'FAIL')
FROM donations d JOIN food_safety_checks f ON f.donation_id = d.donation_id
WHERE f.result = 'FAILED' AND d.status IN ('ACCEPTED', 'IN_TRANSIT', 'DELIVERED')
UNION ALL
SELECT 'Every delivery belongs to an APPROVED request', IF(COUNT(*) = 0, 'PASS', 'FAIL')
FROM delivery_records dl JOIN donation_requests dr ON dr.request_id = dl.request_id
WHERE dr.status <> 'APPROVED'
UNION ALL
SELECT 'Requesting user belongs to the requesting NGO', IF(COUNT(*) = 0, 'PASS', 'FAIL')
FROM donation_requests dr JOIN users u ON u.user_id = dr.requested_by
WHERE u.org_id <> dr.ngo_org_id
UNION ALL
SELECT 'Every prediction has 3-4 historical days behind it', IF(COUNT(*) = 0, 'PASS', 'FAIL')
FROM production_predictions WHERE based_on_days NOT BETWEEN 3 AND 4;

-- 11.6 Trigger results: audit log, auto safety result, auto waste cost
SELECT donation_id, old_status, new_status, changed_at FROM donation_status_log ORDER BY log_id;
SELECT check_id, donation_id, temperature_c, result FROM food_safety_checks ORDER BY check_id DESC LIMIT 2;
SELECT waste_id, item_id, quantity_wasted, estimated_cost FROM waste_records ORDER BY waste_id DESC LIMIT 1;

-- 11.7 Sample records and views
SELECT * FROM vw_ngo_impact_summary;
SELECT * FROM vw_available_donations;
SELECT * FROM vw_prediction_accuracy ORDER BY abs_pct_error DESC LIMIT 5;
SELECT * FROM vw_ml_training_data WHERE org_id = 1 AND item_id = 3 ORDER BY production_date DESC LIMIT 5;

SELECT 'FoodWise database created and verified successfully' AS final_status;
-- ============================ END OF SCRIPT ============================