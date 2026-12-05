-- Product photos and ordered categories ("البراد", "العصائر الطبيعية", "الأراكيل", "التحلاية", "مشروبات الطاقة").
ALTER TABLE products ADD COLUMN image TEXT;
ALTER TABLE categories ADD COLUMN sort INTEGER NOT NULL DEFAULT 100;

INSERT INTO categories(tenant_id,name,department,sort)
SELECT t.id,'البراد','mini_bar',1 FROM tenants t WHERE NOT EXISTS (SELECT 1 FROM categories c WHERE c.tenant_id=t.id AND c.name='البراد');
INSERT INTO categories(tenant_id,name,department,sort)
SELECT t.id,'العصائر الطبيعية','mini_bar',2 FROM tenants t WHERE NOT EXISTS (SELECT 1 FROM categories c WHERE c.tenant_id=t.id AND c.name='العصائر الطبيعية');
INSERT INTO categories(tenant_id,name,department,sort)
SELECT t.id,'الأراكيل','hookah',3 FROM tenants t WHERE NOT EXISTS (SELECT 1 FROM categories c WHERE c.tenant_id=t.id AND c.name='الأراكيل');
INSERT INTO categories(tenant_id,name,department,sort)
SELECT t.id,'التحلاية','mini_bar',4 FROM tenants t WHERE NOT EXISTS (SELECT 1 FROM categories c WHERE c.tenant_id=t.id AND c.name='التحلاية');
INSERT INTO categories(tenant_id,name,department,sort)
SELECT t.id,'مشروبات الطاقة','mini_bar',5 FROM tenants t WHERE NOT EXISTS (SELECT 1 FROM categories c WHERE c.tenant_id=t.id AND c.name='مشروبات الطاقة');
