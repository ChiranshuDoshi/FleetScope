CREATE OR REPLACE VIEW V_FAILURES AS
SELECT
    f.failure_id, f.run_id, r.robot_id, r.split, f.joint, f.mode,
    DATEADD('millisecond', ROUND(f.start_s * 1000)::INT, r.started_at) AS failed_at,
    f.start_s, f.end_s, f.end_s - f.start_s AS duration_s,
    f.peak, f.threshold, f.detector, f.confidence, f.is_true_positive,
    t.sent_at AS ticket_sent_at
FROM FAILURES f
JOIN RUNS r ON r.run_id = f.run_id
LEFT JOIN JIRA_TICKETS t ON t.failure_id = f.failure_id;

CREATE OR REPLACE VIEW V_FLEET_HEALTH AS
SELECT
    r.robot_id,
    COUNT(*) AS runs,
    SUM(IFF(f.failures > 0, 1, 0)) AS failed_runs,
    1 - SUM(IFF(f.failures > 0, 1, 0)) / COUNT(*) AS healthy_run_rate,
    SUM(COALESCE(f.overheat, 0)) AS overheat_failures,
    SUM(COALESCE(f.dropout, 0)) AS dropout_failures,
    SUM(COALESCE(f.instability, 0)) AS instability_failures,
    SUM(COALESCE(q.issues, 0)) AS data_quality_issues,
    AVG(r.coverage) AS telemetry_coverage
FROM RUNS r
LEFT JOIN (
    SELECT
        run_id,
        COUNT(*) AS failures,
        SUM(IFF(mode = 'motor_overheat', 1, 0)) AS overheat,
        SUM(IFF(mode = 'encoder_dropout', 1, 0)) AS dropout,
        SUM(IFF(mode = 'controller_instability', 1, 0)) AS instability
    FROM FAILURES GROUP BY run_id
) f ON f.run_id = r.run_id
LEFT JOIN (
    SELECT run_id, COUNT(*) AS issues FROM DATA_QUALITY_ISSUES GROUP BY run_id
) q ON q.run_id = r.run_id
GROUP BY r.robot_id;

CREATE OR REPLACE VIEW V_DATA_QUALITY AS
SELECT check_name, column_name, COUNT(*) AS issues, COUNT(DISTINCT run_id) AS runs
FROM DATA_QUALITY_ISSUES
GROUP BY check_name, column_name;

-- Evaluation split only: thresholds were fitted on the other one.
CREATE OR REPLACE VIEW V_DETECTION_QUALITY AS
SELECT
    m.mode, m.injected, m.detected, COALESCE(a.alarms, 0) AS alarms,
    COALESCE(a.correct, 0) AS correct_alarms,
    DIV0(COALESCE(a.correct, 0), COALESCE(a.alarms, 0)) AS alarm_precision,
    DIV0(m.detected, m.injected) AS fault_recall
FROM (
    SELECT i.mode, COUNT(*) AS injected, SUM(IFF(i.is_detected, 1, 0)) AS detected
    FROM INJECTED_FAULTS i JOIN RUNS r ON r.run_id = i.run_id
    WHERE r.split = 'evaluation' GROUP BY i.mode
) m
LEFT JOIN (
    SELECT f.mode, COUNT(*) AS alarms, SUM(IFF(f.is_true_positive, 1, 0)) AS correct
    FROM FAILURES f JOIN RUNS r ON r.run_id = f.run_id
    WHERE r.split = 'evaluation' GROUP BY f.mode
) a ON a.mode = m.mode;
