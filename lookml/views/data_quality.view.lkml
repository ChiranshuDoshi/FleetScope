view: data_quality {
  sql_table_name: CORE.V_DATA_QUALITY ;;

  dimension: check_name { type: string sql: ${TABLE}.check_name ;; }
  dimension: column_name { type: string sql: ${TABLE}.column_name ;; }

  measure: total_issues { type: sum sql: ${TABLE}.issues ;; }
}
