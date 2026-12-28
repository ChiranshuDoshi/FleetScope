view: fleet_health {
  sql_table_name: CORE.V_FLEET_HEALTH ;;

  dimension: robot_id { primary_key: yes type: string sql: ${TABLE}.robot_id ;; }

  measure: robots { type: count }
  measure: total_runs { type: sum sql: ${TABLE}.runs ;; }
  measure: total_failed_runs { type: sum sql: ${TABLE}.failed_runs ;; }
  measure: healthy_run_rate {
    type: number
    sql: 1 - DIV0(${total_failed_runs}, ${total_runs}) ;;
    value_format_name: percent_0
  }
  measure: overheat { type: sum sql: ${TABLE}.overheat_failures ;; }
  measure: dropout { type: sum sql: ${TABLE}.dropout_failures ;; }
  measure: instability { type: sum sql: ${TABLE}.instability_failures ;; }
  measure: quality_issues { type: sum sql: ${TABLE}.data_quality_issues ;; }
  measure: coverage {
    type: average
    sql: ${TABLE}.telemetry_coverage ;;
    value_format_name: percent_1
  }
}
