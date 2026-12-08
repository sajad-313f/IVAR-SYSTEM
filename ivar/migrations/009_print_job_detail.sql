-- what happened when a ticket was sent to its printer (address it went to, or the reason it failed)
ALTER TABLE print_jobs ADD COLUMN detail TEXT;
