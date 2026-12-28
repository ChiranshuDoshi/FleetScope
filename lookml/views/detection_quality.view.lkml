view: detection_quality {
  sql_table_name: CORE.V_DETECTION_QUALITY ;;

  dimension: mode { primary_key: yes type: string sql: ${TABLE}.mode ;; }

  measure: injected { type: sum sql: ${TABLE}.injected ;; }
  measure: detected { type: sum sql: ${TABLE}.detected ;; }
  measure: alarms { type: sum sql: ${TABLE}.alarms ;; }
  measure: correct_alarms { type: sum sql: ${TABLE}.correct_alarms ;; }
  measure: precision {
    type: number
    sql: DIV0(${correct_alarms}, ${alarms}) ;;
    value_format_name: percent_1
  }
  measure: recall {
    type: number
    sql: DIV0(${detected}, ${injected}) ;;
    value_format_name: percent_1
  }
}
