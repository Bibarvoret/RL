-- Одна-две тестовые записи в каждой таблице.
INSERT INTO emails (email) VALUES
    ('alice@example.com'),
    ('bob@example.com')
ON CONFLICT (email) DO NOTHING;

INSERT INTO phone_numbers (phone_number) VALUES
    ('8 900 123 45 67'),
    ('+7-900-765-43-21')
ON CONFLICT (phone_number) DO NOTHING;
