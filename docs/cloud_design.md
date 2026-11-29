# Moving to Google Cloud

| Need | Service | Why |
| --- | --- | --- |
| Storage | **Cloud Storage**, versioned | Extracts land here; versions keep every delivery |
| Warehouse | **Cloud SQL for PostgreSQL** | Runs the schema, SQL and materialised views unchanged; managed backups |
| Orchestration | **Cloud Run job + Cloud Scheduler** | The pipeline image runs every Monday with retries; failures alert via Cloud Monitoring |
| Hosting | **Cloud Run** behind **Identity-Aware Proxy** | Workspace sign-in; the app's `AUTH_MODE=header` reads the user and group |
| Secrets | **Secret Manager** | Database password, Flask key, pseudonymisation key |

**Rough monthly cost** (list prices; check in the pricing calculator):

| Item | USD |
| --- | ---: |
| Cloud SQL, 1 vCPU, 3.75 GB, 20 GB SSD, backups | 55-65 |
| Cloud Run dashboard, one warm instance | 20-30 |
| Job, Scheduler, Storage, secrets | under 5 |
| Logging and monitoring | 5-10 |
| **Total** | **about 85-110** |

**Not moving yet**

- **BigQuery.** PostgreSQL answers every view in under a second even at a million leads; moving
  means rewriting SQL and upserts for no gain. Revisit at ten times the data or users.
- **Cloud Composer.** A few hundred dollars a month for one weekly job that a Cloud Run job
  already handles.
- **Personal data, until transfers are cleared.** There is no Google Cloud region in Kenya
  (nearest: Johannesburg), and the Data Protection Act requires safeguards for transfers abroad.
  Move pseudonymised views and aggregates first; keep contact details on premises until the
  legal basis is confirmed.
