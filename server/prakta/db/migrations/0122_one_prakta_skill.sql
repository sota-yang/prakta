-- 0122_one_prakta_skill: the built-in skills are one, `prakta`; the weekly
-- review Prakta seeded named the former one.

UPDATE prakta.schedules
   SET message = replace(message, '用 prakta-conversations 读', '用技能 prakta 读')
 WHERE id = 'sch-weekly-review';
