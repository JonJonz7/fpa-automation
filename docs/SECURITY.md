# Security and access: what the prototype enforces vs. what production needs

| Area | Enforced in code and tested | A production deployment would add |
|---|---|---|
| Roles | Nine roles (analyst, senior analyst, manager, budget owner, controller, HR/payroll, treasury, auditor read-only, admin) with prepare/review/approve/lock permissions | Identity from SSO; role assignment owned by admin, with its own approval and periodic access review |
| Separation of duties | Preparer, reviewer and approver must be three different people, in order; refusals are logged | The same rule enforced in the database, not only the application |
| Masking | Payroll names, bank accounts and routing numbers masked by role before export | Database row- and column-level security; masked views as the only path for most roles |
| Audit | Append-only log; each row's hash covers the previous one; tampering is detected | Write-once storage or a log service the application cannot edit; time from a trusted source |
| Locks | Budget versions lock by hash; forecast versions are insert-only | Same, plus database permissions preventing updates |
| Inputs | SHA-256 manifest; column contracts; bank files checked against their own control totals; XML with DOCTYPE/ENTITY refused | Signed or SFTP-delivered bank files; malware scanning on intake |
| Secrets | None in the repo; nothing calls a paid service | A secret manager; key rotation |
| Data | Synthetic only | Encryption at rest and in transit, retention schedule, backup and restore tests, incident response plan |

No compliance claim is made (SOX, SOC, HIPAA or other). This is control design in a prototype.
