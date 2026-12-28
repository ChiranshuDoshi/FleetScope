# Jira Automation rule

The pipeline sends one request per new failure to an incoming webhook. Create this
rule once in the project that should receive the tickets (Project settings →
Automation → Create rule):

1. **Trigger: Incoming webhook.** Choose "No work items from the webhook". Copy the URL
   and the secret into `JIRA_WEBHOOK_URL` and `JIRA_WEBHOOK_TOKEN`.
2. **Action: Lookup work items**, with the JQL `labels = "{{webhookData.failure_id}}"`.
3. **Condition: Smart values.** `{{lookupIssues.size}}` equals `0`. This drops a failure
   that was sent twice.
4. **Action: Create work item.**
   - Summary: `{{webhookData.summary}}`
   - Description: `{{webhookData.description}}`
   - Priority, under additional fields:
     `{"fields": {"priority": {"name": "{{webhookData.priority}}"}, "labels": {{webhookData.labels.asJsonStringArray}}}}`

The webhook answers without an issue key, so the pipeline tracks sent failures in the
`JIRA_TICKETS` table by `failure_id`, not by Jira key.

Without `JIRA_WEBHOOK_URL`, a local stand-in (`mock_jira` in `fleetscope/tickets.py`)
applies the same rule and writes the tickets to `data/jira_outbox.jsonl`.
