# cartnow
Demo shop for the ThreadLine incident demo.

## Run locally
```bash
pip install -r requirements.txt
flask --app app run --port 5001
```
Then open http://127.0.0.1:5001

To send checkout crashes to a local ThreadLine, set this before starting the shop:
```bash
export THREADLINE_URL=http://127.0.0.1:8000
```

## Help form: Jira ticket and Slack post
When a customer sends the Help form (or clicks **Report this to support** on the error page), CartNow
opens a Jira ticket and posts a short note in Slack #incidents. Both reach ThreadLine as signals.
Set these on the server (Render: cartnow service, Environment). Without them the form still works
and gives a local reference such as SUP-1214-7F3A (date plus 4 random characters).

| Variable | Example | What it is |
|---|---|---|
| `JIRA_BASE_URL` | `https://your-site.atlassian.net` | Your Jira Cloud site |
| `JIRA_EMAIL` | the email you sign in to Atlassian with | Owner of the API token |
| `JIRA_API_TOKEN` | (secret) | Atlassian API token, created at id.atlassian.com |
| `JIRA_PROJECT_KEY` | `KAN` (default) | Project that receives the tickets |
| `JIRA_ISSUE_TYPE` | `Task` (default) | Work type used for each ticket |
| `SUPPORT_SLACK_WEBHOOK_URL` | (secret) | Incoming webhook of the CartNow Support Slack app |

The customer's name and email stay in CartNow. Jira and Slack only get the message, the topic,
the order number and the error reference.

Run the tests from this folder: `python3 -m unittest test_app`
