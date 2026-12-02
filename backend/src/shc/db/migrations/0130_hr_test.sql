-- The weekly fixed-load heart-rate test, entered from the phone. One row per day.
CREATE TABLE IF NOT EXISTS hr_test (
    date     DATE PRIMARY KEY,
    machine  VARCHAR NOT NULL,
    load     VARCHAR NOT NULL,
    bpm_515  INTEGER NOT NULL,
    bpm_530  INTEGER NOT NULL,
    bpm_545  INTEGER NOT NULL,
    bpm_600  INTEGER NOT NULL,
    mean_bpm DOUBLE NOT NULL,
    note     VARCHAR
);
