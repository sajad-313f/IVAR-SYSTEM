-- Give every table a permanent QR identity. Tokens never depend on the table name or menu contents.
ALTER TABLE devices ADD COLUMN qr_token TEXT;
UPDATE devices SET qr_token=lower(hex(randomblob(24))) WHERE qr_token IS NULL OR qr_token='';
CREATE UNIQUE INDEX devices_qr_token_idx ON devices(qr_token);
