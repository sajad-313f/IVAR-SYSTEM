-- Optional cup presentation choice. Glass is reusable; plastic cups can be included in the product's consumption recipe.
ALTER TABLE products ADD COLUMN cup_type TEXT NOT NULL DEFAULT '';

INSERT INTO inventory_items(tenant_id,name,kind,unit)
SELECT t.id,'كوب بلاستيك','ingredient','قطعة' FROM tenants t
WHERE NOT EXISTS(SELECT 1 FROM inventory_items i WHERE i.tenant_id=t.id AND i.name='كوب بلاستيك' AND i.active=1);
INSERT INTO inventory_items(tenant_id,name,kind,unit)
SELECT t.id,'كوب ورقي','ingredient','قطعة' FROM tenants t
WHERE NOT EXISTS(SELECT 1 FROM inventory_items i WHERE i.tenant_id=t.id AND i.name='كوب ورقي' AND i.active=1);

INSERT OR IGNORE INTO category_ingredient_templates(tenant_id,category_id,item_id,sort)
SELECT c.tenant_id,c.id,i.id,
       COALESCE((SELECT MAX(x.sort)+1 FROM category_ingredient_templates x WHERE x.tenant_id=c.tenant_id AND x.category_id=c.id),0)
FROM categories c JOIN inventory_items i ON i.tenant_id=c.tenant_id AND i.name='كوب بلاستيك' AND i.active=1
WHERE c.active=1 AND c.name IN ('البراد','العصائر الطبيعية','الموهيتو','ميلك شيك','مشروبات الطاقة','مشروبات ساخنة');
INSERT OR IGNORE INTO category_ingredient_templates(tenant_id,category_id,item_id,sort)
SELECT c.tenant_id,c.id,i.id,
       COALESCE((SELECT MAX(x.sort)+1 FROM category_ingredient_templates x WHERE x.tenant_id=c.tenant_id AND x.category_id=c.id),0)
FROM categories c JOIN inventory_items i ON i.tenant_id=c.tenant_id AND i.name='كوب ورقي' AND i.active=1
WHERE c.active=1 AND c.name='مشروبات ساخنة';
