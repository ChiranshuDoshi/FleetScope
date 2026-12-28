- dashboard: fleet_health
  title: Fleet health
  layout: newspaper
  preferred_viewer: dashboards-next
  elements:
  - name: healthy_run_rate
    title: Runs without a failure
    model: fleetscope
    explore: fleet_health
    type: single_value
    fields: [fleet_health.healthy_run_rate]
    row: 0
    col: 0
    width: 8
    height: 4
  - name: precision
    title: Alarm precision
    model: fleetscope
    explore: detection_quality
    type: single_value
    fields: [detection_quality.precision]
    row: 0
    col: 8
    width: 8
    height: 4
  - name: recall
    title: Fault recall
    model: fleetscope
    explore: detection_quality
    type: single_value
    fields: [detection_quality.recall]
    row: 0
    col: 16
    width: 8
    height: 4
  - name: failures_by_robot
    title: Failures by robot
    model: fleetscope
    explore: fleet_health
    type: looker_column
    stacking: normal
    fields: [fleet_health.robot_id, fleet_health.overheat, fleet_health.dropout, fleet_health.instability]
    sorts: [fleet_health.robot_id]
    row: 4
    col: 0
    width: 12
    height: 8
  - name: failures_by_day
    title: Failures by day
    model: fleetscope
    explore: failures
    type: looker_column
    stacking: normal
    fields: [failures.failed_date, failures.mode, failures.count]
    pivots: [failures.mode]
    sorts: [failures.failed_date]
    row: 4
    col: 12
    width: 12
    height: 8
  - name: data_quality
    title: Data-quality issues
    model: fleetscope
    explore: data_quality
    type: looker_grid
    fields: [data_quality.check_name, data_quality.column_name, data_quality.total_issues]
    row: 12
    col: 0
    width: 8
    height: 8
  - name: latest_failures
    title: Latest failures
    model: fleetscope
    explore: failures
    type: looker_grid
    fields: [failures.failed_time, failures.run_id, failures.joint, failures.mode, failures.confidence, failures.has_ticket]
    sorts: [failures.failed_time desc]
    limit: 25
    row: 12
    col: 8
    width: 16
    height: 8
