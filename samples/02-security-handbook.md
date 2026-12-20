# Security Handbook

## Passwords and authentication
All accounts must use the company password manager. Passwords are generated with at least 16 characters and are never reused. Multi-factor authentication is mandatory for email, the code repositories, the cloud console, and the password manager itself. Hardware security keys are issued to engineers with production access.

## Reporting an incident
If you suspect a phishing email, a lost device, or any leaked credential, report it within one hour by posting in the #security-incident channel and emailing security@northwind.example. Do not delete the suspicious message, because the security team needs the original headers. A lost laptop is remotely wiped by the IT team as soon as it is reported.

## Data classification
Data is labelled Public, Internal, Confidential, or Restricted. Customer personal data is Restricted and may only be stored in the production database, never in spreadsheets or chat. Confidential documents may be shared only with named colleagues. Restricted data must be encrypted at rest with AES-256 and in transit with TLS 1.2 or newer.

## Access reviews
Managers review access to production systems every quarter. Access that is no longer needed is removed within five business days. Contractors receive time-limited accounts that expire automatically after 90 days unless renewed.
