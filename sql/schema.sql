-- Snowflake tables. Every load replaces the runs it carries, so reruns are safe.
CREATE TABLE IF NOT EXISTS RUNS (
    run_id VARCHAR NOT NULL PRIMARY KEY,
    robot_id VARCHAR NOT NULL,
    split VARCHAR NOT NULL,
    started_at TIMESTAMP_NTZ NOT NULL,
    duration_s FLOAT NOT NULL,
    ambient_c FLOAT,
    policy VARCHAR,
    coverage FLOAT
);

CREATE TABLE IF NOT EXISTS TELEMETRY (
    run_id VARCHAR NOT NULL,
    joint NUMBER(2, 0) NOT NULL,
    t_s FLOAT NOT NULL,
    q_cmd FLOAT,
    qd_cmd FLOAT,
    tau_cmd FLOAT,
    q_enc FLOAT,
    current_a FLOAT,
    torque_nm FLOAT,
    temp_c FLOAT,
    is_valid BOOLEAN
);

CREATE TABLE IF NOT EXISTS DIAGNOSTIC_WINDOWS (
    run_id VARCHAR NOT NULL,
    t_s FLOAT NOT NULL,
    joint NUMBER(2, 0) NOT NULL,
    track_rms_mrad FLOAT,
    current_hf_a FLOAT,
    missed_travel_mrad FLOAT,
    temp_residual_c FLOAT
);

CREATE TABLE IF NOT EXISTS FAILURES (
    failure_id VARCHAR NOT NULL PRIMARY KEY,
    run_id VARCHAR NOT NULL,
    joint NUMBER(2, 0) NOT NULL,
    mode VARCHAR NOT NULL,
    start_s FLOAT,
    end_s FLOAT,
    peak FLOAT,
    threshold FLOAT,
    detector VARCHAR,
    confidence FLOAT,
    is_true_positive BOOLEAN
);

CREATE TABLE IF NOT EXISTS DATA_QUALITY_ISSUES (
    run_id VARCHAR NOT NULL,
    check_name VARCHAR NOT NULL,
    column_name VARCHAR,
    value FLOAT,
    at_s FLOAT,
    action VARCHAR
);

-- Known only because the faults are injected. Used for scoring.
CREATE TABLE IF NOT EXISTS INJECTED_FAULTS (
    run_id VARCHAR NOT NULL,
    joint NUMBER(2, 0) NOT NULL,
    mode VARCHAR NOT NULL,
    start_s FLOAT,
    end_s FLOAT,
    severity FLOAT,
    is_detected BOOLEAN
);

CREATE TABLE IF NOT EXISTS JIRA_TICKETS (
    failure_id VARCHAR NOT NULL PRIMARY KEY,
    sent_at TIMESTAMP_NTZ NOT NULL
);
