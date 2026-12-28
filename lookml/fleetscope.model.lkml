connection: "fleetscope_snowflake"

include: "/views/*.view.lkml"
include: "/*.dashboard.lookml"

datagroup: daily_load {
  sql_trigger: SELECT COUNT(*) FROM CORE.RUNS ;;
  max_cache_age: "24 hours"
}

persist_with: daily_load

explore: failures {
  label: "Failures"
  join: fleet_health {
    type: left_outer
    relationship: many_to_one
    sql_on: ${failures.robot_id} = ${fleet_health.robot_id} ;;
  }
}

explore: fleet_health { label: "Fleet health" }
explore: detection_quality { label: "Detection quality" }
explore: data_quality { label: "Data quality" }
