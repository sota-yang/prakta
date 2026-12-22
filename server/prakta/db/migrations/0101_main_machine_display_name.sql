-- 0101_main_machine_display_name: the main machine shows as 开发机 like the
-- design, not the box's hostname. Existing ones that took their hostname at
-- join are renamed; the hostname stays in ``info``.
UPDATE prakta.machines
SET name = '开发机'
WHERE is_main
  AND (name = '' OR name = COALESCE(info ->> 'hostname', ''));
