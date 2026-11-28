-- Tables and small test dataset are safe to apply repeatedly.
CREATE TABLE IF NOT EXISTS emails (
    id SERIAL PRIMARY KEY,
    email TEXT NOT NULL UNIQUE
);
CREATE TABLE IF NOT EXISTS phone_numbers (
    id SERIAL PRIMARY KEY,
    phone_number TEXT NOT NULL UNIQUE
);
INSERT INTO emails (email) VALUES ('alice@example.com'), ('bob@example.com')
ON CONFLICT (email) DO NOTHING;
INSERT INTO phone_numbers (phone_number) VALUES ('8 900 123 45 67'), ('+7-900-765-43-21')
ON CONFLICT (phone_number) DO NOTHING;
