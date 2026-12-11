-- Control panel mail center: what each email was for, and whether the owner already got the welcome email.
ALTER TABLE email_outbox ADD COLUMN kind TEXT;
ALTER TABLE users ADD COLUMN welcome_sent_at TEXT;
