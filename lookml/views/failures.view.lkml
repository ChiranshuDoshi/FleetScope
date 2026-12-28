view: failures {
  sql_table_name: CORE.V_FAILURES ;;

  dimension: failure_id { primary_key: yes type: string sql: ${TABLE}.failure_id ;; }
  dimension: run_id { type: string sql: ${TABLE}.run_id ;; }
  dimension: robot_id { type: string sql: ${TABLE}.robot_id ;; }
  dimension: split { type: string sql: ${TABLE}.split ;; }
  dimension: joint { type: number sql: ${TABLE}.joint ;; }
  dimension: mode { label: "Failure mode" type: string sql: ${TABLE}.mode ;; }
  dimension: detector { type: string sql: ${TABLE}.detector ;; }
  dimension: confidence { type: number sql: ${TABLE}.confidence ;; value_format_name: decimal_2 }
  dimension: duration_s { type: number sql: ${TABLE}.duration_s ;; value_format_name: decimal_1 }
  dimension: has_ticket { type: yesno sql: ${TABLE}.ticket_sent_at IS NOT NULL ;; }
  dimension_group: failed {
    type: time
    timeframes: [raw, time, date, week]
    sql: ${TABLE}.failed_at ;;
  }

  measure: count { label: "Failures" type: count drill_fields: [run_id, joint, mode, failed_time] }
  measure: tickets { type: count filters: [has_ticket: "yes"] }
}
